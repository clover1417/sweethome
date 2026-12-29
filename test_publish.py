"""Offline, signed integration tests. No package manager uses its host database."""
from concurrent.futures import ThreadPoolExecutor
import io
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zipfile

import feeds
import live
import publish as pub
import github
from feeds import output, run, sha


class Naming(unittest.TestCase):
    def test_package_names(self):
        expected = {
            "glim": ["glim-dictionary_amd64.deb", "Glim-macOS-arm64.zip", "Glim-Windows-x64.zip"],
            "mintop": ["mintop_1.2.3-1_arm64.deb", "mintop-1.2.3-linux-armv7.tar.gz"],
            "resa": ["resa_1.2.3_amd64.deb", "resa-desktop_1.2.3_arm64.deb"],
            "lunisolar": ["lunar-media_1.2.3-1_amd64.deb", "lunar-media-1.2.3-1.aarch64.rpm",
                            "lunar-media-1.2.3-8-x86_64.pkg.tar.zst", "lunar-ocr-data-1.2.3-8-any.pkg.tar.zst",
                            "lunisolar-1.2.3-linux-x86_64.tar.gz"],
        }
        for app, names in expected.items():
            spec = tomllib.loads((pub.APPS / f"{app}.toml").read_text())
            self.assertTrue(spec["source"].endswith("/" + app))
            files = list(feeds.filenames(spec, "1.2.3"))
            self.assertEqual(len(files), len(set(files)))
            self.assertIn(app + ".cdx.json", files)
            for name in names:
                self.assertIn(name, files)

    def test_no_personal_names(self):
        account = "https://github.com/clover1417/sweethome".split("/")[3]
        nickname = account.rstrip("0123456789")
        allowed = re.compile(rf"https://(?:(?:github\.com|raw\.githubusercontent\.com)/{account}/"
                             rf"|{account}\.github\.io/)"
                             rf"|^(?:brew tap |gh workflow run \S+ -R ){account}/sweethome(?=\s|$)"
                             rf"|^Copyright \(c\) \d{{4}} {account}$", re.M)
        for path in Path(".").rglob("*"):
            top = path.parts[0]
            if top == "__pycache__" or top.startswith(".") and top not in {".github", ".gitignore"}:
                continue
            with self.subTest(path=path):
                self.assertNotIn(nickname, str(path).lower())
                if path.is_file() and not path.is_symlink():
                    content = path.read_text(errors="ignore")
                    self.assertNotIn(nickname, allowed.sub("", content).lower(), str(path))


def native_fixture(folder, name, version, deb_version, arches=("x86_64", "aarch64")):
    program = name == "lunar-media"
    revision = 8 if program else 1
    conflict = "Conflicts: lunar\n" if program else ""
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        work = Path(tmp)
        spec = work / "test.spec"
        spec.write_text(f"""%global _rpmformat 4
%global __os_install_post %{{nil}}
Name: {name}
Version: {version}
Release: 1
License: MIT
Summary: Test
AutoReqProv: no
%description
Test
%install
mkdir -p %{{buildroot}}/usr/share/{name}
echo {version} > %{{buildroot}}/usr/share/{name}/version
{"mkdir -p %{buildroot}/usr/bin && ln -s lunisolar %{buildroot}/usr/bin/lunar" if program else ""}
%files
/usr/share/{name}
{"/usr/bin/lunar" if program else ""}
""")
        root = work / "root"
        target = root / "usr/share" / name
        target.mkdir(parents=True)
        (target / "version").write_text(version)
        if program:
            (root / "usr/bin").mkdir()
            (root / "usr/bin/lunar").symlink_to("lunisolar")
        for arch in arches:
            deb = feeds.ARCHES[arch]
            run("rpmbuild", "-bb", "--nodeps", "--quiet", "--target", arch, "--dbpath", work / "db",
                "--define", f"_topdir {work}", "--define", f"_tmppath {work}", spec)
            rpm, = (work / "RPMS" / arch).glob("*.rpm")
            shutil.move(rpm, folder / rpm.name)
            (work / ".PKGINFO").write_text(f"""pkgname = {name}
pkgver = {version}-{revision}
pkgdesc = Test
size = 5
arch = {arch}
license = MIT
""")
            run("bsdtar", "--zstd", "-cf", folder / f"{name}-{version}-{revision}-{arch}.pkg.tar.zst",
                ".PKGINFO", "-C", root, "usr", cwd=work)
            (root / "DEBIAN").mkdir(exist_ok=True)
            (root / "DEBIAN/control").write_text(f"""Package: {name}
Version: {deb_version}
Architecture: {deb}
Maintainer: Test <test@example.invalid>
{conflict}Description: Test
""")
            stem = name if name == "glim-dictionary" else f"{name}_{deb_version}"
            run("dpkg-deb", "--root-owner-group", "--build", root, folder / f"{stem}_{deb}.deb",
                stdout=subprocess.DEVNULL)


def fixture(folder, name, version, arches=("x86_64", "aarch64")):
    folder.mkdir()
    glim = name == "glim-dictionary"
    app = "glim" if glim else "lunisolar" if name == "lunar-media" else name
    native_fixture(folder, name, version, version if glim else version + "-1", arches)
    if name == "mintop":
        return folder
    if glim:
        for arch, machine in [("arm64", 0xaa64), ("x64", 0x8664)]:
            with zipfile.ZipFile(folder / f"Glim-Windows-{arch}.zip", "w") as z:
                for exe in ("glim", "glimw"):
                    z.writestr(f"Glim/bin/{exe}.exe", bytes(60) + (64).to_bytes(4, "little")
                               + b"PE\0\0" + machine.to_bytes(2, "little"))
            (folder / f"glim-{version}-windows-{arch}-setup.exe").write_bytes(b"MZ" + bytes(64))
        with zipfile.ZipFile(folder / "Glim-macOS-arm64.zip", "w") as z:
            z.writestr("Glim.app/Contents/Info.plist",
                       plistlib.dumps({"CFBundleShortVersionString": version}))
            z.writestr("Glim.app/Contents/MacOS/glim", b"\xcf\xfa\xed\xfe\x0c\0\0\x01")
    if name == "lunar-media":
        for arch, machine in (("x86_64", 62), ("aarch64", 183)):
            header = b"\x7fELF\x02\x01" + bytes(12) + machine.to_bytes(2, "little")
            portable_fixture(folder / f"{app}-{version}-linux-{arch}.tar.gz",
                             {app: header, "THIRD-PARTY.txt": b"Fixture"})
    return seal_fixture(folder, app, version)


def seal_fixture(folder, app, version):
    component = dict(type="application", name=app, version=version)
    sbom = dict(bomFormat="CycloneDX", specVersion="1.6", version=1,
                metadata=dict(component=component), components=[], dependencies=[])
    (folder / f"{app}.cdx.json").write_text(json.dumps(sbom))
    pub.seal(folder)
    return folder


def portable_fixture(path, programs):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in programs.items():
            item = tarfile.TarInfo(name)
            item.size = len(data)
            item.mode = 0o755
            tar.addfile(item, io.BytesIO(data))


def resa_archives(folder, version, *, wrong="", missing=""):
    formula = []
    for arch, cpu, elf, macho, pe in (("aarch64", "arm64", 183, 12, 0xaa64), ("x86_64", "x64", 62, 7, 0x8664)):
        stem = folder / f"resa-{version}-linux-{arch}.tar.gz"
        header = b"\x7fELF\x02\x01" + bytes(12) + elf.to_bytes(2, "little")
        programs = {name: header for name in ("resa", "resa-core", "resa-desktop") if name != missing}
        portable_fixture(stem, programs | {"THIRD-PARTY.txt": b"Fixture"})
        path = folder / f"resa-{version}-macos-{arch}.tar.gz"
        programs = {}
        for name in ("Resa", "resa-cli", "resa-core", "resa-platform"):
            if name != missing:
                machine = 7 if name == wrong else macho
                programs["Resa.app/Contents/MacOS/" + name] = b"\xcf\xfa\xed\xfe" + bytes([machine, 0, 0, 1])
        portable_fixture(path, programs | {"THIRD-PARTY.txt": b"Fixture"})
        formula.append(f'url "{path.name}"\nsha256 "{sha(path)}"\n')
        with zipfile.ZipFile(folder / f"resa-{version}-windows-{cpu}.zip", "w") as z:
            z.writestr("THIRD-PARTY.txt", "Fixture")
            for name in ("resa.exe", "resa-desktop.exe", "resa-core.exe", "resa-platform.exe"):
                if name != missing:
                    machine = 0x8664 if name == wrong else pe
                    z.writestr(name, b"MZ" + bytes(58) + (64).to_bytes(4, "little")
                               + b"PE\0\0" + machine.to_bytes(2, "little"))
        (folder / f"resa-{version}-windows-{cpu}-setup.exe").write_bytes(b"MZ")
    (folder / "resa.rb").write_text("".join(formula))


class Releases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir=Path.cwd())
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        keys = cls.root / "keys"
        keys.mkdir(mode=0o700)
        env = patch.dict(os.environ, GNUPGHOME=str(keys), TMPDIR=tmp.name, HOME=tmp.name)
        env.start()
        cls.addClassCleanup(env.stop)
        cls.addClassCleanup(run, "gpgconf", "--kill", "gpg-agent")
        for user in ("Owner", "Other"):
            run("gpg", "--batch", "--passphrase", "", "--quick-gen-key", user, "rsa2048", "sign", "1d")
        key = output("gpg", "--with-colons", "--fingerprint", "Owner").split("fpr:")[1].split(":")[8]
        pin = patch.object(feeds, "KEY", key)
        pin.start()
        cls.addClassCleanup(pin.stop)
        apps = cls.root / "apps"
        apps.mkdir()
        for app, name in (("glim", "glim-dictionary"), ("other", "other")):
            if app == "glim":
                spec = (pub.APPS / "glim.toml").read_text().replace('license = ""', 'license = "MIT"')
                spec = spec.replace('portable = "glim"', '')
            else:
                spec = ('name = "Other"\nlicense = "MIT"\narchitectures = ["x86_64","aarch64"]\n'
                        'packages = ["other"]\nsource = "https://github.com/example/other"')
            (apps / f"{app}.toml").write_text(spec)
        (apps / "blank.toml").write_text('license = ""')
        for app in ("lunisolar", "mintop", "resa"):
            text = (pub.APPS / f"{app}.toml").read_text()
            (apps / f"{app}.toml").write_text(text.replace('license = ""', 'license = "Test-only"'))
        config = patch.object(pub, "APPS", apps)
        config.start()
        cls.addClassCleanup(config.stop)
        cls.old = fixture(cls.root / "old", "glim-dictionary", "0.3.0")
        cls.new = fixture(cls.root / "new", "glim-dictionary", "0.3.1")
        cls.other = fixture(cls.root / "other", "other", "1.0.0")

    def setUp(self):
        self.store = self.root / self._testMethodName

    def release(self, name):
        app, version = {"old": ("glim", "0.3.0"), "new": ("glim", "0.3.1"), "other": ("other", "1.0.0")}[name]
        return pub.publish(self.store, app, version, getattr(self, name))

    def combined(self):
        current = self.store / "current"
        state = pub.restore(current)
        self.assertEqual(set(state["apps"]), {"glim", "other"})
        index = (current / "assets/Packages").read_text()
        for name in ("glim-dictionary", "other"):
            self.assertEqual(index.count(f"Package: {name}\n"), 2)
        self.assertTrue((current / "feeds/bucket/glim-dictionary.json").exists())
        self.assertTrue((current / "feeds/Casks/glim-dictionary.rb").exists())

    @unittest.skipUnless(os.geteuid() == 0, "pacman needs a disposable root namespace")
    def test_old_address(self):
        for channel in ("legacy", "sweethome"):
            with self.subTest(channel=channel):
                self.store = self.root / channel
                self.pacman_upgrade(channel == "legacy")

    def pacman_upgrade(self, legacy):
        first = self.release("old")
        work = self.store / ".machine"
        work.mkdir()
        for path in ("db/local", "db/sync", "root", "cache"):
            (work / path).mkdir(parents=True)
        base = (pub.LEGACY if legacy else pub.HUB) + "/releases/latest/download"
        files = self.store / "current" / ("legacy/assets" if legacy else "assets")
        client = work / "pacman.conf"
        client.write_text(f"""[options]
Architecture = x86_64
RootDir = {work}/root
DBPath = {work}/db
CacheDir = {work}/cache
LogFile = {work}/log
GPGDir = {os.environ["GNUPGHOME"]}
XferCommand = /bin/bash {work}/fetch %u %o

[{"glim" if legacy else "sweethome"}-x86_64]
SigLevel = Required
Server = {base}
""")
        (work / "fetch").write_text(f"""set -eu
[[ $1 == {base}/* ]]
cp "{files}/$(basename "$1")" "$2"
""")
        cmd = ["pacman", "--config", client, "--noconfirm"]
        installed = work / "root/usr/share/glim-dictionary/version"
        run(*cmd, "-Syu", "glim-dictionary")
        self.assertEqual(installed.read_text(), "0.3.0")
        self.release("new")
        run(*cmd, "-Syu")
        self.assertEqual(installed.read_text(), "0.3.1")
        run(*cmd, "-R", "glim-dictionary")
        self.assertFalse(installed.exists())
        pub.read_release(first / "legacy/assets")

    def test_live_upgrades(self):
        first = self.release("old")
        self.release("other")
        state = pub.restore(self.release("new"))
        for arch in ("x86_64", "aarch64"):
            for kind in ("deb", "rpm", "pacman"):
                with self.subTest(arch=arch, kind=kind):
                    rows = {name: rest for name, *rest in live.plan(state, kind, arch)}
                    current, previous, url, filename = rows["glim-dictionary"]
                    suffix = "" if kind == "deb" else "-1"
                    self.assertEqual((current, previous), ("0.3.1" + suffix, "0.3.0" + suffix))
                    self.assertEqual(url, pub.HUB + "/releases/download/glim-v0.3.0")
                    self.assertTrue((first / "assets" / filename).is_file())
                    self.assertEqual(rows["other"], ["1.0.0-1", "-", "-", "-"])
        state["history"][0].update(repository=pub.LEGACY, tag="v0.3.0")
        prior = next(live.plan(state, "deb", "aarch64"))
        self.assertEqual(prior[3:], (pub.LEGACY + "/releases/download/v0.3.0", "glim-dictionary_arm64.deb"))

    def test_parallel(self):
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.release, ["old", "other"]))
        self.combined()

    def test_sequential(self):
        first = self.release("old")
        second = self.release("other")
        self.assertFalse((second / "legacy").exists())
        last = self.release("new")
        self.combined()
        pub.restore(first)
        self.assertEqual(len(list((last / "legacy/assets").glob("*.rpm"))), 2)
        for path in (second / "assets").glob("other*"):
            self.assertEqual(sha(path), sha(last / "assets" / path.name))
        with self.assertRaises(ValueError):
            self.release("old")

    def test_bootstrap(self):
        archive = self.release("old") / "legacy/assets"
        for path in [*archive.glob("*.exe"), archive / "glim.cdx.json", archive / "SHA256SUMS", archive / "SHA256SUMS.sig"]:
            path.unlink()
        pub.seal(archive)
        config = pub.APPS / "glim.toml"
        previous = config.read_text()
        old_hash = tomllib.loads(previous)["archive"]["checksums"]
        config.write_text(previous.replace(old_hash, sha(archive / "SHA256SUMS")))
        self.addCleanup(config.write_text, previous)
        hub = self.root / "bootstrap"
        hub.mkdir()
        pub.bootstrap(hub, archive)
        record = pub.restore(hub)["apps"]["glim"]
        for name in pub.payload(record):
            self.assertEqual(sha(hub / "assets" / name), sha(archive / name))
        self.assertFalse((hub / "legacy").exists())

    def collect(self, folder, app, version, *, digest=None, annotated=False, tag_sha=None,
                artifact_name="verified-assets", expired=False, **changes):
        repo = pub.manifest(app)["source"]
        tag = "v" + version
        info = dict(conclusion="success", event="push", head_repository={"full_name": github.slug(repo)},
                    head_branch=tag, head_sha="a" * 40, path=".github/workflows/release.yml")
        info.update(changes)
        bundle = self.root / "bundle"
        with zipfile.ZipFile(bundle, "w") as z:
            for p in folder.iterdir():
                if p.name != "SHA256SUMS.sig":
                    z.write(p, p.name)
        artifact = dict(name=artifact_name, expired=expired, id=42, digest=digest or "sha256:" + sha(bundle))
        commit = {"type": "commit", "sha": tag_sha or info["head_sha"]}
        target = {"type": "tag", "sha": "b" * 40} if annotated else commit
        responses = {"actions/runs/42": info, "git/ref/tags/" + tag: {"object": target},
                     "git/tags/" + "b" * 40: {"object": commit},
                     "actions/runs/42/artifacts?per_page=100": {"artifacts": [artifact]}}

        def download(*args, stdout):
            self.assertEqual(args, ("gh", "api", f"repos/{github.slug(repo)}/actions/artifacts/42/zip"))
            stdout.write(bundle.read_bytes())

        def api(source, path):
            self.assertEqual(source, repo)
            return responses[path]

        with patch.multiple(github, api=api, run=download):
            source = self.root / (self._testMethodName + "-source")
            return source, github.collect(source, app, version, "42")

    def test_provenance(self):
        for change in (dict(event="pull_request"), dict(head_branch="main"), dict(head_branch="v0.3.0"),
                       dict(head_repository={"full_name": "fork/glim"}), dict(path=".github/workflows/test.yml"),
                       dict(conclusion="failure"), dict(tag_sha="b" * 40), dict(digest="sha256:wrong"),
                       dict(expired=True), dict(artifact_name="release-notes")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.collect(self.new, "glim", "0.3.1", **change)
        source, provenance = self.collect(self.new, "glim", "0.3.1", annotated=True)
        self.assertEqual(provenance["commit"], "a" * 40)
        self.assertEqual(pub.checked(source, signed=False), pub.checked(self.new))

    def test_handoff(self):
        source = shutil.copytree(self.other, self.root / "handoff")
        spec = pub.manifest("other")
        sbom = source / "other.cdx.json"
        sbom.unlink()
        with self.assertRaisesRegex(ValueError, "other.cdx.json"):
            self.collect(source, "other", "1.0.0")
        sbom.write_text((self.other / sbom.name).read_text().replace("1.0.0", "1.0.1"))
        for name in ("SHA256SUMS", "SHA256SUMS.sig"):
            (source / name).unlink()
        pub.seal(source)
        with self.assertRaisesRegex(ValueError, "CycloneDX"):
            pub.handoff(source, spec, "1.0.0", True)
        (source / "extra").touch()
        with self.assertRaisesRegex(ValueError, "extra"):
            pub.handoff(source, spec, "1.0.0", True)

    @unittest.skipUnless(Path("../mintop").is_dir(), "requires a sibling mintop checkout")
    def test_real_mintop(self):
        root = Path("../mintop")
        version = tomllib.loads((root / "Cargo.toml").read_text())["package"]["version"]
        stem = "mintop-" + version
        # The local build supplies Linux x86_64. Exercise the full upstream release gate
        # with small fixtures for the targets that cannot be built here.
        folder = fixture(self.root / "mintop", "mintop", version, arches=("aarch64",))
        real = root / "target/packages"
        files = {f"{stem}-1-x86_64.pkg.tar.zst", f"{stem}-1.x86_64.rpm",
                 f"{stem}-linux-x86_64.tar.gz", f"mintop_{version}-1_amd64.deb"}
        for name in files:
            shutil.copyfile(real / name, folder / name)
        for platform, header in {
            "linux-aarch64": b"\x7fELF\x02\x01" + bytes(12) + b"\xb7\0",
            "linux-armv7": b"\x7fELF\x01\x01" + bytes(12) + b"\x28\0" + bytes(16) + b"\0\x04\0\0",
            "macos-aarch64": b"\xcf\xfa\xed\xfe\x0c\0\0\x01",
            "macos-x86_64": b"\xcf\xfa\xed\xfe\x07\0\0\x01",
        }.items():
            with tarfile.open(folder / f"{stem}-{platform}.tar.gz", "w:gz") as tar:
                for name, data in (("mintop", header + bytes(32)), ("THIRD-PARTY.txt", b"Fixture")):
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    tar.addfile(item, io.BytesIO(data))
        for arch, machine in (("arm64", 0xaa64), ("x64", 0x8664)):
            exe = b"MZ" + bytes(58) + (64).to_bytes(4, "little") + b"PE\0\0" + machine.to_bytes(2, "little")
            with zipfile.ZipFile(folder / f"{stem}-windows-{arch}.zip", "w") as z:
                z.writestr("mintop.exe", exe)
                z.writestr("THIRD-PARTY.txt", "Fixture")
            (folder / f"{stem}-windows-{arch}-setup.exe").write_bytes(exe)
        repo = github.slug(pub.manifest("mintop")["source"])
        run("python3", "-B", root / "tools/package.py", "formula", "--out", folder,
            env=dict(os.environ, GITHUB_REPOSITORY=repo))
        run("python3", "-B", root / "tools/release.py", "v" + version, "--assets", folder)
        source, provenance = self.collect(folder, "mintop", version)
        previous = self.release("old")
        snapshot = pub.publish(self.store, "mintop", version, source, provenance=provenance)
        state = pub.restore(snapshot)
        self.assertEqual(state["apps"]["glim"], pub.restore(previous)["apps"]["glim"])
        record = state["apps"]["mintop"]
        assets = snapshot / "assets"
        self.assertEqual(record["provenance"], provenance)
        self.assertIn(f"Version: {version}-1\n", (assets / "Packages").read_text())
        # Stage Pages and the tap from the signed bundle, without any GitHub writes.
        pages = snapshot / "site"
        with patch.multiple(github, latest=lambda repo: state["tag"], upload=lambda *args: False,
                            metadata_commit=lambda *args: "head", api=lambda *args: {"object": {"sha": "head"}}):
            github.deploy(snapshot, pages)
        rpm = f"{stem}-1.x86_64.rpm"
        self.assertEqual(sha(assets / rpm), sha(pages / "rpm" / rpm))
        feeds.verify(pages / "rpm/repodata/repomd.xml", ".asc")
        base = f"{pub.HUB}/releases/download/mintop-v{version}/"
        bucket = json.loads((snapshot / "public/bucket/mintop.json").read_text())
        self.assertEqual(bucket["architecture"]["64bit"]["url"], base + stem + "-windows-x64.zip")
        formula = (snapshot / "public/Formula/mintop.rb").read_text().replace("#{version}", version)
        for arch in ("x86_64", "aarch64"):
            self.assertIn(base + stem + f"-macos-{arch}.tar.gz", formula)
        for name in pub.checked(folder, signed=False):
            if not name.endswith(".rpm"):
                self.assertEqual(sha(folder / name), sha(assets / name))
        binaries = []
        for name in sorted(files):
            path = assets / name
            if name.endswith(".deb"):
                data = subprocess.check_output(["dpkg-deb", "--fsys-tarfile", path])
                binary = subprocess.check_output(["bsdtar", "-xOf", "-", "usr/bin/mintop"], input=data)
            else:
                binary = subprocess.check_output(["bsdtar", "-xOf", path,
                                                  "mintop" if name.endswith(".gz") else "usr/bin/mintop"])
            binaries.append(binary)
        self.assertEqual(len(set(binaries)), 1)
        exe = self.root / "run-mintop"
        exe.write_bytes(binaries[0])
        exe.chmod(0o755)
        self.assertEqual(output(exe, "--version"), "mintop " + version)

    def test_resa(self):
        folder = self.root / "resa"
        folder.mkdir()
        version = "1.2.3"
        for name in ("resa", "resa-desktop"):
            native_fixture(folder, name, version, version)
        resa_archives(folder, version)
        seal_fixture(folder, "resa", version)
        source, provenance = self.collect(folder, "resa", version)
        snapshot = pub.publish(self.store, "resa", version, source, provenance=provenance)
        with zipfile.ZipFile(snapshot / "assets/feeds.zip") as z:
            formula = z.read("Formula/resa.rb").decode()
            bucket = json.loads(z.read("bucket/resa.json"))
        self.assertIn("depends_on :macos", formula)
        self.assertIn('libexec.install "Resa.app"', formula)
        self.assertIn('bin.install_symlink libexec/"Resa.app/Contents/MacOS/resa-cli" => "resa"', formula)
        self.assertIn('doc.install "THIRD-PARTY.txt"', formula)
        self.assertIn("Before uninstalling, quit Resa and run resa cleanup.", formula)
        self.assertIn('assert_equal "Resa #{version}", shell_output("#{bin}/resa --version").strip', formula)
        self.assertEqual(bucket["bin"], [["resa.exe", "resa"]])
        self.assertEqual(bucket["shortcuts"], [["resa-desktop.exe", "Resa"]])
        hook = "\n".join(bucket["pre_uninstall"])
        self.assertTrue(hook.startswith("if ($cmd -eq 'uninstall') {"))
        self.assertNotIn("uninstaller", bucket)
        self.assertIn(r'& "$dir\resa.exe" cleanup', hook)
        for text in ("$LASTEXITCODE", "Resa Personal CA", "proxy", "login", "Read-Host", "abort"):
            self.assertIn(text, hook)
        base = f"{pub.HUB}/releases/download/resa-v{version}/"
        for arch, cpu, key in (("x86_64", "x64", "64bit"), ("aarch64", "arm64", "arm64")):
            mac = f"resa-{version}-macos-{arch}.tar.gz"
            self.assertIn(base + mac, formula.replace("#{version}", version))
            self.assertIn(sha(folder / mac), formula)
            win = f"resa-{version}-windows-{cpu}.zip"
            self.assertEqual(bucket["architecture"][key], {"url": base + win, "hash": sha(folder / win)})

    def test_live_brew(self):
        apps = {app: {"spec": pub.manifest(app)} for app in ("glim", "mintop", "resa", "lunisolar")}
        state = {"apps": apps, "history": []}
        formulas = [("mintop", "--formula", "-"), ("resa", "--formula", "Resa.app")]
        self.assertEqual(list(live.plan(state, "brew", "x86_64")), formulas)
        self.assertEqual(list(live.plan(state, "brew", "arm64")),
                         [("glim-dictionary", "--cask", "Glim.app"), *formulas])

    def test_resa_programs(self):
        folder = self.root / "programs"
        folder.mkdir()
        spec = pub.manifest("resa")
        for check, programs in ((feeds.mac, ("Resa", "resa-cli", "resa-core", "resa-platform")),
                                (feeds.windows, ("resa.exe", "resa-desktop.exe", "resa-core.exe", "resa-platform.exe"))):
            for program in programs:
                for error in ("wrong", "missing"):
                    with self.subTest(program=program, error=error):
                        resa_archives(folder, "1.2.3", **{error: program})
                        with self.assertRaisesRegex(ValueError, re.escape(program)):
                            check(folder, spec, "1.2.3", pub.HUB, pub.HUB)

    def test_lunar_media(self):
        spec = pub.manifest("lunisolar")
        self.assertIn("lunar-media", spec["packages"])
        self.assertNotIn("lunar", spec["packages"])
        source = fixture(self.root / "lunar", "lunar-media", "1.0.0")
        with patch.object(pub, "manifest", return_value=spec | {"packages": ["lunar-media"]}):
            snapshot = pub.publish(self.store, "lunisolar", "1.0.0", source)
        index = (snapshot / "assets/Packages").read_text()
        self.assertEqual(index.count("Conflicts: lunar\n"), 2)
        deb = next(source.glob("*amd64.deb"))
        tree = self.root / "unpacked"
        run("dpkg-deb", "-R", deb, tree)
        control = tree / "DEBIAN/control"
        control.write_text(control.read_text().replace("Conflicts: lunar\n", ""))
        run("dpkg-deb", "--build", tree, deb)
        with self.assertRaisesRegex(ValueError, "Conflicts: lunar"):
            feeds.control(deb, "lunar-media", "1.0.0-1", "x86_64", None)

    def test_tampered_inventory(self):
        first = self.release("other")
        next((first / "assets").glob("*.rpm")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Changed file"):
            self.release("new")
        self.assertEqual((self.store / "current").resolve(), first)

    def test_draft_failure_and_retry(self):
        self.release("old")
        snapshot = self.release("new")
        heads = {pub.LEGACY: "v0.3.0", pub.HUB: "glim-v0.3.0"}
        branches = {repo: "old" for repo in heads}
        fail = True

        def upload(repo, tag, assets, commit):
            pub.read_release(assets)
            if fail and repo == pub.LEGACY:
                raise InterruptedError
            return heads[repo] != tag

        def api(repo, path, body=None, method=None):
            if body:
                self.assertFalse(body["force"])
                branches[repo] = body["sha"]
            return {"object": {"sha": branches[repo]}}

        def promote(*args):
            self.assertEqual(args[1:3], ("release", "edit"))
            heads["https://github.com/" + args[5]] = args[3]

        def attempt(n):
            restored = self.root / f"attempt{n}"
            shutil.copytree(snapshot / "assets", restored / "assets")
            github.deploy(restored, restored / "site")
            self.assertEqual(len(list((restored / "site/rpm").glob("*.rpm"))), 2)

        with patch.multiple(github, latest=heads.get, upload=upload, run=promote, api=api,
                            metadata_commit=lambda repo, folder, tag: tag):
            with self.assertRaises(InterruptedError):
                attempt(1)
            self.assertEqual(heads[pub.HUB], "glim-v0.3.0")
            self.assertEqual(set(branches.values()), {"old"})
            fail = False
            heads[pub.HUB] = "glim-v0.3.1"
            attempt(2)
            self.assertEqual(heads[pub.LEGACY], "v0.3.1")
            self.assertEqual(heads, branches)

    def test_setup(self):
        old_repo = Path("../glim-dictionary")
        for manager, path in (("apt-get", "apt/sources.list.d/sweethome.sources"),
                              ("dnf", "yum.repos.d/sweethome.repo"), ("zypper", "zypp/repos.d/sweethome.repo"),
                              ("pacman", "pacman.d/sweethome.conf")):
            with self.subTest(manager=manager):
                root = self.store / manager
                tools = root / "usr/bin"
                tools.mkdir(parents=True)
                (tools / manager).touch(mode=0o755)
                etc = root / "etc"
                config = etc / path
                config.parent.mkdir(parents=True)
                main = etc / "pacman.conf"
                main.write_text("[options]\n")
                key = root / "key"
                script = root / "setup"
                script.write_text(Path("setup.sh").read_text().replace("7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C",
                                                                        feeds.KEY))
                cmd = ["bash", script, "--root", root]
                (tools / "curl").write_text('#!/bin/bash\ncp "$FIXTURE" "${!#}"\n')
                (tools / "curl").chmod(0o755)
                (tools / "pacman-key").write_text('#!/bin/bash\n[[ $1 == --gpgdir && $2 == "$TREE"/* ]]\n')
                (tools / "pacman-key").chmod(0o755)
                env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", TREE=str(root), FIXTURE=str(key))
                key.write_text(output("gpg", "--armor", "--export", "Other") + "\n")
                denied = subprocess.run(cmd, env=env, capture_output=True, text=True)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("Check the published fingerprint", denied.stderr)
                self.assertFalse(config.exists())
                key.write_text(output("gpg", "--armor", "--export", "Owner") + "\n")
                command = {"apt-get": "apt install", "dnf": "dnf install", "zypper": "zypper install",
                           "pacman": "pacman -Syu"}[manager]
                added = run(*cmd, env=env, text=True, capture_output=True).stdout
                self.assertIn("Added the sweethome repository", added)
                self.assertIn(f"sudo {command} glim-dictionary", added)
                self.assertIn("--remove", added)
                initial = config.read_bytes()
                self.assertIn("already set up", run(*cmd, env=env, text=True, capture_output=True).stdout)
                self.assertEqual(config.read_bytes(), initial)
                self.assertIn("sweethome", config.read_text())
                self.assertTrue((etc / "sweethome/key.asc").is_file())
                config.write_bytes(initial + b"# edit\n")
                refused = subprocess.run([*cmd, "--remove"], env=env, capture_output=True, text=True)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("Back up your edits", refused.stderr)
                self.assertEqual(config.read_bytes(), initial + b"# edit\n")
                config.write_bytes(initial)
                removed = run(*cmd, "--remove", env=env, capture_output=True, text=True).stdout
                self.assertIn("Removed the sweethome repository", removed)
                self.assertFalse((etc / "sweethome").exists())
                run(*cmd, "--remove", env=env)
                self.assertFalse(config.exists())
                self.assertEqual(main.read_text(), "[options]\n")
                if old_repo.is_dir():
                    old = config.with_name(config.name.replace("sweethome", "glim"))
                    if manager == "pacman":
                        main.write_text("[options]\nInclude = /etc/pacman.d/glim.conf\n")
                        old.write_text(f"[glim-{os.uname().machine}]\nSigLevel = Required\nServer = "
                                       "https://github.com/clover1417/glim-dictionary/releases/latest/download\n")
                    else:
                        shutil.copyfile(old_repo / ("glim.sources" if manager == "apt-get" else "rpm/glim.repo"), old)
                    original = old.read_bytes()
                    run(*cmd, env=env)
                    run(*cmd, env=env)
                    self.assertFalse(config.exists())
                    self.assertIn("sweethome", old.read_text())
                    run(*cmd, "--remove", env=env)
                    self.assertEqual(old.read_bytes(), original)

    def test_changed(self):
        source = shutil.copytree(self.other, self.root / "changed")
        next(source.glob("*.deb")).write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "Changed file"):
            pub.publish(self.store, "other", "1.0.0", source)

    def test_wrong_signer(self):
        source = shutil.copytree(self.other, self.root / "wrong")
        run("gpg", "--batch", "--yes", "-u", "Other", "--detach-sign", source / "SHA256SUMS")
        with self.assertRaisesRegex(ValueError, "Unexpected signer"):
            pub.publish(self.store, "other", "1.0.0", source)

    def test_license(self):
        with self.assertRaisesRegex(ValueError, "license missing"):
            pub.publish(self.store, "blank", "1.0.0", self.other)

    def test_recovery(self):
        first = self.release("other")
        with patch.object(pub, "activate", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                self.release("new")
        self.assertEqual((self.store / "current").resolve(), first)
        self.assertEqual(self.release("new"), self.release("new"))
        self.combined()
