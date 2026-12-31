"""Select compatible Homebrew packages and each Linux package's immediate predecessor."""
import json
import os
import platform
import sys
from pathlib import Path

import feeds
from publish import HUB, manifest


def plan(state, kind, arch, image=None):
    previous = {entry["app"]: entry for entry in state["history"]}

    def packages(spec, version):
        revision = spec.get("pacman_release", 1)
        for name, cpu, deb, rpm, pkg in feeds.native(spec, version):
            if cpu in (arch, "any"):
                yield name, {"deb": (feeds.deb_version(spec, version), deb),
                             "rpm": (version + "-1", rpm),
                             "pacman": (f"{version}-{revision}", pkg)}[kind]

    for app, record in state["apps"].items():
        spec = record["spec"]
        if kind == "brew":
            mac = spec.get("mac", {})
            cpus = mac.get("architectures", [])
            if arch in cpus or (arch == "arm64" and "aarch64" in cpus):
                yield (spec["packages"][0], "--cask" if "app" in mac else "--formula",
                       mac.get("app", mac.get("bundle", "-")))
            continue
        skip = ()
        if kind == "deb" and image == "debian:bookworm":
            skip = manifest(app).get("skip_bookworm", ())
        older, url = {}, "-"
        if old := previous.get(app):
            url = f"{HUB}/releases/download/{old['tag']}"
            before = spec | {"packages": old["packages"], "pacman_release": old["pacman_release"]}
            older = dict(packages(before, old["version"]))
        for name, (current, _) in packages(spec, record["version"]):
            if name in skip:
                continue
            prior, filename = older.get(name, ("-", "-"))
            yield name, current, prior, url, filename, old["digest"] if old else "-"


if __name__ == "__main__":
    inventory = json.loads(Path(__file__).with_name("inventory.json").read_text())
    for row in plan(inventory, sys.argv[1], platform.machine(), os.environ.get("IMAGE")):
        print(*row)
