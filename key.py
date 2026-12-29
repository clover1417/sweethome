#!/usr/bin/env python3
"""Manage the package signing subkeys."""
import argparse
import fcntl
from contextlib import contextmanager
import getpass
import io
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tarfile
import tempfile
import time

import feeds
from feeds import require
from github import HUB, slug

ROOT = Path(__file__).resolve().parent
ENVIRONMENT = "package-signing"
REPO = slug(HUB)
PROTECT = (f"gh api -X PUT repos/{REPO}/branches/main/protection -F required_status_checks=null "
           "-F enforce_admins=true -F required_pull_request_reviews=null -F restrictions=null")


def gpg(home, *args, data=b"", password=None, batch=True):
    cmd = ["gpg", "--homedir", home, "--no-options", "--no-tty", "--pinentry-mode", "loopback"]
    if batch:
        cmd.append("--batch")
    if password is None:
        return subprocess.check_output([*cmd, *args], input=data, stderr=subprocess.PIPE)
    require(len(password) < 1024 and b"\n" not in password, "Invalid passphrase length or newline")
    read, write = os.pipe()
    with os.fdopen(read, "rb"):
        with os.fdopen(write, "wb") as pipe:
            pipe.write(password + b"\n")
        return subprocess.check_output([*cmd, "--passphrase-fd", str(read), *args], input=data,
                                       pass_fds=(read,), stderr=subprocess.PIPE)


@contextmanager
def isolated():
    with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
        try:
            yield Path(tmp)
        finally:
            subprocess.run(["gpgconf", "--homedir", tmp, "--kill", "gpg-agent"], stderr=subprocess.DEVNULL)


def keys(home, *args):
    return feeds.key_records(gpg(home, "--with-colons", *args).decode())


def primary(home):
    listing = keys(home, "--list-secret-keys", feeds.KEY)
    main = listing.pop(feeds.KEY, None)
    require(main and main[14] == "+" and "c" in main[11] and main[1] not in ("e", "r", "d", "i"),
            "Expected the offline certification key")
    return listing


def key_password(home):
    rows = gpg(home, "--with-colons", "--list-secret-keys", feeds.KEY)
    grip = next(line.split(b":")[9].decode() for line in rows.splitlines() if line.startswith(b"grp:"))
    info = subprocess.check_output(["gpg-connect-agent", "--homedir", home, "KEYINFO " + grip, "/bye"])
    protection = info.split()[7]
    require(protection in (b"P", b"C"), "Cannot read key protection.")
    return getpass.getpass("Key passphrase: ").encode() if protection == b"P" else b""


def backup(home, password, phrase):
    secret = gpg(home, "--armor", "--export-secret-keys", feeds.KEY, password=password)
    revoke = gpg(home, "--command-fd", "0", "--gen-revoke", feeds.KEY,
                 batch=False, data=b"y\n0\n\ny\n", password=password)
    require(secret and revoke, "Incomplete backup")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tar:
        for name, data in (("private.asc", secret), ("revoke.asc", revoke)):
            entry = tarfile.TarInfo(name)
            entry.size, entry.mode = len(data), 0o600
            tar.addfile(entry, io.BytesIO(data))
    return gpg(home, "--no-symkey-cache", "--cipher-algo", "AES256", "--symmetric",
               data=buf.getvalue(), password=phrase)


def atomic(path, data, mode):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
            tmp.chmod(mode)
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def ci_secret(home, sub, password):
    secret = gpg(home, "--export-secret-subkeys", sub + "!", password=password)
    with isolated() as ci:
        gpg(ci, "--import", data=gpg(home, "--export", feeds.KEY))
        gpg(ci, "--import", data=secret, password=password)
        if password:
            # The absent primary returns an error even when the subkey was unlocked.
            subprocess.run(["gpg", "--homedir", ci, "--no-options", "--no-tty", "--pinentry-mode", "loopback",
                            "--command-fd", "0", "--passwd", sub + "!"], input=password + b"\n\n\n",
                           capture_output=True)
            subprocess.run(["gpgconf", "--homedir", ci, "--kill", "gpg-agent"], check=True)
        require(feeds.signing_key(ci) == sub, "Wrong signing subkey.")
        gpg(ci, "--pinentry-mode", "error", "-u", sub + "!", "--detach-sign", data=b"check")
        return gpg(ci, "--armor", "--export-secret-subkeys", feeds.KEY)


def gh(*args, data=b""):
    env = dict(os.environ, GH_HOST="github.com", GH_DEBUG="", GH_PROMPT_DISABLED="1")
    return subprocess.check_output(["gh", *args], input=data, env=env, stderr=subprocess.PIPE)


def upload(secret, create):
    owner = json.loads(gh("api", "repos/" + REPO))["owner"]
    require(owner["type"] == "User" and owner["login"] == REPO.split("/")[0], "Wrong repository owner.")
    endpoint = f"repos/{REPO}/environments/{ENVIRONMENT}"
    branches = {"protected_branches": True, "custom_branch_policies": False}
    if create:
        policy = {"reviewers": [{"type": "User", "id": owner["id"]}], "prevent_self_review": False,
                  "deployment_branch_policy": branches}
        gh("api", "-X", "PUT", endpoint, "--input", "-", data=json.dumps(policy).encode())
    result = json.loads(gh("api", endpoint))
    rules = [r for r in result["protection_rules"] if r["type"] == "required_reviewers"]
    require(len(rules) == 1 and not rules[0]["prevent_self_review"]
            and [(r["type"], r["reviewer"]["id"]) for r in rules[0]["reviewers"]] == [("User", owner["id"])]
            and result["deployment_branch_policy"] == branches, "Check the package-signing reviewer and branch rules.")
    gh("secret", "set", "PACKAGE_SIGNING_KEY", "--env", ENVIRONMENT, "--repo", REPO, data=secret)


def new_batch(home, password, start):
    # Absolute dates let a retry find each completed slot.
    dates = [start + (455 + 365 * i) * 86400 for i in range(10)]

    def available():
        return {int(k[6]): f for f, k in primary(home).items()
                if k[6] and k[11] == "s" and k[14] == "+" and k[1] not in ("e", "r", "d", "i")}

    existing = available()
    for expiry in dates:
        if expiry not in existing:
            date = time.strftime("%Y%m%dT%H%M%S", time.gmtime(expiry))
            gpg(home, "--quick-add-key", feeds.KEY, "rsa3072", "sign", date, password=password)
    ready = available()
    require(all(date in ready for date in dates), "Missing signing subkey. Rerun the same command.")
    return [ready[date] for date in dates]


def revoke(home, password, current, listing):
    if listing[current][1] != "r":
        index = list(listing).index(current) + 1
        gpg(home, "--command-fd", "0", "--edit-key", feeds.KEY, password=password,
            data=f"key {index}\nrevkey\ny\n1\n\ny\nsave\n".encode())
        require(primary(home)[current][1] == "r", "Could not revoke the leaked subkey.")


def save_public(home):
    public = ROOT / "sweethome.asc"
    script = ROOT / "setup.sh"
    atomic(public, gpg(home, "--armor", "--export", feeds.KEY), 0o644)
    updated, count = re.subn(r"(?m)^digest=[0-9a-f]{64}$", "digest=" + feeds.sha(public), script.read_text())
    require(count == 1, "Missing SHA256 pin in setup.sh.")
    atomic(script, updated.encode(), 0o755)


def outside(path):
    path = path.resolve()
    require(not path.is_relative_to(ROOT) and not path.is_relative_to((Path.home() / ".gnupg").resolve()),
            "Use a separate folder outside the checkout and the default keyring.")
    return path


def manage(action, home, folder):
    state = home / "sweethome.json"
    record = json.loads(state.read_text()) if state.exists() else {}
    pending = record.get("pending")
    require(not pending or pending == action, f"Finish the interrupted {pending} first.")
    start = record.get("start", int(time.time()))
    listing = primary(home)
    batch = record.get("keys", [])
    require(batch or action == "setup", "Run setup first.")
    require(all(f in listing for f in batch), "Missing offline subkey.")
    current = batch[0] if batch else None
    if action != "setup":
        batch = batch[1:]
    batch = [f for f in batch if int(listing[f][6]) > start and listing[f][1] != "r"]
    if action == "setup" and len(batch) == 1 and int(listing[batch[0]][6]) <= start + 95 * 86400:
        batch = []
    require(batch or action != "next", "No subkeys left. Run setup near the last expiry.")
    if action == "leaked":
        print("Revoke the leaked signing subkey:", current)
    if not batch:
        print("Make ten signing subkeys. The first lasts 15 months. Each next one lasts a year longer.")
    if folder:
        print(f"Back up the key and revocation certificate in one encrypted file in {folder}.")
        print("Update sweethome.asc and setup.sh.")
    if action == "setup":
        print("Set up package-signing on GitHub with the owner as reviewer.")
    selected = batch[0] if batch else "the first new subkey"
    print(f"Send only {selected} to {REPO} as the signing key.")
    require(input("Continue? [y/N] ").strip().lower() in ("y", "yes"), "Cancelled.")
    branch = json.loads(gh("api", f"repos/{REPO}/branches/main"))
    require(branch["protected"], "Protect main first, then rerun this command:\n" + PROTECT)
    password = key_password(home)
    if folder:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = folder / f"sweethome-{action}-{start}.tar.gpg"
        if "backup" in record:
            require(path.is_file() and feeds.sha(path) == record["backup"], "Use the original backup folder.")
        else:
            phrase = getpass.getpass("New backup passphrase: ").encode()
            require(len(phrase) >= 16, "Use at least 16 characters for the backup.")
            require(phrase == getpass.getpass("Confirm backup passphrase: ").encode(), "Passphrases differ.")

    record.update(pending=action, start=start)
    atomic(state, json.dumps(record).encode(), 0o600)
    if action == "leaked":
        revoke(home, password, current, listing)
    if not batch:
        batch = new_batch(home, password, start)
    sub = batch[0]
    if folder:
        if "backup" not in record:
            atomic(path, backup(home, password, phrase), 0o600)
            record["backup"] = feeds.sha(path)
            atomic(state, json.dumps(record).encode(), 0o600)
        save_public(home)
    expiry = time.strftime("%Y-%m-%d UTC", time.gmtime(int(primary(home)[sub][6])))
    upload(ci_secret(home, sub, password), action == "setup")
    atomic(state, json.dumps({"keys": batch}).encode(), 0o600)
    print(f"Signing subkey: {sub} (expires {expiry})")
    if folder:
        print("Keep the backup offline. Push sweethome.asc and setup.sh together before publishing.")
    elif current:
        previous = time.strftime("%Y-%m-%d UTC", time.gmtime(int(listing[current][6])))
        print(f"Publish an app before {previous} to refresh the feed signatures.")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["setup", "next", "leaked"])
    parser.add_argument("home", type=Path, metavar="KEY_HOME")
    parser.add_argument("folder", nargs="?", type=Path, metavar="BACKUP_FOLDER")
    args = parser.parse_args()
    home = outside(args.home)
    require(home.is_dir() and not home.stat().st_mode & 0o077, "Use a private key folder (mode 700).")
    require(bool(args.folder) == (args.action != "next"), "Only setup and leaked take a backup folder.")
    require(sys.stdin.isatty(), "Run from a terminal.")
    with (home / "sweethome.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        manage(args.action, home, outside(args.folder) if args.folder else None)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"{exc.cmd[0]} failed. Check access and rerun the same command.")
    except (KeyboardInterrupt, EOFError, OSError, KeyError, json.JSONDecodeError):
        sys.exit("Interrupted. Rerun the same command to finish.")
    except ValueError as exc:
        sys.exit(str(exc))
