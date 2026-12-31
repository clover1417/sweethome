"""Build the signed package feeds."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import tomllib
import zipfile

import feeds
from feeds import CONTRACT, require, sha, sign, verify

APPS = Path(__file__).resolve().parent / "apps"
HUB = "https://github.com/clover1417/sweethome"


def version_tuple(version):
    require(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version), "Expected X.Y.Z")
    return tuple(map(int, version.split(".")))


def manifest(app):
    require(re.fullmatch("[a-z][a-z0-9-]*", app), "Invalid app")
    spec = tomllib.loads((APPS / f"{app}.toml").read_text())
    require(spec.get("license", "").strip(), f"{app}: license missing. Set it in apps/{app}.toml before publishing.")
    require(re.fullmatch(r"https://github\.com/[\w.-]+/" + app, spec["source"]), f"Check the source URL for {app}")
    require(spec["architectures"] == list(feeds.ARCHES)[:2], "Both Linux architectures required")
    require(spec["packages"] and all(re.fullmatch("[a-z0-9][a-z0-9-]*", p) for p in spec["packages"]),
            "Invalid package list")
    skip = spec.get("skip_bookworm", [])
    require(isinstance(skip, list) and all(name in spec["packages"] for name in skip),
            f"{app}: skip_bookworm must list packages from this app")
    return spec


def checked(folder, signed=True, pin=None):
    sums = folder / CONTRACT["checksums"]
    if signed:
        verify(sums, pin=pin)
    hashes = {}
    for line in sums.read_text().splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  ([A-Za-z0-9][A-Za-z0-9_.-]*)", line)
        require(match and match[2] not in hashes, f"Invalid checksum row: {line}")
        path = folder / match[2]
        require(not path.is_symlink() and path.is_file() and sha(path) == match[1], f"Changed file: {path}")
        hashes[path.name] = match[1]
    return hashes


def handoff(source, spec, version, signed):
    names = set(feeds.filenames(spec, version))
    sums = CONTRACT["checksums"]
    files = names | {sums}
    if signed:
        files.add(sums + ".sig")
    require(all(p.is_file() and not p.is_symlink() for p in source.iterdir()), "Invalid release file")
    difference = files ^ {p.name for p in source.iterdir()}
    require(not difference, f"Missing or unexpected downloads: {sorted(difference)}")
    hashes = checked(source, signed=signed)
    require(hashes.keys() == names, f"Check {sums} entries for {sorted(names ^ hashes.keys())}")
    feeds.check_downloads(source, spec, version)
    return hashes


def seal(folder):
    sums = folder / "SHA256SUMS"
    sums.write_text("".join(f"{sha(p)}  {p.name}\n" for p in sorted(folder.iterdir())))
    sign(sums)
    read_release(folder)


def read_release(folder, pin=None):
    hashes = checked(folder, pin=pin)
    require(set(hashes) | {"SHA256SUMS", "SHA256SUMS.sig"} == {p.name for p in folder.iterdir()},
            "Release has unexpected files")
    require(len(hashes) + 2 <= 1000 and all(p.stat().st_size < 2**31 for p in folder.iterdir()),
            "Exceeded GitHub release limits")
    return hashes


def payload(record):
    for _, _, deb, rpm, pkg in feeds.native(record["spec"], record["version"]):
        yield from (deb, rpm, pkg, pkg + ".sig")


def desktop(folder, assets, record):
    spec, version = record["spec"], record["version"]
    site = spec["source"]
    url = site + "/releases/download/" + CONTRACT["tag"].format(version=version)
    name = spec["packages"][0]
    if "windows" in spec:
        (folder / "bucket").mkdir(exist_ok=True)
        (folder / "bucket" / f"{name}.json").write_text(feeds.windows(assets, spec, version, site, url))
    if "mac" in spec:
        tap = folder / ("Casks" if "app" in spec["mac"] else "Formula")
        tap.mkdir(exist_ok=True)
        (tap / f"{name}.rb").write_text(feeds.mac(assets, spec, version, site, url))


def preflight(source, spec, version, work):
    hashes = handoff(source, spec, version, signed=False)
    record = dict(spec=spec, version=version)
    desktop(work, source, record)
    feeds.linux(source, work, [record], None, hashes, source=source, check_only=True)


def pack(snapshot):
    assets, metadata = snapshot / "assets", snapshot / "feeds"
    with zipfile.ZipFile(assets / "feeds.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(metadata.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(metadata))
    seal(assets)


def restore(snapshot, pin=None):
    assets = snapshot / "assets"
    read_release(assets, pin)
    state = json.loads((assets / "inventory.json").read_text())
    for record in state["apps"].values():
        require(record["spec"].get("license", "").strip(), "Missing inventory license")
        require(all((assets / p).is_file() for p in payload(record)), "Incomplete inventory")
    return state


def update(state, app, version, spec):
    records = state["apps"]
    if app in records:
        old = records[app]
        require(version_tuple(version) > version_tuple(old["version"]), "Version already published or older")
        dropped = set(old["spec"]["packages"]) - set(spec["packages"])
        require(dropped <= set(spec.get("replaces", [])), "Cannot drop a published package")


def build(snapshot, app, version, source, previous=None, provenance=None, pin=None):
    version_tuple(version)
    spec = manifest(app)
    expected = handoff(source, spec, version, signed=provenance is None)
    tag = f"{app}-v{version}"
    assets, metadata = snapshot / "assets", snapshot / "feeds"
    assets.mkdir()
    metadata.mkdir()
    state = restore(previous, pin) if previous else {"apps": {}, "history": []}
    update(state, app, version, spec)
    records = state["apps"]
    if old := records.get(app):
        state["history"].append({"app": app, "version": old["version"], "packages": old["spec"]["packages"],
                                 "pacman_release": old["spec"].get("pacman_release", 1),
                                 "tag": state["tag"], "digest": sha(previous / "assets" / CONTRACT["checksums"])})
    record = dict(spec=spec, version=version,
                  checksums=sha(source / CONTRACT["checksums"]), provenance=provenance)
    records[app] = record
    signer = feeds.signing_key()
    rotate = previous and state["signer"] != signer
    state["signer"] = signer
    state["parent"] = state["tag"] if previous else None
    state["tag"] = tag
    if previous:
        with zipfile.ZipFile(previous / "assets/feeds.zip") as z:
            for path in z.namelist():
                if (Path(path).parts[0] in {"Formula", "Casks", "bucket"}
                        and Path(path).stem not in spec.get("replaces", [])):
                    z.extract(path, metadata)
    desktop(metadata, source, record)
    packages, files = set(), set()
    for owner, item in records.items():
        for package in item["spec"]["packages"]:
            require(package not in packages, f"Package name already owned: {package}")
            packages.add(package)
        for name in payload(item):
            require(name not in files, f"Asset collision: {name}")
            files.add(name)
            if name.endswith(".sig") and (owner == app or rotate):
                continue
            folder = source if owner == app else previous / "assets"
            shutil.copyfile(folder / name, assets / name)
            if owner == app:
                require(sha(assets / name) == expected[name], f"Changed during staging: {name}")
    feeds.linux(assets, metadata, records.values(), f"{HUB}/releases/download/{tag}", expected,
                source=source, replace=rotate)
    for name, digest in expected.items():
        if name.endswith((".deb", ".pkg.tar.zst")):
            require(sha(assets / name) == digest, f"Tested bytes changed: {name}")
        if not name.endswith(".rpm"):
            require(sha(source / name) == digest, f"Source changed: {name}")
    (assets / "inventory.json").write_text(json.dumps(state, sort_keys=True, indent=2) + "\n")
    require({p.name for p in assets.iterdir() if p.name.endswith((".rpm", ".deb", ".zst"))}
            == {name for name in files if name.endswith((".rpm", ".deb", ".zst"))}, "Inventory mismatch")
    pack(snapshot)
    require(restore(snapshot) == state, "Inventory verification failed")
    return state


def activate(root, snapshot):
    pending = root / ".next"
    pending.unlink(missing_ok=True)
    pending.symlink_to(snapshot.name)
    pending.replace(root / "current")


def publish(root, app, version, source, provenance=None):
    root = root.resolve()
    root.mkdir(parents=True, exist_ok=True)
    version_tuple(version)
    manifest(app)
    target, current = root / f"{app}-v{version}", root / "current"
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = current.resolve(strict=True) if current.is_symlink() else None
        require(previous or not any(p.is_dir() and not p.name.startswith(".") and p != target
                                    for p in root.iterdir()), "Missing current snapshot")
        if target.exists():
            state = restore(target)
            item = state["apps"][app]
            require(state["tag"] == target.name and item["checksums"] == sha(source / CONTRACT["checksums"])
                    and item["provenance"] == provenance, "Conflicting retry")
            handoff(source, item["spec"], version, signed=provenance is None)
            if previous == target:
                return target
            require(state["parent"] == (previous.name if previous else None), "Stale retry")
        else:
            with tempfile.TemporaryDirectory(dir=root, prefix=".stage-") as tmp:
                stage = Path(tmp)
                build(stage, app, version, source.resolve(), previous, provenance)
                stage.rename(target)
        activate(root, target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app")
    parser.add_argument("version")
    parser.add_argument("source", type=Path)
    parser.add_argument("store", type=Path)
    parser.add_argument("--key-home", required=True, type=Path)
    parser.add_argument("--fingerprint", default=feeds.KEY)
    args = parser.parse_args()
    os.environ["GNUPGHOME"] = str(args.key_home.resolve(strict=True))
    feeds.KEY = args.fingerprint
    feeds.signing_key()
    print(publish(args.store, args.app, args.version, args.source))
