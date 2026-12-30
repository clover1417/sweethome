"""Generate and check native indexes using the package bytes that will ship."""
import email.utils
import gzip
import hashlib
import json
import os
import plistlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import textwrap
import tomllib
import xml.etree.ElementTree as xml
import zipfile
from pathlib import Path

KEY = "7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C"
ARCHES = {"x86_64": "amd64", "aarch64": "arm64", "any": "all"}
CONTRACT = tomllib.loads(Path(__file__).with_name("CONTRACT").read_text())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def run(*cmd, **kwargs):
    return subprocess.run(cmd, check=True, **kwargs)


def output(*cmd):
    return subprocess.check_output(cmd, text=True, stderr=subprocess.PIPE if cmd[0] == "gpg" else None).strip()


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


class RetiredSigner(ValueError):
    pass


def verify(path, suffix=".sig", *, pin=None):
    status = output("gpg", "--quiet", "--batch", "--no-auto-key-retrieve", "--status-fd=1",
                    "--verify", str(path) + suffix, path)
    valid = [line.split() for line in status.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
    require(len(valid) == 1 and valid[0][-1] == KEY and "[GNUPG:] EXPSIG " not in status,
            f"Unexpected signer: {path}")
    if re.search(r"^\[GNUPG:\] (?:REVKEYSIG|EXPKEYSIG) ", status, re.M):
        if not pin:
            raise RetiredSigner(f"Expired or revoked signing subkey: {path}")
        require(sha(path) == pin, "Snapshot differs from protected main")
    else:
        require(not pin, "Unexpected recovery digest")


def key_records(rows):
    result = {}
    for row in rows.splitlines():
        fields = row.split(":")
        if fields[0] in ("sec", "ssb", "pub", "sub"):
            key = fields
        elif fields[0] == "fpr":
            result[fields[9]] = key
    return result


def signing_key(home=None, public=None):
    gpg = ["gpg", "--homedir", home or os.environ["GNUPGHOME"], "--no-options", "--batch"]
    records = key_records(output(*gpg, "--with-colons", "--list-secret-keys", KEY))
    require(records.pop(KEY)[14] == "#", "Keep the primary key out of CI.")
    found = [f for f, row in records.items() if row[14] == "+"]
    require(len(found) == 1, "CI needs exactly one signing subkey.")
    sub = records[found[0]]
    require(sub[11] == "s" and sub[6] and sub[1] not in ("e", "r", "d", "i"),
            "Use a valid signing subkey with an expiry date.")
    if public is not None:
        certificate = subprocess.check_output([*gpg, "--export", KEY])
        expected = subprocess.check_output([*gpg, "--dearmor"], input=public)
        require(certificate == expected, "The signing subkey or its certificate is missing from main. "
                "Push sweethome.asc and setup.sh together, then run Publish packages again.")
    return found[0]


def sign(path, suffix=".sig"):
    armor = [] if suffix == ".sig" else ["--armor"]
    run("gpg", "--batch", "-u", signing_key() + "!", *armor, "-o", str(path) + suffix, "--detach-sign", path)
    verify(path, suffix)


def pattern(spec, kind):
    app = spec["source"].rsplit("/", 1)[1]
    return CONTRACT.get(app, {}).get(kind, CONTRACT["files"][kind])


def deb_version(spec, version):
    return pattern(spec, "deb_version").format(version=version)


def filename(spec, version, kind, arch=None, package=None):
    return pattern(spec, kind).format(
        app=spec["source"].rsplit("/", 1)[1], version=version, arch=arch, package=package,
        deb_version=deb_version(spec, version), deb_arch=ARCHES.get(arch),
        rpm_arch="noarch" if arch == "any" else arch, pacman_release=spec.get("pacman_release", 1))


def native(spec, version):
    for package in spec["packages"]:
        for arch in (["any"] if package in spec.get("independent", []) else spec["architectures"]):
            yield (package, arch, *(filename(spec, version, kind, arch, package)
                                   for kind in ("deb", "rpm", "pacman")))


def sbom_name(spec):
    return CONTRACT["sbom"].format(app=spec["source"].rsplit("/", 1)[1])


def filenames(spec, version):
    for _, _, *names in native(spec, version):
        yield from names
    for arch in spec["architectures"] if "portable" in spec else spec.get("portable_architectures", []):
        yield filename(spec, version, "portable", arch)
    for arch in spec.get("windows", {}).get("architectures", []):
        yield filename(spec, version, "windows", arch)
        yield filename(spec, version, "installer", arch)
    if "mac" in spec:
        for arch in spec["mac"]["architectures"]:
            yield filename(spec, version, "mac", arch)
        if "app" not in spec["mac"]:
            yield filename(spec, version, "formula")
    yield sbom_name(spec)


def audit(path, names, notices=False):
    if notices:
        require(any(n.endswith("/glim/NOTICE.md") for n in names), f"Missing notices: {path}")
    for name in names:
        item = Path(name.replace("\\", "/"))
        require(not item.is_absolute() and not set(item.parts) & {".git", ".github", "..", "src"}
                and item.suffix.lower() not in {".cpp", ".mm", ".h", ".pdb", ".py", ".key"}
                and not item.name.lower().startswith("glim-test-"), f"Unexpected {item} in {path}")


def portable_headers(path, programs, size):
    headers = {}
    with tarfile.open(path, "r:gz") as archive:
        for member in archive:
            name = member.name
            if name in programs or name == "THIRD-PARTY.txt":
                require(member.isfile() and member.size and name not in headers, f"{path}: invalid {name}")
                headers[name] = archive.extractfile(member).read(size)
        audit(path, archive.getnames())
    for name in (*programs, "THIRD-PARTY.txt"):
        require(name in headers, f"{path}: missing {name}")
    del headers["THIRD-PARTY.txt"]
    return headers


def check_downloads(folder, spec, version):
    app = spec["source"].rsplit("/", 1)[1]
    sbom = json.loads((folder / sbom_name(spec)).read_text())
    component = sbom.get("metadata", {}).get("component", {})
    require(sbom.get("bomFormat") == CONTRACT["format"] and sbom.get("specVersion") == CONTRACT["spec_version"]
            and component.get("type") == "application" and component.get("name") == app
            and component.get("version") == version and isinstance(sbom.get("components"), list)
            and isinstance(sbom.get("dependencies"), list), f"Expected a CycloneDX SBOM for {app} {version}")
    for arch in spec.get("portable_architectures", []):
        path = folder / filename(spec, version, "portable", arch)
        programs = [app, *spec.get("portable_helpers", [])]
        for name, header in portable_headers(path, programs, 40).items():
            require(header[:6] == b"\x7fELF" + bytes([1 if arch == "armv7" else 2, 1])
                    and int.from_bytes(header[18:20], "little") == {"x86_64": 62, "aarch64": 183, "armv7": 40}[arch]
                    and (arch != "armv7" or int.from_bytes(header[36:], "little") & 0x400),
                    f"Wrong ELF architecture: {path}: {name}")
    for arch in spec.get("windows", {}).get("architectures", []):
        path = folder / filename(spec, version, "installer", arch)
        with path.open("rb") as stream:
            require(stream.read(2) == b"MZ", f"Expected a Windows installer: {path}")


def check_command(deb, rpm, pkg, command):
    entry = re.compile(rf"^[-l]..x\S*\s+.*\s(?:\.?/)?usr/bin/{re.escape(command)}(?: -> .*)?$", re.M)
    for path in (deb, rpm, pkg):
        listing = output("dpkg-deb", "--contents", path) if path == deb else output("bsdtar", "-tvf", path)
        require(entry.search(listing), f"{path}: include the executable /usr/bin/{command}")


def control(path, name, version, arch, portable):
    text = output("dpkg-deb", "--field", path)
    fields = [s.lower() for s in re.findall(r"^([\w-]+):", text, re.M)]
    require(len(fields) == len(set(fields)) and not set(fields) & {"filename", "size", "sha256", "md5sum"}
            and "\n\n" not in text, f"Ambiguous control: {path}")
    for field in (f"Package: {name}", f"Version: {version}", f"Architecture: {ARCHES[arch]}"):
        require(field in text.splitlines(), f"{path}: expected {field}")
    if conflict := CONTRACT.get(name, {}).get("deb_conflicts"):
        conflicts = output("dpkg-deb", "--field", path, "Conflicts")
        require(conflict in re.split(r"\s*,\s*", conflicts), f"{path}: declare Conflicts: {conflict}")
    if portable:
        archive = path.parent / f"{portable}-linux-{arch}.tar.xz"
        with subprocess.Popen(["ar", "p", path, "data.tar.xz"], stdout=subprocess.PIPE) as proc:
            digest = hashlib.file_digest(proc.stdout, "sha256").hexdigest()
        require(proc.returncode == 0 and digest == sha(archive), f"Debian payload mismatch: {path}")
        with tarfile.open(archive) as tar:
            audit(archive, tar.getnames(), notices=True)
            binary, = (m for m in tar if Path(m.name) == Path("opt", portable, "bin", portable))
            require(binary.isfile(), f"Expected a regular executable: {archive}")
            header = tar.extractfile(binary).read(20)
            require(header[:6] == b"\x7fELF\x02\x01" and
                    int.from_bytes(header[18:], "little") == {"x86_64": 62, "aarch64": 183}[arch],
                    f"Wrong ELF architecture: {archive}")
    return f"{text}\nFilename: ./{path.name}\nSize: {path.stat().st_size}\nSHA256: {sha(path)}\n\n"


def apt(assets, records):
    index, packed, release = (assets / name for name in ("Packages", "Packages.gz", "Release"))
    index.write_text("".join(records))
    packed.write_bytes(gzip.compress(index.read_bytes(), mtime=0))
    header = f"Origin: Sweethome\nLabel: Sweethome\nDate: {email.utils.formatdate(usegmt=True)}\n"
    release.write_text(header + "Architectures: amd64 arm64\nSHA256:\n" + "".join(
        f" {sha(p)} {p.stat().st_size} {p.name}\n" for p in (index, packed)))
    signed = assets / "InRelease"
    run("gpg", "--batch", "-u", signing_key() + "!", "-o", signed, "--clearsign", release)
    sign(release, ".gpg")
    require(subprocess.check_output(["gpg", "--quiet", "--batch", "--decrypt", signed], stderr=subprocess.PIPE) == release.read_bytes()
            and gzip.decompress(packed.read_bytes()) == index.read_bytes(), "APT verification failed")


def pacman(assets, arch, packages, *, check_only=False):
    repo = f"sweethome-{arch}"
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        run("repo-add", "-q", Path(tmp) / f"{repo}.db.tar.gz", *packages)
        for ext in ("db", "files"):
            path = assets / f"{repo}.{ext}"
            shutil.copyfile(Path(tmp) / path.name, path)
            found = {}
            with tarfile.open(path) as db:
                for item in db:
                    if item.name.endswith("/desc"):
                        data = db.extractfile(item).read().decode()
                        fields = dict(re.findall(r"^%(\w+)%\n([^\n]+)", data, re.M))
                        require(fields["FILENAME"] not in found, "Duplicate pacman entry")
                        found[fields["FILENAME"]] = (fields["NAME"], fields["VERSION"],
                                                     fields["ARCH"], fields["SHA256SUM"])
            require(found == {p.name: v for p, v in packages.items()}, f"Wrong package set: {path}")
            if not check_only:
                sign(path)


def check_rpm(path, db, package, arch, version, new, *, check_only=False, replace=False):
    args = ["--dbpath", db]
    def query(fmt):
        return output("rpm", *args, "-qp", "--qf", fmt, *(["--nosignature"] if replace else []), path)

    identity = query("%{NAME} %{EPOCHNUM} %{VERSION} %{RELEASE} %{ARCH}")
    require(identity == f"{package} 0 {version} 1 {'noarch' if arch == 'any' else arch}", identity)
    if replace or new and query("%{RSAHEADER} %{DSAHEADER} %{SIGPGP} %{SIGGPG}") == "(none) (none) (none) (none)":
        if check_only:
            run("rpmkeys", *args, "--nosignature", "-K", path)
            return
        header = query("%{SHA256HEADER}")
        run("rpmsign", *args, "--define", f"_openpgp_sign_id {signing_key()}!", "--resign" if replace else "--addsign", path)
        require(re.fullmatch("[a-f0-9]{64}", header) and query("%{SHA256HEADER}") == header,
                f"RPM header or payload digest changed: {path}")
    checked = output("rpmkeys", *args, "-Kv", path)
    require(re.search(r"Signature.*\bOK\b", checked, re.I), checked)


def rpm_index(assets, repo, url):
    repo.mkdir()
    run("createrepo_c", "--quiet", "--general-compress-type", "gz", "--baseurl", url + "/",
        "--outputdir", repo, assets)
    index = repo / "repodata/repomd.xml"
    for entry in xml.parse(index).findall("{*}data"):
        path = repo / entry.find("{*}location").get("href")
        require(sha(path) == entry.findtext("{*}checksum"), f"Bad RPM metadata: {path}")
        if entry.get("type") == "primary":
            with gzip.open(path) as stream:
                packages = xml.parse(stream).getroot()
            found = {p.find("{*}location").get("href"): p.findtext("{*}checksum") for p in packages}
            require(len(packages) == len(found) and found == {p.name: sha(p) for p in assets.glob("*.rpm")},
                    "Wrong RPM package set")
    require(xml.parse(index).find("{*}data[@type='primary']") is not None, "Missing primary RPM index")
    sign(index, ".asc")
    size = sum(p.stat().st_size for p in [*assets.glob("*.rpm"), *repo.rglob("*")])
    require(size < 1_000_000_000, f"Pages needs {size} bytes, over 1 GB")


def linux(assets, feeds, records, url, new, *, source=None, check_only=False, replace=False):
    debs, packages = [], {"x86_64": {}, "aarch64": {}}
    with tempfile.TemporaryDirectory(dir=assets.parent) as tmp:
        key, db = Path(tmp) / "key.asc", Path(tmp) / "db"
        with key.open("wb") as stream:
            run("gpg", "--armor", "--export", KEY, stdout=stream)
        run("rpmkeys", "--dbpath", db, "--import", key)
        for record in records:
            spec, version = record["spec"], record["version"]
            for name, arch, deb, rpm, pkg in native(spec, version):
                portable = spec.get("portable") if deb in new else None
                debs.append(control((source if portable else assets) / deb, name, deb_version(spec, version),
                                    arch, portable))
                check_rpm(assets / rpm, db, name, arch, version, rpm in new, check_only=check_only, replace=replace and rpm not in new)
                path = assets / pkg
                if command := CONTRACT.get(name, {}).get("command"):
                    check_command(assets / deb, assets / rpm, path, command)
                if not check_only:
                    if pkg in new or replace:
                        sign(path)
                    else:
                        verify(path)
                for cpu in packages:
                    if arch in (cpu, "any"):
                        pkgver = f"{version}-{spec.get('pacman_release', 1)}"
                        packages[cpu][path] = (name, pkgver, arch, sha(path))
    for arch, files in packages.items():
        pacman(feeds if check_only else assets, arch, files, check_only=check_only)
    if not check_only:
        apt(assets, debs)
        rpm_index(assets, feeds / "rpm", url)


def windows(assets, spec, version, site, url):
    win = spec["windows"]
    entry = {"version": version, "homepage": site, "license": spec["license"],
             "description": spec["description"], "architecture": {}}
    if "directory" in win:
        entry["extract_dir"] = win["directory"]
    if "shortcut" in win:
        entry["shortcuts"] = [[win["shortcut"].replace("/", "\\"), spec["name"]]]
    entry["bin"] = [[win["bin"].replace("/", "\\"), spec["packages"][0]]]
    if cleanup := win.get("cleanup"):
        entry["pre_uninstall"] = [
            "if ($cmd -eq 'uninstall') {",
            "    try {",
            f'        & "$dir\\{win["bin"]}" {cleanup}',
            "        if ($LASTEXITCODE -ne 0) { throw 'Cleanup failed.' }",
            "    } catch {",
            f'        Write-Warning "Cleanup failed. {win["cleanup_warning"]}"',
            "        if ((Read-Host 'Uninstall anyway? [y/N]') -notmatch '^(y|yes)$') {",
            "            abort 'Uninstall cancelled.'",
            "        }",
            "    }",
            "}",
        ]
    programs = [win[field] for field in ("bin", "shortcut", "helper") if field in win]
    programs.extend(win.get("helpers", []))
    for arch in win["architectures"]:
        path = assets / filename(spec, version, "windows", arch)
        with zipfile.ZipFile(path) as z:
            require(not z.testzip(), f"Corrupt archive: {path}")
            names = z.namelist()
            audit(path, names, "portable" in spec)
            directory = Path(win.get("directory", ""))
            if notices := win.get("notices"):
                name = (directory / notices).as_posix()
                require(names.count(name) == 1 and z.getinfo(name).file_size, f"{path}: missing or invalid {name}")
            for program in programs:
                name = (directory / program).as_posix()
                require(names.count(name) == 1, f"{path}: missing or duplicate {name}")
                binary = z.read(name)
                offset = int.from_bytes(binary[60:64], "little")
                require(binary[offset:offset+4] == b"PE\0\0" and
                        int.from_bytes(binary[offset+4:offset+6], "little") ==
                        {"x64": 0x8664, "arm64": 0xaa64}[arch], f"Wrong PE architecture: {path}: {name}")
        target = "64bit" if arch == "x64" else "arm64"
        entry["architecture"][target] = {"url": f"{url}/{path.name}", "hash": sha(path)}
    return json.dumps(entry, indent=4) + "\n"


def mac(assets, spec, version, site, url):
    mac = spec["mac"]
    name = spec["packages"][0]
    bundle = mac.get("bundle")
    prefix = f"{bundle}/Contents/MacOS/" if bundle else ""
    hashes = {}
    for arch in mac["architectures"]:
        path = assets / filename(spec, version, "mac", arch)
        if "app" in mac:
            with zipfile.ZipFile(path) as z:
                require(not z.testzip(), f"Corrupt archive: {path}")
                audit(path, z.namelist(), "portable" in spec)
                base = mac["app"] + "/Contents/"
                info = plistlib.loads(z.read(base + "Info.plist"))
                require(info["CFBundleShortVersionString"] == version, f"Wrong version: {path}")
                with z.open(base + "MacOS/" + mac["bin"]) as binary:
                    headers = {mac["bin"]: binary.read(8)}
        else:
            programs = [prefix + program for program in (mac["bin"], *mac.get("helpers", []))]
            headers = portable_headers(path, programs, 8)
        for program, header in headers.items():
            require(header[:4] == b"\xcf\xfa\xed\xfe" and int.from_bytes(header[4:], "little")
                    == (0x01000007 if arch == "x86_64" else 0x0100000C), f"Wrong Mach-O: {path}: {program}")
        hashes[arch] = sha(path)

    def link(arch):
        return url.replace("v" + version, "v#{version}") + "/" + filename(spec, "#{version}", "mac", arch)

    if "app" not in mac:
        formula = (assets / filename(spec, version, "formula")).read_text()
        for arch, digest in hashes.items():
            require(digest in formula and filename(spec, version, "mac", arch) in formula,
                    f"Formula does not match the {arch} archive")
        requires = ""
        install = f'bin.install "{mac["bin"]}"'
        extra = ""
        if bundle:
            # Without preserve_rpath Homebrew renames the Qt libraries inside the app, which breaks its signature.
            requires = "\n  depends_on :macos\n  preserve_rpath"
            install = f'''libexec.install "{bundle}"
    bin.install_symlink libexec/"{prefix}{mac["bin"]}" => "{name}"'''
            if caveats := mac.get("caveats"):
                extra = f'''
  def caveats
    <<~EOS
{textwrap.indent(caveats.strip(), "      ")}
    EOS
  end
'''
            extra += f'''
  test do
    assert_equal "{spec["name"]} #{{version}}", shell_output("#{{bin}}/{name} --version").strip
  end
'''
        return f'''class {name.capitalize()} < Formula
  desc "{spec["description"]}"
  homepage "{site}"
  version "{version}"
  license "{spec["license"]}"{requires}

  on_macos do
    on_arm do
      url "{link('aarch64')}"
      sha256 "{hashes["aarch64"]}"
    end
    on_intel do
      url "{link('x86_64')}"
      sha256 "{hashes["x86_64"]}"
    end
  end

  def install
    {install}
    doc.install "THIRD-PARTY.txt"
  end
{extra}end
'''
    return f'''cask "{name}" do
  arch arm: "arm64", intel: "x86_64"

  version "{version}"
  sha256 arm:   "{hashes["arm64"]}",
         intel: "{hashes["x86_64"]}"

  url "{link('#{arch}')}"
  name "{spec["name"]}"
  desc "{spec["description"]}"
  homepage "{site}"

  depends_on macos: :{mac["minimum"]}

  app "{mac["app"]}"
end
'''
