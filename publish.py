"""Stage one tested release. Only a verified snapshot can become current."""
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
LEGACY = "https://github.com/clover1417/glim-dictionary"


def version_tuple(version):
    require(re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", version), "Expected X.Y.Z")
    return tuple(map(int, version.split(".")))


def manifest(app, archive=False):
    require(re.fullmatch("[a-z][a-z0-9-]*", app), "Invalid app")
    spec = tomllib.loads((APPS / f"{app}.toml").read_text())
    old = spec.pop("archive", {})
    if archive:
        spec["license"] = old["license"]
        spec["archived"] = True
    require(spec.get("license", "").strip(), f"{app}: license missing. Set it in apps/{app}.toml before publishing.")
    require(re.fullmatch(r"https://github\.com/[\w.-]+/" + app, spec["source"]), f"Check the source URL for {app}")
    require(spec["architectures"] == list(feeds.ARCHES)[:2], "Both Linux architectures required")
    require(spec["packages"] and all(re.fullmatch("[a-z0-9][a-z0-9-]*", p) for p in spec["packages"]),
            "Invalid package list")
    return spec


def checked(folder, signed=True):
    sums = folder / CONTRACT["checksums"]
    if signed:
        verify(sums)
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


def read_release(folder):
    hashes = checked(folder)
    require(set(hashes) | {"SHA256SUMS", "SHA256SUMS.sig"} == {p.name for p in folder.iterdir()},
            "Release has unexpected files")
    require(len(hashes) + 2 <= 1000 and all(p.stat().st_size < 2**31 for p in folder.iterdir()),
            "Exceeded GitHub release limits")
    return hashes


def payload(record):
    for name in feeds.filenames(record["spec"], record["version"]):
        yield name
        if name.endswith(".pkg.tar.zst"):
            yield name + ".sig"


def seed(source):
    old = tomllib.loads((APPS / "glim.toml").read_text())["archive"]
    require(sha(source / "SHA256SUMS") == old["checksums"], "Unexpected Glim archive")
    hashes = checked(source)
    record = dict(spec=manifest("glim", True), version=old["version"], tag="v" + old["version"],
                  repository=old["repository"], checksums=old["checksums"])
    require(set(payload(record)) <= hashes.keys(), "Incomplete Glim archive")
    return record


def desktop(folder, assets, record):
    spec, version = record["spec"], record["version"]
    site = record["repository"]
    url = site + "/releases/download/" + record["tag"]
    name = spec["packages"][0]
    if "windows" in spec:
        (folder / "bucket").mkdir(exist_ok=True)
        (folder / "bucket" / f"{name}.json").write_text(feeds.windows(assets, spec, version, site, url))
    if "mac" in spec:
        tap = folder / ("Casks" if "app" in spec["mac"] else "Formula")
        tap.mkdir(exist_ok=True)
        (tap / f"{name}.rb").write_text(feeds.mac(assets, spec, version, site, url))


def generate(root, records, tag, new, legacy=False):
    assets, metadata = root / "assets", root / "feeds"
    metadata.mkdir()
    url = f"{LEGACY if legacy else HUB}/releases/download/{tag}"
    feeds.linux(assets, metadata, records, url, "glim" if legacy else "sweethome", new)
    for record in records:
        desktop(metadata, assets, record)


def pack(snapshot):
    assets, metadata = snapshot / "assets", snapshot / "feeds"
    with zipfile.ZipFile(assets / "feeds.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(metadata.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(metadata))
    seal(assets)


def restore(snapshot):
    assets = snapshot / "assets"
    read_release(assets)
    state = json.loads((assets / "inventory.json").read_text())
    for record in state["apps"].values():
        require(record["spec"].get("license", "").strip(), "Missing inventory license")
        require(all((assets / p).is_file() for p in payload(record)), "Incomplete inventory")
    return state


def bootstrap(snapshot, archive):
    record = seed(archive)
    assets = snapshot / "assets"
    assets.mkdir()
    for name in payload(record):
        shutil.copyfile(archive / name, assets / name)
    tag = "glim-v" + record["version"]
    generate(snapshot, [record], tag, set())
    state = {"tag": tag, "parent": None, "history": [], "apps": {"glim": record}}
    (assets / "inventory.json").write_text(json.dumps(state, indent=2) + "\n")
    pack(snapshot)


def build(snapshot, app, version, source, previous=None, archive=None, provenance=None):
    version_tuple(version)
    spec = manifest(app)
    expected = handoff(source, spec, version, signed=provenance is None)
    names = expected.keys()
    tag = f"{app}-v{version}"
    assets = snapshot / "assets"
    assets.mkdir()
    state = {"apps": {}, "history": []}
    if previous:
        state = restore(previous)
        archive = previous / "assets"
    elif archive:
        state["apps"]["glim"] = seed(archive)
    records = state["apps"]
    if app in records:
        old = records[app]
        require(version_tuple(version) > version_tuple(old["version"]), "Version already published or older")
        require(set(old["spec"]["packages"]) <= set(spec["packages"]), "Cannot drop a published package")
        state["history"].append({k: old[k] for k in ("repository", "tag", "version")} |
                                {"app": app, "packages": old["spec"]["packages"],
                                 "pacman_release": old["spec"].get("pacman_release", 1)})
    record = dict(spec=spec, version=version, repository=HUB, tag=tag,
                  checksums=sha(source / CONTRACT["checksums"]), provenance=provenance)
    records[app] = record
    state["parent"] = state.get("tag")
    state["tag"] = tag
    packages, files = set(), set()
    for owner, item in records.items():
        for package in item["spec"]["packages"]:
            require(package not in packages, f"Package name already owned: {package}")
            packages.add(package)
        for name in payload(item):
            require(name not in files, f"Asset collision: {name}")
            files.add(name)
            if owner != app:
                shutil.copyfile(archive / name, assets / name)
    for name in names:
        shutil.copyfile(source / name, assets / name)
        require(sha(assets / name) == expected[name], f"Changed during staging: {name}")
    generate(snapshot, records.values(), tag, set(names))
    for name in names:
        if not name.endswith(".rpm"):
            require(sha(assets / name) == expected[name], f"Tested bytes changed: {name}")
    if app == "glim":
        # The old Pages job requires exactly two RPMs. Its latest release must stay Glim-only.
        legacy = snapshot / "legacy"
        old_assets = legacy / "assets"
        old_assets.mkdir(parents=True)
        for name in payload(record):
            os.link(assets / name, old_assets / name)
        compat = record | {"repository": LEGACY, "tag": "v" + version}
        generate(legacy, [compat], compat["tag"], set(), legacy=True)
        seal(old_assets)
        # Keep enough signed data in the hub to resume after either repository switches.
        shutil.copytree(legacy / "feeds", snapshot / "feeds/legacy/feeds")
        extras = snapshot / "feeds/legacy/assets"
        extras.mkdir()
        for path in old_assets.iterdir():
            if path.name not in files:
                shutil.copyfile(path, extras / path.name)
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


def publish(root, app, version, source, archive=None, provenance=None):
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
            require(state.get("parent") == (previous.name if previous else None), "Stale retry")
        else:
            with tempfile.TemporaryDirectory(dir=root, prefix=".stage-") as tmp:
                stage = Path(tmp)
                build(stage, app, version, source.resolve(), previous, archive, provenance)
                stage.rename(target)
        activate(root, target)
    return target


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app")
    parser.add_argument("version")
    parser.add_argument("source", type=Path)
    parser.add_argument("store", type=Path)
    parser.add_argument("--archive", type=Path, help="Signed Glim 0.3.0 release for the first snapshot")
    parser.add_argument("--key-home", required=True, type=Path)
    parser.add_argument("--fingerprint", default=feeds.KEY)
    args = parser.parse_args()
    os.environ["GNUPGHOME"] = str(args.key_home.resolve(strict=True))
    if args.fingerprint == feeds.KEY and not (args.store / "current").is_symlink() and not args.archive:
        parser.error("Initialize from the signed 0.3.0 release with --archive")
    feeds.KEY = args.fingerprint
    print(publish(args.store, args.app, args.version, args.source, args.archive))
