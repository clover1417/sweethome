"""Exercise key rotation with a fake GitHub CLI."""
import io
import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import time
import unittest
from unittest.mock import patch

import feeds
import key


class Signing(unittest.TestCase):
    def test_public_pin(self):
        with key.isolated() as home:
            public = Path("sweethome.asc")
            listing = key.keys(home, "--show-keys", public)
            self.assertEqual([f for f, row in listing.items() if row[0] == "pub"], [feeds.KEY])
            self.assertIn("digest=" + feeds.sha(public), Path("setup.sh").read_text())
            with self.assertRaises(ValueError):
                key.outside(public)

    def test_cycle(self):
        password, backup = b"private", b"new backup phrase"
        with key.isolated() as home, tempfile.TemporaryDirectory() as tmp:
            key.gpg(home, "--quick-gen-key", "Offline", "rsa2048", "sign", "0", password=password)
            fingerprint = next(iter(key.keys(home, "--list-keys")))
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            script = repo / "setup.sh"
            script.write_text(Path("setup.sh").read_text().replace(feeds.KEY, fingerprint))
            fake = root / "gh"
            fake.write_text('''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
repo = os.environ["REPO"]
endpoint = "repos/" + repo
if args == ["api", endpoint]:
    print(json.dumps(dict(owner=dict(login=repo.split("/")[0], type="User", id=42))))
elif args == ["api", endpoint + "/branches/main"]:
    print(json.dumps(dict(protected=not os.getenv("OPEN"))))
elif args[0] == "api":
    route = endpoint + "/environments/package-signing"
    if "-X" in args:
        assert args == ["api", "-X", "PUT", route, "--input", "-"]
        assert not os.getenv("NO_PUT")
        policy = json.load(sys.stdin)
        assert policy["reviewers"] == [{"type": "User", "id": 42}]
        assert policy["deployment_branch_policy"]["protected_branches"]
        Path(os.environ["POLICY"]).write_text(json.dumps(policy))
    else:
        assert args == ["api", route]
        policy = json.loads(Path(os.environ["POLICY"]).read_text())
        reviewer = {"type": "User", "reviewer": {"id": 42}}
        policy["protection_rules"] = [] if os.getenv("FAIL") else [
            dict(type="required_reviewers", prevent_self_review=False, reviewers=[reviewer])]
        print(json.dumps(policy))
else:
    assert args == ["secret", "set", "PACKAGE_SIGNING_KEY", "--env", "package-signing", "--repo", repo]
    Path(os.environ["SECRET"]).write_bytes(sys.stdin.buffer.read())
    if os.getenv("INTERRUPT"):
        sys.exit(1)
''')
            fake.chmod(0o700)
            secret = root / "received"
            folder = root / "backup"
            public = repo / "sweethome.asc"

            def prompt(message):
                return (password if message.startswith("Key") else backup).decode()

            def uploaded(expected, stale):
                with key.isolated() as ci:
                    key.gpg(ci, "--import", data=secret.read_bytes())
                    self.assertEqual(feeds.signing_key(ci, public.read_bytes()), expected)
                    with self.assertRaisesRegex(ValueError, "missing from main"):
                        feeds.signing_key(ci, stale)
                    self.assertEqual([f for f, k in key.keys(ci, "--list-secret-keys").items() if k[14] == "+"],
                                     [expected])

            env = dict(PATH=tmp + ":" + os.environ["PATH"], REPO=key.REPO,
                       SECRET=str(secret), POLICY=str(root / "policy"))
            with (patch.object(feeds, "KEY", fingerprint), patch.object(key, "ROOT", repo), patch.dict(os.environ, env),
                  patch("builtins.input", return_value="yes"), patch.object(key.getpass, "getpass", prompt)):
                before = key.gpg(home, "--armor", "--export", fingerprint)
                with patch.dict(os.environ, OPEN="1"), self.assertRaises(ValueError) as error:
                    key.manage("setup", home, folder)
                self.assertIn(key.PROTECT, str(error.exception))
                self.assertFalse(secret.exists())
                self.assertFalse(key.primary(home))
                original = key.gpg

                def interrupt(*args, **kwargs):
                    result = original(*args, **kwargs)
                    if "--quick-add-key" in args:
                        raise KeyboardInterrupt
                    return result

                with patch.object(key, "gpg", interrupt), self.assertRaises(KeyboardInterrupt):
                    key.manage("setup", home, folder)
                first, = key.primary(home)
                self.assertFalse((root / "policy").exists())
                with patch.dict(os.environ, FAIL="1"), self.assertRaisesRegex(ValueError, "reviewer"):
                    key.manage("setup", home, folder)
                self.assertFalse(secret.exists())
                self.assertEqual(len(key.primary(home)), 10)
                key.manage("setup", home, folder)
                listing = key.primary(home)
                self.assertEqual(len(listing), 10)
                self.assertEqual(list(listing)[0], first)
                for i, row in enumerate(listing.values()):
                    self.assertEqual(row[11], "s")
                    self.assertAlmostEqual(int(row[6]) - time.time(), (455 + 365 * i) * 86400, delta=600)
                self.assertEqual(set(key.keys(home, "--show-keys", public)), {fingerprint, *listing})
                uploaded(first, before)
                self.assertEqual(set(repo.iterdir()), {public, repo / "setup.sh"})
                self.assertIn("digest=" + feeds.sha(public), (repo / "setup.sh").read_text())
                saved, = folder.iterdir()
                self.assertEqual(saved.stat().st_mode & 0o777, 0o600)
                with key.isolated() as restored:
                    data = key.gpg(restored, "--decrypt", data=saved.read_bytes(), password=backup)
                    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
                        key.gpg(restored, "--import", data=archive.extractfile("private.asc").read(), password=password)
                        self.assertEqual(list(key.primary(restored)), list(listing))
                        key.gpg(restored, "--import", data=archive.extractfile("revoke.asc").read())
                        self.assertEqual(key.keys(restored, "--list-keys")[fingerprint][1], "r")

                os.environ["NO_PUT"] = "1"
                files = {p: feeds.sha(p) for p in [*repo.iterdir(), saved]}
                with patch.dict(os.environ, INTERRUPT="1"), self.assertRaises(subprocess.CalledProcessError):
                    key.manage("next", home, None)
                with self.assertRaisesRegex(ValueError, "interrupted next"):
                    key.manage("leaked", home, folder)
                second, third = list(listing)[1:3]
                uploaded(second, before)
                key.manage("next", home, None)
                uploaded(second, before)
                self.assertEqual(files, {p: feeds.sha(p) for p in [*repo.iterdir(), *folder.iterdir()]})
                # Fedora stores its own copy for index signatures.
                machine = root / "fedora"
                tools = machine / "usr/bin"
                (machine / "etc/yum.repos.d").mkdir(parents=True)
                tools.mkdir(parents=True)
                (tools / "dnf").touch(mode=0o755)
                (tools / "curl").write_text('#!/bin/bash\ncp "$FIXTURE" "${!#}"\n')
                (tools / "curl").chmod(0o755)
                env = dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", FIXTURE=str(public))
                setup = ["bash", script, "--root", machine]
                subprocess.run(setup, env=env, check=True, stdout=subprocess.DEVNULL)
                cached = machine / "var/cache/libdnf5/sweethome-0123456789abcdef/pubring" / (fingerprint[-16:] + ".pub")
                cached.parent.mkdir(parents=True)
                cached.write_bytes(key.gpg(home, "--export", fingerprint))
                stale = public.read_bytes()
                with patch.dict(os.environ, INTERRUPT="1"), self.assertRaises(subprocess.CalledProcessError):
                    key.manage("leaked", home, folder)
                key.manage("leaked", home, folder)
                uploaded(third, stale)
                subprocess.run(setup, env=env, check=True, stdout=subprocess.DEVNULL)
                for cert in (cached, machine / "etc/sweethome/key.asc"):
                    installed = key.keys(home, "--show-keys", cert)
                    self.assertNotIn(second, installed)
                    self.assertIn(third, installed)
                self.assertEqual([f for f, row in key.primary(home).items() if row[1] == "r"], [second])
                self.assertEqual(len(list(folder.iterdir())), 2)
                self.assertIn("digest=" + feeds.sha(public), (repo / "setup.sh").read_text())
                self.assertEqual(json.loads((home / "sweethome.json").read_text()), {"keys": list(listing)[2:]})
