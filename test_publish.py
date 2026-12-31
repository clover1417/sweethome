"""Offline, signed integration tests. No package manager uses its host database."""
import base64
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
import time
import tomllib
import unittest
from unittest.mock import patch
import zipfile

import feeds
import live
import publish as pub
import github
import key
from feeds import output, run, sha


GLIM = ("glim-dict", "glim-dictionary")


class Naming(unittest.TestCase):
    def test_package_names(self):
        expected = {
            "glim": ["glim-dict_amd64.deb", "Glim-macOS-arm64.zip", "Glim-macOS-x86_64.zip",
                     "Glim-Windows-x64.zip"],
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

    def test_workflows(self):
        dispatch = Path(".github/workflows/publish.yml").read_text()
        self.assertIn("queue: max", dispatch)
        self.assertIn("needs: check", dispatch)
        self.assertIn("environment: package-signing", dispatch)
        self.assertEqual(re.findall(r"secrets\.(\w+)", dispatch), ["PACKAGE_SIGNING_KEY"])
        workflow = Path(feeds.CONTRACT["workflow"]).read_text()
        self.assertIn("name: " + feeds.CONTRACT["artifact"], workflow)
        for manifest in pub.APPS.glob("*.toml"):
            path = Path("build/callers") / (manifest.stem + ".yml")
            if path.exists():
                caller = path.read_text()
                self.assertIn(github.slug(pub.HUB) + "/" + feeds.CONTRACT["workflow"] + "@main", caller)
                self.assertNotIn("gh release create", caller)

    def test_no_personal_names(self):
        account = "https://github.com/clover1417/sweethome".split("/")[3]
        nickname = account.rstrip("0123456789")
        allowed = re.compile(rf"https://(?:(?:github\.com|raw\.githubusercontent\.com)/{account}/"
                             rf"|{account}\.github\.io/)"
                             rf"|^(?:brew tap |gh workflow run \S+ -R ){account}/sweethome(?=\s|$)"
                             rf"|uses: {account}/sweethome/|github.repository_owner == '{account}'"
                             rf"|^Copyright \(c\) \d{{4}} {account}$", re.M)
        for path in Path(".").rglob("*"):
            top = path.parts[0]
            if top == "__pycache__" or path.suffix == ".asc" or top.startswith(".") and top not in {".github", ".gitignore"}:
                continue
            with self.subTest(path=path):
                self.assertNotIn(nickname, str(path).lower())
                if path.is_file() and not path.is_symlink():
                    content = path.read_text(errors="ignore")
                    self.assertNotIn(nickname, allowed.sub("", content).lower(), str(path))


def native_fixture(folder, name, version, deb_version, arches=("x86_64", "aarch64"), revision=1):
    program = name == "lunar-media"
    revision = 8 if program else revision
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
{"BuildArch: noarch" if arches == ("any",) else ""}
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
            if name in GLIM:
                location = root / "opt/glim"
                (location / "bin").mkdir(parents=True, exist_ok=True)
                machine = 62 if arch == "x86_64" else 183
                (location / "bin/glim").write_bytes(b"\x7fELF\x02\x01" + bytes(12) + machine.to_bytes(2, "little"))
                (location / "NOTICE.md").write_text("Fixture")
            deb = feeds.ARCHES[arch]
            run("rpmbuild", "-bb", "--nodeps", "--quiet", "--target", "noarch" if arch == "any" else arch, "--dbpath", work / "db",
                "--define", f"_topdir {work}", "--define", f"_tmppath {work}", spec)
            rpm, = (work / "RPMS").rglob("*.rpm")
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
            stem = name if name in GLIM else f"{name}_{deb_version}"
            run("dpkg-deb", "-Zxz", "--root-owner-group", "--build", root, folder / f"{stem}_{deb}.deb",
                stdout=subprocess.DEVNULL)
            if name in GLIM:
                with (folder / f"glim-linux-{arch}.tar.xz").open("wb") as stream:
                    run("ar", "p", folder / f"{stem}_{deb}.deb", "data.tar.xz", stdout=stream)


def fixture(folder, name, version, arches=("x86_64", "aarch64")):
    folder.mkdir()
    glim = name in GLIM
    app = "glim" if glim else "lunisolar" if name == "lunar-media" else name
    native_fixture(folder, name, version, version if glim else version + "-1", arches)
    if name == "mintop":
        return folder
    if glim:
        for arch, machine in [("arm64", 0xaa64), ("x64", 0x8664)]:
            with zipfile.ZipFile(folder / f"Glim-Windows-{arch}.zip", "w") as z:
                z.writestr("Glim/share/glim/NOTICE.md", "Fixture")
                for exe in ("glim", "glimw"):
                    z.writestr(f"Glim/bin/{exe}.exe", bytes(60) + (64).to_bytes(4, "little")
                               + b"PE\0\0" + machine.to_bytes(2, "little"))
            (folder / f"glim-{version}-windows-{arch}-setup.exe").write_bytes(b"MZ" + bytes(64))
        for arch, machine in [("arm64", 0x0100000C), ("x86_64", 0x01000007)]:
            with zipfile.ZipFile(folder / f"Glim-macOS-{arch}.zip", "w") as z:
                z.writestr("Glim.app/Contents/Resources/glim/NOTICE.md", "Fixture")
                z.writestr("Glim.app/Contents/Info.plist",
                           plistlib.dumps({"CFBundleShortVersionString": version}))
                z.writestr("Glim.app/Contents/MacOS/glim", b"\xcf\xfa\xed\xfe" + machine.to_bytes(4, "little"))
    if name == "lunar-media":
        spec = pub.manifest(app)
        for package in spec["packages"]:
            if package != name:
                native_fixture(folder, package, version, version + "-1",
                               ("any",) if package in spec["independent"] else spec["architectures"], 8)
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
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        keys = cls.root / "keys"
        keys.mkdir(mode=0o700)
        env = patch.dict(os.environ, GNUPGHOME=str(keys), TMPDIR=tmp.name, HOME=tmp.name)
        env.start()
        cls.addClassCleanup(env.stop)
        cls.addClassCleanup(run, "gpgconf", "--kill", "gpg-agent")
        for user in ("Owner", "Other"):
            run("gpg", "--batch", "--passphrase", "", "--quick-gen-key", user, "rsa2048", "sign", "0")
        key = output("gpg", "--with-colons", "--fingerprint", "Owner").split("fpr:")[1].split(":")[8]
        pin = patch.object(feeds, "KEY", key)
        pin.start()
        cls.addClassCleanup(pin.stop)
        run("gpg", "--batch", "--passphrase", "", "--quick-add-key", key, "rsa2048", "sign", "1d")
        cls.sub = output("gpg", "--with-colons", "--list-keys", key).split("fpr:")[-1].split(":")[8]
        secret = subprocess.check_output(["gpg", "--export-secret-subkeys", cls.sub + "!"])
        run("gpg", "--batch", "--passphrase", "", "--quick-add-key", key, "rsa2048", "sign", "2d")
        cls.second = output("gpg", "--with-colons", "--list-keys", key).split("fpr:")[-1].split(":")[8]
        cls.second_secret = subprocess.check_output(["gpg", "--export-secret-subkeys", cls.second + "!"])
        cls.public = subprocess.check_output(["gpg", "--export", key])
        run("gpg", "--batch", "--yes", "--delete-secret-keys", key)
        run("gpg", "--batch", "--import", input=secret)
        feeds.signing_key()
        apps = shutil.copytree(pub.APPS, cls.root / "apps")
        (apps / "other.toml").write_text(
            'name = "Other"\nlicense = "MIT"\narchitectures = ["x86_64","aarch64"]\n'
            'packages = ["other"]\nsource = "https://github.com/example/other"')
        (apps / "blank.toml").write_text('license = ""')
        config = patch.object(pub, "APPS", apps)
        config.start()
        cls.addClassCleanup(config.stop)
        cls.old = fixture(cls.root / "old", "glim-dict", "1.2.3")
        cls.new = fixture(cls.root / "new", "glim-dict", "1.2.4")
        cls.other = fixture(cls.root / "other", "other", "1.0.0")

    def setUp(self):
        self.store = self.root / self._testMethodName

    def release(self, name):
        app, version = {"old": ("glim", "1.2.3"), "new": ("glim", "1.2.4"), "other": ("other", "1.0.0")}[name]
        return pub.publish(self.store, app, version, getattr(self, name))

    def combined(self):
        current = self.store / "current"
        state = pub.restore(current)
        self.assertEqual(set(state["apps"]), {"glim", "other"})
        index = (current / "assets/Packages").read_text()
        for name in ("glim-dict", "other"):
            self.assertEqual(index.count(f"Package: {name}\n"), 2)
        self.assertTrue((current / "feeds/bucket/glim-dict.json").exists())
        self.assertTrue((current / "feeds/Casks/glim-dict.rb").exists())

    @unittest.skipUnless(os.geteuid() == 0, "pacman needs a disposable root namespace")
    def test_pacman_upgrade(self):
        first = self.release("old")
        work = self.store / ".machine"
        work.mkdir()
        for path in ("db/local", "db/sync", "root", "cache"):
            (work / path).mkdir(parents=True)
        base = pub.HUB + "/releases/latest/download"
        files = self.store / "current" / "assets"
        trust = work / "keys"
        trust.mkdir(mode=0o700)
        key.gpg(trust, "--import", data=self.public)
        key.gpg(trust, "--import-ownertrust", data=f"{feeds.KEY}:6:\n".encode())
        client = work / "pacman.conf"
        client.write_text(f"""[options]
Architecture = x86_64
RootDir = {work}/root
DBPath = {work}/db
CacheDir = {work}/cache
LogFile = {work}/log
GPGDir = {trust}
XferCommand = /bin/bash {work}/fetch %u %o

[sweethome-x86_64]
SigLevel = Required
Server = {base}
""")
        (work / "fetch").write_text(f"""set -eu
[[ $1 == {base}/* ]]
cp "{files}/$(basename "$1")" "$2"
""")
        cmd = ["pacman", "--config", client, "--noconfirm"]
        installed = work / "root/usr/share/glim-dict/version"
        run(*cmd, "-Syu", "glim-dict")
        self.assertEqual(installed.read_text(), "1.2.3")
        with key.isolated() as ci, patch.dict(os.environ, GNUPGHOME=str(ci)):
            key.gpg(ci, "--import", data=self.public)
            key.gpg(ci, "--import", data=self.second_secret)
            self.assertEqual(feeds.signing_key(), self.second)
            self.release("new")
        run(*cmd, "-Syu")
        self.assertEqual(installed.read_text(), "1.2.4")
        run(*cmd, "-R", "glim-dict")
        self.assertFalse(installed.exists())
        pub.read_release(first / "assets")

    def test_live_upgrades(self):
        self.release("old")
        parent = self.release("other")
        state = pub.restore(self.release("new"))
        self.assertNotIn("repository", state["history"][0])
        for arch in ("x86_64", "aarch64"):
            for kind in ("deb", "rpm", "pacman"):
                with self.subTest(arch=arch, kind=kind):
                    rows = {name: rest for name, *rest in live.plan(state, kind, arch)}
                    current, previous, url, filename, digest = rows["glim-dict"]
                    suffix = "" if kind == "deb" else "-1"
                    self.assertEqual((current, previous), ("1.2.4" + suffix, "1.2.3" + suffix))
                    self.assertEqual(url, pub.HUB + "/releases/download/other-v1.0.0")
                    self.assertEqual(digest, sha(parent / "assets/SHA256SUMS"))
                    self.assertTrue((parent / "assets" / filename).is_file())
                    self.assertEqual(rows["other"], ["1.0.0-1", "-", "-", "-", "-"])

    def test_live_debian(self):
        spec = pub.manifest("resa")
        spec.pop("skip_bookworm", None)  # Already published without this field.
        spec["packages"].append("resa-extra")
        state = {"apps": {"resa": {"version": "0.1.0", "spec": spec}}, "history": []}
        for arch in ("x86_64", "aarch64"):
            bookworm = live.plan(state, "deb", arch, "debian:bookworm")
            trixie = live.plan(state, "deb", arch, "debian:trixie")
            self.assertEqual([row[0] for row in bookworm], ["resa", "resa-extra"])
            self.assertEqual([row[0] for row in trixie], ["resa", "resa-desktop", "resa-extra"])

    def test_skip_bookworm(self):
        spec = pub.manifest("resa")
        for invalid in ("resa-desktop", ["mintop"]):
            with patch.object(tomllib, "loads", return_value=spec | {"skip_bookworm": invalid}):
                with self.assertRaisesRegex(ValueError, "skip_bookworm"):
                    pub.manifest("resa")

    def test_rename(self):
        spec = pub.APPS / "glim.toml"
        text = spec.read_text()
        self.addCleanup(spec.write_text, text)
        spec.write_text(re.sub("(?m)^packages.*\nreplaces.*$", 'packages = ["glim-dictionary"]', text))
        before = fixture(self.root / "before", "glim-dictionary", "1.2.2")
        pub.publish(self.store, "glim", "1.2.2", before)
        spec.write_text(re.sub("(?m)^replaces.*\n", "", text))
        with self.assertRaisesRegex(ValueError, "Cannot drop"):
            self.release("old")
        spec.write_text(text)
        self.release("other")
        self.release("old")
        self.combined()
        current = self.store / "current"
        self.assertNotIn("glim-dictionary", (current / "assets/Packages").read_text())
        self.assertFalse([p for p in current.rglob("glim-dictionary*")])
        rows = {name: rest for name, *rest in live.plan(pub.restore(current), "rpm", "x86_64")}
        self.assertEqual(rows["glim-dict"], ["1.2.3-1", "-", rows["glim-dict"][2], "-", rows["glim-dict"][4]])

    def test_parallel(self):
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(self.release, ["old", "other"]))
        self.combined()

    def test_sequential(self):
        first = self.release("old")
        second = self.release("other")
        last = self.release("new")
        self.combined()
        pub.restore(first)
        self.assertEqual(len(list((last / "assets").glob("*.rpm"))), 4)
        for path in (second / "assets").glob("other*"):
            self.assertEqual(sha(path), sha(last / "assets" / path.name))
        with self.assertRaises(ValueError):
            self.release("old")

    def test_subkey_signatures(self):
        snapshot = self.release("old")
        self.assertEqual(list(pub.restore(snapshot)["apps"]), ["glim"])
        assets = snapshot / "assets"
        self.assertIn("Origin: Sweethome\nLabel: Sweethome\n", (assets / "Release").read_text())
        public = self.root / "public.gpg"
        run("gpg", "--output", public, "--export", feeds.KEY)
        for path in [assets / "Release.gpg", assets / "InRelease", *assets.glob("*.sig"),
                     snapshot / "feeds/rpm/repodata/repomd.xml.asc"]:
            args = [] if path.name == "InRelease" else [path.with_suffix("")]
            status = subprocess.check_output(["gpgv", "--keyring", public, "--status-fd=1", path, *args],
                                             text=True, stderr=subprocess.PIPE)
            self.assertIn("VALIDSIG " + self.sub, status)
        for rpm in assets.glob("*.rpm"):
            signature = output("rpm", "--dbpath", self.root / "verify", "-qp", "--qf", "%{RSAHEADER:pgpsig}", rpm)
            self.assertIn(self.sub[-16:].lower(), signature.lower())
        self.assertFalse(any(p.name.endswith((".zip", ".tar.xz", ".exe", ".cdx.json"))
                             for p in assets.iterdir() if p.name != "feeds.zip"))
        base = pub.manifest("glim")["source"] + "/releases/download/v"
        for path in ("bucket/glim-dict.json", "Casks/glim-dict.rb"):
            self.assertIn(base, (snapshot / "feeds" / path).read_text())

    def collect(self, folder, app, version, *, annotated=False, ref=None, commit=None, repo=None,
                signer=None, tamper=False, run_changes=None, **changes):
        upstream = pub.manifest(app)["source"]
        tag = "v" + version
        bundle = app + ".sigstore.json"
        names = [p.name for p in folder.iterdir() if p.name != "SHA256SUMS.sig"]
        info = dict(tag_name=tag, draft=False, prerelease=False, published_at="today",
                    assets=[{"name": n} for n in names + [bundle]])
        target = {"type": "commit", "sha": "a" * 40}
        attempt = "actions/runs/42/attempts/1"
        info_run = dict(conclusion="success", event="push", path=".github/workflows/release.yml",
                        head_repository={"full_name": github.slug(upstream)}, head_branch=tag, head_sha=target["sha"])
        responses = {attempt: info_run | (run_changes or {}), "releases/tags/" + tag: info | changes,
                     "git/ref/tags/" + tag: {"object": {"type": "tag", "sha": "b" * 40} if annotated else target},
                     "git/tags/" + "b" * 40: {"object": target}}
        source = Path(tempfile.mkdtemp(dir=self.root))

        def download(*args):
            self.assertEqual(args, ("gh", "release", "download", tag, "-R", github.slug(upstream), "-D", source))
            for n in names:
                shutil.copyfile(folder / n, source / n)
            (source / bundle).touch()

        def verify(*args):
            self.assertEqual(args[:6], ("gh", "attestation", "verify", source / "SHA256SUMS", "--bundle", source / bundle))
            claims = {"--repo": repo or github.slug(upstream), "--source-ref": ref or "refs/tags/" + tag,
                      "--source-digest": commit or target["sha"],
                      "--signer-workflow": signer or github.slug(pub.HUB) + "/.github/workflows/draft.yml@refs/heads/main"}
            self.assertIn("--deny-self-hosted-runners", args)
            if any(args[args.index(flag) + 1] != value for flag, value in claims.items()):
                raise ValueError("Provenance mismatch")
            rows = [dict(name=n, digest={"sha256": sha(folder / n)}) for n in names]
            if tamper:
                rows.pop()
            details = {"builder": {"id": pub.HUB + "/.github/workflows/draft.yml@refs/heads/main"},
                       "metadata": {"invocationId": upstream + "/" + attempt}}
            statement = {"subject": rows, "predicate": {"runDetails": details}}
            return json.dumps([{"verificationResult": {"statement": statement}}])

        def api(requested, path):
            self.assertEqual(requested, upstream)
            return responses[path]

        with patch.multiple(github, api=api, run=download, output=verify):
            return source, github.collect(source, app, version)

    def test_provenance(self):
        for change in (dict(ref="refs/heads/main"), dict(ref="refs/tags/v1.2.3"), dict(tamper=True),
                       dict(repo="fork/glim"), dict(signer="fork/repo/.github/workflows/draft.yml"),
                       dict(commit="b" * 40), dict(draft=True), dict(prerelease=True), dict(published_at=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.collect(self.new, "glim", "1.2.4", **change)
        for change in (dict(conclusion="failure"), dict(event="pull_request"), dict(head_branch="main"),
                       dict(path=".github/workflows/test.yml"), dict(head_sha="b" * 40)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.collect(self.new, "glim", "1.2.4", run_changes=change)
        source, provenance = self.collect(self.new, "glim", "1.2.4", annotated=True)
        self.assertEqual(provenance["commit"], "a" * 40)
        self.assertEqual(pub.checked(source, signed=False), pub.checked(self.new))
        pub.preflight(source, pub.manifest("glim"), "1.2.4", source.parent)

    def test_review(self):
        source, provenance = self.collect(self.old, "glim", "1.2.3")
        def api(repo, path):
            if path == "git/trees/main":
                return {"tree": []}
            self.assertEqual(path, "contents/sweethome.asc?ref=main")
            return {"content": base64.b64encode(certificate.encode())}

        with patch.multiple(github, collect=lambda *args: provenance, latest=lambda: None, api=api), \
                patch.object(github, "deploy") as deploy:
            work = self.store
            work.mkdir()
            source.rename(work / "source")
            identity = github.publish(work, "glim", "1.2.3", self.store)
            deploy.assert_not_called()
            certificate = output("gpg", "--armor", "--export", "Other")
            with self.assertRaisesRegex(ValueError, "missing from main"):
                github.publish(work, "glim", "1.2.3", self.store, identity)
            deploy.assert_not_called()
            certificate = output("gpg", "--armor", "--export", feeds.KEY)
            with self.assertRaisesRegex(ValueError, "changed after review"):
                github.publish(work, "glim", "1.2.3", self.store, "different")
            deploy.assert_not_called()
            github.publish(work, "glim", "1.2.3", self.store, identity)
            deploy.assert_called_once()
            self.assertEqual(list(pub.restore(work / "next")["apps"]), ["glim"])

    def test_metadata_commit(self):
        self.store.mkdir()
        with patch.object(github, "api", side_effect=[{"object": {"sha": "head"}}, {"tree": {"sha": "base"}},
                                                      {"sha": "new"}, {"sha": "commit"}]) as api:
            github.metadata_commit(self.store, "glim-v0.4.0")
            self.assertEqual(api.call_args.args[2]["message"], "glim 0.4.0")

    def test_rotation(self):
        source, proof = self.collect(self.old, "glim", "1.2.3")
        other, second = self.collect(self.other, "other", "1.0.0")
        with key.isolated() as home:
            key.gpg(home, "--quick-gen-key", "Rotation", "rsa2048", "sign", "0", password=b"")
            fingerprint = next(iter(key.keys(home, "--list-keys")))
            with patch.object(feeds, "KEY", fingerprint):
                self.assertEqual(key.key_password(home), b"")
                for expiry in ("1d", "1y"):
                    key.gpg(home, "--quick-add-key", fingerprint, "rsa2048", "sign", expiry, password=b"")
                old, new = key.primary(home)
                with key.isolated() as ci, patch.dict(os.environ, GNUPGHOME=str(ci)):
                    key.gpg(ci, "--import", data=key.ci_secret(home, old, b""))
                    first = pub.publish(self.store / "hub", "glim", "1.2.3", source, provenance=proof)
                    pin = sha(first / "assets/SHA256SUMS")

                def verify_later(*args):
                    if args[0] == "gpg" and "--verify" in args:
                        return output("gpg", "--faked-system-time", str(int(time.time()) + 172800), *args[1:])
                    return output(*args)

                for mode in ("next", "expired", "leaked"):
                    if mode == "leaked":
                        key.revoke(home, b"", old, key.primary(home))
                    with (self.subTest(mode=mode), key.isolated() as ci, patch.dict(os.environ, GNUPGHOME=str(ci)),
                          patch.object(feeds, "output", verify_later if mode == "expired" else output)):
                        key.gpg(ci, "--import", data=key.ci_secret(home, new, b""))
                        if mode != "next":
                            with self.assertRaises(feeds.RetiredSigner):
                                pub.restore(first)
                            with self.assertRaisesRegex(ValueError, "protected main"):
                                pub.restore(first, "0" * 64)
                        final = self.store / mode
                        final.mkdir()
                        pub.build(final, "other", "1.0.0", other, first, second, None if mode == "next" else pin)
                        self.assertEqual(set(pub.restore(final)["apps"]), {"glim", "other"})
                        for pkg in (final / "assets").glob("*.pkg.tar.zst"):
                            status = output("gpg", "--status-fd=1", "--verify", str(pkg) + ".sig", pkg)
                            self.assertIn("VALIDSIG " + new, status)
                        for rpm in (final / "assets").glob("*.rpm"):
                            signature = output("rpm", "--dbpath", ci / "db", "-qp", "--qf", "%{RSAHEADER:pgpsig}", rpm)
                            self.assertIn(new[-16:].lower(), signature.lower())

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
        snapshot = pub.publish(self.store, "mintop", version, source, provenance=provenance)
        state = pub.restore(snapshot)
        self.assertEqual(list(state["apps"]), ["mintop"])
        record = state["apps"]["mintop"]
        assets = snapshot / "assets"
        self.assertEqual(record["provenance"], provenance)
        self.assertIn(f"Version: {version}-1\n", (assets / "Packages").read_text())
        # Stage Pages and the tap from the signed bundle, without any GitHub writes.
        pages = snapshot / "site"
        with patch.multiple(github, latest=lambda: state["tag"], upload=lambda *args: False,
                            metadata_commit=lambda *args: "head", api=lambda *args: {"object": {"sha": "head"}}):
            github.deploy(snapshot, pages)
        rpm = f"{stem}-1.x86_64.rpm"
        self.assertEqual(sha(assets / rpm), sha(pages / "rpm" / rpm))
        feeds.verify(pages / "rpm/repodata/repomd.xml", ".asc")
        base = f"{pub.manifest('mintop')['source']}/releases/download/v{version}/"
        bucket = json.loads((snapshot / "public/bucket/mintop.json").read_text())
        self.assertEqual(bucket["architecture"]["64bit"]["url"], base + stem + "-windows-x64.zip")
        formula = (snapshot / "public/Formula/mintop.rb").read_text().replace("#{version}", version)
        for arch in ("x86_64", "aarch64"):
            self.assertIn(base + stem + f"-macos-{arch}.tar.gz", formula)
        for name in pub.checked(folder, signed=False):
            if name.endswith((".deb", ".pkg.tar.zst")):
                self.assertEqual(sha(folder / name), sha(assets / name))
            elif not name.endswith(".rpm"):
                self.assertFalse((assets / name).exists())
        binaries = []
        for name in sorted(files):
            path = (folder if name.endswith(".gz") else assets) / name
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
        self.assertIn("depends_on :macos\n  preserve_rpath\n", formula)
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
        base = f"{pub.manifest('resa')['source']}/releases/download/v{version}/"
        for arch, cpu, key in (("x86_64", "x64", "64bit"), ("aarch64", "arm64", "arm64")):
            mac = f"resa-{version}-macos-{arch}.tar.gz"
            self.assertIn(base + mac, formula.replace("#{version}", version))
            self.assertIn(sha(folder / mac), formula)
            win = f"resa-{version}-windows-{cpu}.zip"
            self.assertEqual(bucket["architecture"][key], {"url": base + win, "hash": sha(folder / win)})

        self.assertEqual(list(pub.restore(snapshot)["apps"]), ["resa"])
        self.release("old")
        updated = self.release("new")
        self.assertEqual(pub.restore(updated)["apps"]["resa"], pub.restore(snapshot)["apps"]["resa"])
        for path in ("bucket/resa.json", "Formula/resa.rb"):
            self.assertEqual(sha(updated / "feeds" / path), sha(snapshot / "feeds" / path))
        for name in pub.payload(pub.restore(snapshot)["apps"]["resa"]):
            self.assertEqual(sha(updated / "assets" / name), sha(snapshot / "assets" / name))

    def test_live_brew(self):
        apps = {app: {"spec": pub.manifest(app)} for app in ("glim", "mintop", "resa", "lunisolar")}
        state = {"apps": apps, "history": []}
        for arch in ("arm64", "x86_64"):
            self.assertEqual(list(live.plan(state, "brew", arch)),
                             [("glim-dict", "--cask", "Glim.app"), ("mintop", "--formula", "-"),
                              ("resa", "--formula", "Resa.app")])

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
        (source / "lunisolar-v1.0.0-source.tar.gz").write_bytes(b"extra source")
        source, provenance = self.collect(source, "lunisolar", "1.0.0")
        snapshot = pub.publish(self.store, "lunisolar", "1.0.0", source, provenance=provenance)
        self.assertEqual(list(pub.restore(snapshot)["apps"]), ["lunisolar"])
        index = (snapshot / "assets/Packages").read_text()
        self.assertEqual(index.count("Conflicts: lunar\n"), 2)
        deb = next(source.glob("lunar-media*amd64.deb"))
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
        head = "glim-v1.2.3"
        branch = "old"
        fail = True

        def upload(tag, assets, commit):
            pub.read_release(assets)
            if fail:
                raise InterruptedError
            return head != tag

        def api(repo, path, body=None, method=None):
            nonlocal branch
            self.assertEqual(repo, pub.HUB)
            if body:
                self.assertFalse(body["force"])
                branch = body["sha"]
            return {"object": {"sha": branch}}

        def attempt(n):
            restored = self.root / f"attempt{n}"
            shutil.copytree(snapshot / "assets", restored / "assets")
            github.deploy(restored, restored / "site")
            self.assertEqual(len(list((restored / "site/rpm").glob("*.rpm"))), 2)

        with patch.multiple(github, latest=lambda: head, upload=upload, api=api,
                            metadata_commit=lambda folder, tag: tag), patch.object(github, "run") as promote:
            with self.assertRaises(InterruptedError):
                attempt(1)
            self.assertEqual(branch, "old")
            fail = False
            head = "glim-v1.2.4"
            attempt(2)
            promote.assert_not_called()
            self.assertEqual(head, branch)

    def test_setup(self):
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
                public = Path("sweethome.asc")
                owner = output("gpg", "--armor", "--export", "Owner") + "\n"
                key.write_text(owner)
                setup = Path("setup.sh").read_text()
                script.write_text(setup.replace("7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C", feeds.KEY)
                                  .replace(sha(public), sha(key)))
                cmd = ["bash", script, "--root", root]
                (tools / "curl").write_text('#!/bin/bash\ncp "$FIXTURE" "${!#}"\n')
                (tools / "curl").chmod(0o755)
                (tools / "pacman-key").write_text('#!/bin/bash\n[[ $1 == --gpgdir && $2 == "$TREE"/* ]]\n')
                (tools / "pacman-key").chmod(0o755)
                env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", TREE=str(root), FIXTURE=str(key))
                if manager == "apt-get":
                    for binary in ("realpath", "uname", "mktemp", "rm", "cp", "sha256sum", "sed", "cat",
                                   "install", "mkdir", "grep", "cut", "rmdir", "bash"):
                        (tools / binary).symlink_to(shutil.which(binary))
                    env["PATH"] = str(tools)
                key.write_text(output("gpg", "--armor", "--export", "Other") + "\n")
                denied = subprocess.run(cmd, env=env, capture_output=True, text=True)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("Check the published fingerprint", denied.stderr)
                self.assertFalse(config.exists())
                key.write_text(owner)
                command = {"apt-get": "apt install", "dnf": "dnf install", "zypper": "zypper install",
                           "pacman": "pacman -Syu"}[manager]
                added = run(*cmd, env=env, text=True, capture_output=True).stdout
                self.assertIn("Added the sweethome repository", added)
                self.assertIn(f"sudo {command} PACKAGE", added)
                self.assertIn("--remove", added)
                initial = config.read_bytes()
                self.assertIn("already set up", run(*cmd, env=env, text=True, capture_output=True).stdout)
                for wrong in (["--other"], ["--remove", "mintop"], ["mintop;id"], ["mintop"]):
                    self.assertNotEqual(subprocess.run([*cmd, *wrong], env=env, capture_output=True).returncode, 0)
                self.assertEqual(config.read_bytes(), initial)
                if manager in ("dnf", "zypper"):
                    self.assertEqual(config.read_text().splitlines()[0], "[sweethome]")
                self.assertIn("sweethome", config.read_text())
                trusted = etc / "sweethome/key.asc"
                self.assertEqual(sha(trusted), sha(key))
                config.write_bytes(initial + b"# edit\n")
                self.assertNotEqual(subprocess.run(cmd, env=env, capture_output=True).returncode, 0)
                refused = subprocess.run([*cmd, "--remove"], env=env, capture_output=True, text=True)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("Back up your edits", refused.stderr)
                self.assertEqual(config.read_bytes(), initial + b"# edit\n")
                config.write_bytes(initial)
                before = sha(key)
                key.write_text(owner + "\n")
                script.write_text(script.read_text().replace(before, sha(key)))
                run(*cmd, env=env)
                self.assertEqual(config.read_bytes(), initial)
                self.assertEqual(sha(trusted), sha(key))
                if manager == "pacman":
                    self.assertEqual(main.read_text(), "[options]\nInclude = /etc/pacman.d/sweethome.conf\n")
                trusted.write_text("edited")
                self.assertNotEqual(subprocess.run(cmd, env=env, capture_output=True).returncode, 0)
                self.assertNotEqual(subprocess.run([*cmd, "--remove"], env=env, capture_output=True).returncode, 0)
                self.assertEqual(trusted.read_text(), "edited")
                shutil.copyfile(key, trusted)
                removed = run(*cmd, "--remove", env=env, capture_output=True, text=True).stdout
                self.assertIn("Removed the sweethome repository", removed)
                self.assertFalse((etc / "sweethome").exists())
                run(*cmd, "--remove", env=env)
                self.assertFalse(config.exists())
                self.assertEqual(main.read_text(), "[options]\n")
                duplicate = config.with_stem("another")
                duplicate.write_bytes(initial)
                denied = subprocess.run(cmd, env=env, capture_output=True, text=True)
                self.assertNotEqual(denied.returncode, 0)
                self.assertIn("already listed", denied.stderr)
                self.assertFalse(config.exists())
                self.assertEqual(duplicate.read_bytes(), initial)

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
