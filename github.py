"""Check an app release and publish the signed feeds."""
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import zipfile

import feeds
import publish as pub
from feeds import CONTRACT, output, require, run, sha
from publish import HUB


def slug(repo):
    return repo.removeprefix("https://github.com/")


def api(repo, path, body=None, method="POST"):
    cmd = ["gh", "api", f"repos/{slug(repo)}/{path}"]
    if body is None:
        return json.loads(output(*cmd))
    return json.loads(subprocess.check_output([*cmd, "-X", method, "--input", "-"],
                                              input=json.dumps(body).encode()))


def collect(source, app, version):
    pub.version_tuple(version)
    spec = pub.manifest(app)
    repo = spec["source"]
    tag = CONTRACT["tag"].format(version=version)
    release = api(repo, "releases/tags/" + tag)
    require(release["tag_name"] == tag and not release["draft"] and not release["prerelease"]
            and release["published_at"], f"Expected a published stable release for {repo} {tag}")
    target = api(repo, "git/ref/tags/" + tag)["object"]
    if target["type"] == "tag":
        target = api(repo, "git/tags/" + target["sha"])["object"]
    require(target["type"] == "commit" and re.fullmatch("[0-9a-f]{40}", target["sha"]), "Invalid tag target")
    bundle = CONTRACT["bundle"].format(app=app)
    sums = CONTRACT["checksums"]
    names = set(feeds.filenames(spec, version)) | {sums}
    extra = {spec["source_archive"].format(app=app, version=version)} if "source_archive" in spec else set()
    expected = names | extra | {bundle}
    require(sorted(a["name"] for a in release["assets"]) == sorted(expected),
            f"Expected exactly these release assets: {sorted(expected)}")
    run("gh", "release", "download", tag, "-R", slug(repo), "-D", source)
    require(all(p.is_file() and not p.is_symlink() for p in source.iterdir())
            and {p.name for p in source.iterdir()} == expected, "Downloaded release differs from listing")
    signer = slug(HUB) + "/" + CONTRACT["workflow"] + "@refs/heads/main"
    result = json.loads(output("gh", "attestation", "verify", source / sums, "--bundle", source / bundle,
                               "--repo", slug(repo), "--signer-workflow", signer, "--source-ref", "refs/tags/" + tag,
                               "--source-digest", target["sha"], "--deny-self-hosted-runners", "--format", "json"))
    require(len(result) == 1, "Expected a single verified attestation")
    statement = result[0]["verificationResult"]["statement"]
    details = statement["predicate"]["runDetails"]
    invocation = details["metadata"]["invocationId"]
    require(details["builder"]["id"] == "https://github.com/" + signer
            and re.fullmatch(re.escape(repo) + r"/actions/runs/[0-9]+/attempts/[0-9]+", invocation),
            "Wrong release builder or workflow invocation")
    info = api(repo, invocation.removeprefix(repo + "/"))
    require(info["conclusion"] == "success" and info["event"] == "push" and info["path"] == CONTRACT["caller"]
            and info["head_repository"]["full_name"] == slug(repo) and info["head_branch"] == tag
            and info["head_sha"] == target["sha"], "Expected a successful release workflow for the selected tag")
    subjects = statement["subject"]
    require(sorted((s["name"], s["digest"]["sha256"]) for s in subjects) ==
            sorted((name, sha(source / name)) for name in names | extra), "Wrong attestation subjects")
    digest = sha(source / bundle)
    for name in extra | {bundle}:
        (source / name).unlink()
    return {"commit": target["sha"], "invocation": invocation, "attestation": digest}


def latest(repo):
    if not json.loads(output("gh", "release", "list", "-R", slug(repo), "--limit", "1",
                             "--exclude-drafts", "--exclude-pre-releases", "--json", "tagName")):
        return None
    return api(repo, "releases/latest")["tag_name"]


def metadata_commit(repo, folder, tag):
    head = api(repo, "git/ref/heads/main")["object"]["sha"]
    base = api(repo, "git/commits/" + head)["tree"]["sha"]
    changes = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(folder)
        if relative.parts[0] not in {"bucket", "Casks", "Formula", "inventory.json", "snapshot.sha256"}:
            continue
        require(path.stat().st_size < 100_000_000, f"Git object too large: {relative}")
        blob = api(repo, "git/blobs", {"content": base64.b64encode(path.read_bytes()).decode(),
                                       "encoding": "base64"})
        changes.append({"path": str(relative), "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = api(repo, "git/trees", {"base_tree": base, "tree": changes})["sha"]
    if tree == base:
        return head
    return api(repo, "git/commits", {"message": " ".join(tag.rsplit("-v", 1)),
                                     "tree": tree, "parents": [head]})["sha"]


def upload(repo, tag, assets, commit):
    pub.read_release(assets)
    args = ["-R", slug(repo)]
    releases = json.loads(output("gh", "release", "list", *args, "--json", "isDraft,tagName", "--limit", "100"))
    match = next((r for r in releases if r["tagName"] == tag), None)
    if match is None:
        run("gh", "release", "create", tag, *args, "--draft", "--target", commit,
            "--title", tag, "--notes", "Signed packages and update indexes.")
    release = json.loads(output("gh", "release", "view", tag, *args, "--json", "isDraft,databaseId"))
    if release["isDraft"]:
        # Only incomplete drafts may be retried. Never replace assets of a published tag.
        run("gh", "release", "upload", tag, *args, "--clobber", *sorted(assets.iterdir()))
    path = f"repos/{slug(repo)}/releases/{release['databaseId']}/assets?per_page=100"
    pages = json.loads(output("gh", "api", "--paginate", "--slurp", path))
    uploaded = {a["name"]: a["digest"] for page in pages for a in page}
    require(uploaded == {p.name: "sha256:" + sha(p) for p in assets.iterdir()}, "Draft differs from local snapshot")
    require(release["isDraft"] or latest(repo) == tag, "Refusing to reactivate a historical tag")
    return release["isDraft"]


def deploy(snapshot, pages):
    state = pub.restore(snapshot)
    assets, metadata = snapshot / "assets", snapshot / "public"
    with zipfile.ZipFile(assets / "feeds.zip") as z:
        z.extractall(metadata)
    shutil.copyfile(assets / "inventory.json", metadata / "inventory.json")
    shutil.copytree(metadata / "rpm", pages / "rpm")
    for rpm in assets.glob("*.rpm"):
        shutil.copyfile(rpm, pages / "rpm" / rpm.name)
    tag = state["tag"]
    (metadata / "snapshot.sha256").write_text(sha(assets / CONTRACT["checksums"]) + "\n")
    commit = metadata_commit(HUB, metadata, tag)
    draft = upload(HUB, tag, assets, commit)
    require(latest(HUB) in (state["parent"], tag), "Stale inventory")
    if draft:
        run("gh", "release", "edit", tag, "-R", slug(HUB), "--target", commit, "--draft=false", "--latest")
    require(latest(HUB) == tag, "Release did not become latest")
    if api(HUB, "git/ref/heads/main")["object"]["sha"] != commit:
        api(HUB, "git/refs/heads/main", {"sha": commit, "force": False}, "PATCH")


def publish(work, app, version, pages, approval=None):
    if approval is not None:
        main_key = api(HUB, "contents/sweethome.asc?ref=main")
        feeds.signing_key(public=base64.b64decode(main_key["content"]))
    source = work / "source"
    provenance = collect(source, app, version)
    identity = provenance["commit"] + ":" + provenance["attestation"]
    if approval is None:
        pub.preflight(source, pub.manifest(app), version, work)
    else:
        require(approval == identity, "The release changed after review")
    tag = f"{app}-v{version}"
    previous = pin = None
    current = latest(HUB)
    if current:
        previous = work / "previous"
        run("gh", "release", "download", current, "-R", slug(HUB), "-D", previous / "assets")
        try:
            state = pub.restore(previous)
        except feeds.RetiredSigner:
            # Check old signatures against the digest on protected main.
            marker = api(HUB, "contents/snapshot.sha256?ref=main")
            pin = base64.b64decode(marker["content"]).decode().strip()
            require(re.fullmatch("[a-f0-9]{64}", pin), "Invalid recovery digest")
            state = pub.restore(previous, pin)
        require(state["tag"] == current, "Mismatched signed release")
        if tag == current:
            require(not pin and state["apps"][app]["provenance"] == provenance, "Conflicting release")
            if approval:
                deploy(previous, pages)
            return identity
        pub.update(state, app, version, pub.manifest(app))
        tree = api(HUB, "git/trees/main")["tree"]
        inventory = next((f for f in tree if f["path"] == "inventory.json"), None)
        if not inventory or inventory["sha"] != output("git", "hash-object", previous / "assets/inventory.json"):
            require(not pin, "Cannot recover an untrusted snapshot")
            if approval:
                deploy(previous, work / "recovery")
    else:
        require(all(entry["path"] != "inventory.json" for entry in api(HUB, "git/trees/main")["tree"]),
                "Missing published snapshot")
    if approval:
        snapshot = work / "next"
        snapshot.mkdir()
        pub.build(snapshot, app, version, source, previous, provenance, pin)
        deploy(snapshot, pages)
    return identity


if __name__ == "__main__":
    require(os.environ["GITHUB_REPOSITORY"] == slug(HUB) and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch", "Protected dispatch only")
    require(Path(os.environ["GNUPGHOME"]).is_dir(), "Missing signing directory")
    with tempfile.TemporaryDirectory() as tmp:
        identity = publish(Path(tmp), os.environ["APP"], os.environ["VERSION"], Path("site"),
                           os.environ.get("APPROVED"))
        with open(os.environ["GITHUB_OUTPUT"], "a") as stream:
            print("identity=" + identity, file=stream)
        print("Verified commit and attestation digest:", identity)
