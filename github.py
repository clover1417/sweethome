"""Transport for the protected workflow. Only signed snapshots cross the release boundary."""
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
from publish import HUB, LEGACY


def slug(repo):
    return repo.removeprefix("https://github.com/")


def api(repo, path, body=None, method="POST"):
    cmd = ["gh", "api", f"repos/{slug(repo)}/{path}"]
    if body is None:
        return json.loads(output(*cmd))
    return json.loads(subprocess.check_output([*cmd, "-X", method, "--input", "-"],
                                              input=json.dumps(body).encode()))


def collect(source, app, version, run_id):
    pub.version_tuple(version)
    spec = pub.manifest(app)
    repo = spec["source"]
    tag = CONTRACT["tag"].format(version=version)
    path = f"actions/runs/{int(run_id)}"
    info = api(repo, path)
    require(info["conclusion"] == CONTRACT["conclusion"] and info["event"] == CONTRACT["event"]
            and info["head_branch"] == tag and info["head_repository"]["full_name"] == slug(repo)
            and info["path"] == CONTRACT["workflow"], f"Select a successful {CONTRACT['workflow']} run for {repo} {tag}")
    target = api(repo, "git/ref/tags/" + tag)["object"]
    if target["type"] == "tag":
        target = api(repo, "git/tags/" + target["sha"])["object"]
    require(target["type"] == "commit" and target["sha"] == info["head_sha"],
            f"The run commit differs from {tag}. Check the tag before publishing.")
    matches = [a for a in api(repo, path + "/artifacts?per_page=100")["artifacts"]
               if a["name"] == CONTRACT["artifact"] and not a["expired"]]
    require(len(matches) == 1, f"Expected one unexpired {CONTRACT['artifact']} artifact. Check run {run_id}.")
    artifact = matches[0]
    archive = source.parent / (CONTRACT["artifact"] + ".zip")
    with archive.open("wb") as stream:
        run("gh", "api", f"repos/{slug(repo)}/actions/artifacts/{artifact['id']}/zip", stdout=stream)
    require(artifact["digest"] == "sha256:" + sha(archive), "Actions artifact digest mismatch")
    with zipfile.ZipFile(archive) as z:
        expected = set(feeds.filenames(spec, version)) | {CONTRACT["checksums"]}
        require(sorted(z.namelist()) == sorted(expected),
                f"Check for duplicate files and missing or extra downloads: {sorted(expected ^ set(z.namelist()))}")
        z.extractall(source)
    return {"run": run_id, "commit": info["head_sha"], "digest": artifact["digest"]}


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
        if relative.parts[0] not in {"bucket", "Casks", "Formula", "inventory.json"}:
            if repo != LEGACY or relative.parts[:2] != ("rpm", "repodata"):
                continue
        require(path.stat().st_size < 100_000_000, f"Git object too large: {relative}")
        blob = api(repo, "git/blobs", {"content": base64.b64encode(path.read_bytes()).decode(),
                                       "encoding": "base64"})
        changes.append({"path": str(relative), "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = api(repo, "git/trees", {"base_tree": base, "tree": changes})["sha"]
    if tree == base:
        return head
    return api(repo, "git/commits", {"message": "Publish package indexes for " + tag,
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
    targets = [(HUB, state["tag"], assets, metadata)]
    legacy = metadata / "legacy"
    if legacy.exists():
        record = state["apps"]["glim"]
        for name in pub.payload(record):
            os.link(assets / name, legacy / "assets" / name)
        pub.read_release(legacy / "assets")
        old = latest(LEGACY)
        tag = "v" + record["version"]
        require(old == tag or old == "v" + next(r["version"] for r in reversed(state["history"])
                                                if r["app"] == "glim"), "Glim advanced independently")
        targets.append((LEGACY, tag, legacy / "assets", legacy / "feeds"))
    prepared = []
    for repo, tag, files, folder in targets:
        commit = metadata_commit(repo, folder, tag)
        prepared.append((repo, tag, commit, upload(repo, tag, files, commit)))
    require(latest(HUB) in (state["parent"], state["tag"]), "Stale inventory")
    for repo, tag, commit, draft in prepared:
        if draft:
            run("gh", "release", "edit", tag, "-R", slug(repo), "--target", commit, "--draft=false", "--latest")
        require(latest(repo) == tag, "Release did not become latest")
    # A pending hub inventory commit also acts as the recovery marker on the next run.
    for repo, _, commit, _ in reversed(prepared):
        if api(repo, "git/ref/heads/main")["object"]["sha"] != commit:
            api(repo, "git/refs/heads/main", {"sha": commit, "force": False}, "PATCH")


def publish(work, app, version, run_id, pages):
    bootstrap = app == "bootstrap"
    if bootstrap:
        app, version = "glim", "0.3.0"
    pub.version_tuple(version)
    pub.manifest(app, bootstrap)
    tag = f"{app}-v{version}"
    previous, archive = None, None
    current = latest(HUB)
    if current:
        previous = work / "previous"
        run("gh", "release", "download", current, "-R", slug(HUB), "-D", previous / "assets")
        state = pub.restore(previous)
        require(state["tag"] == current, "Mismatched signed release")
        if tag == current:
            record = state["apps"][app]
            require(bootstrap or record["provenance"]["run"] == run_id, "Conflicting release")
            return deploy(previous, pages)
        require(not bootstrap, "Already initialized")
        tree = api(HUB, "git/trees/main")["tree"]
        inventory = next((f for f in tree if f["path"] == "inventory.json"), None)
        if not inventory or inventory["sha"] != output("git", "hash-object", previous / "assets/inventory.json"):
            deploy(previous, work / "recovery")
    else:
        require(latest(LEGACY) == "v0.3.0", "Review changed Glim baseline before initializing")
        archive = work / "archive"
        run("gh", "release", "download", "v0.3.0", "-R", slug(LEGACY), "-D", archive)
    snapshot = work / "next"
    snapshot.mkdir()
    if bootstrap:
        pub.bootstrap(snapshot, archive)
    else:
        source = work / "source"
        provenance = collect(source, app, version, run_id)
        pub.build(snapshot, app, version, source, previous, archive, provenance)
    deploy(snapshot, pages)


if __name__ == "__main__":
    require(os.environ["GITHUB_REPOSITORY"] == slug(HUB) and os.environ["GITHUB_REF"] == "refs/heads/main"
            and os.environ["GITHUB_EVENT_NAME"] == "workflow_dispatch", "Protected dispatch only")
    require(Path(os.environ["GNUPGHOME"]).is_dir(), "Missing signing directory")
    with tempfile.TemporaryDirectory() as tmp:
        publish(Path(tmp), os.environ["APP"], os.environ["VERSION"], os.environ["RUN_ID"], Path("site"))
