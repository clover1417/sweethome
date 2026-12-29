# How an app gets in here

One rule runs through all of this: people get the exact files that were tested. Nothing is built again on the way.

1. An app's repository gets a version tag. Its own release workflow builds, tests and packs everything, then hands over one artifact called `verified-assets`.
2. In this repository, start **Publish packages** and pick the app, its version and the number of that workflow run.
3. The publisher checks who built the files, their checksums, versions, processor types and license. Anything odd stops it.
4. It adds them to everything already published, signs the full set and checks the result before anyone can see it.
5. Fresh machines then install from the live addresses. The Linux ones also update from the version before, and the Windows and Mac ones start each app and remove it again.

```sh
gh workflow run publish.yml -R clover1417/sweethome -f app=mintop -f version=0.1.0 -f run=123456789
```

Releases wait in line, so two at once can't lose each other. If one stops halfway, start it again.

A bad version is never replaced. Publish a higher one.

## What an app must hand over

[CONTRACT](CONTRACT) lists every file name, and the publisher reads that same file. To add an app, copy the closest file in [apps/](apps), fill it in and make the app's release workflow produce those names. An app without a license doesn't get published.

## The key

Every repository trusts one key, including Glim's older one. It lives in the protected `package-signing` environment. A pull request can't reach it, and a publish waits for approval. Keep an encrypted copy offline together with its revocation certificate. If the key is lost, nobody can be sent an update they will accept.

## Trying a change

```sh
./test.sh
```

It makes throwaway keys and runs without network. On Linux it needs bubblewrap, GnuPG, `dpkg-deb`, `rpmbuild`, `createrepo_c` and `repo-add`, with the `mintop` and `glim-dictionary` checkouts beside this one. If a tool lives somewhere else, pass its folder: `./test.sh RPM_FOLDER DEB_FOLDER`.
