# Releasing an app

Every app builds and tests itself in its own repository. This one signs the finished files and puts them in the package managers. Nothing gets rebuilt on the way, because otherwise people would install something nobody has tested.

## Publishing a version

Tag the version in the app's repository, for example `v0.4.0`. Look at the message of the commit you're tagging first, because if it has `[skip ci]` in it, github skips the tag as well and nothing tells you. When that happens, push another commit without it and tag that one. The release workflow builds and tests everything, then leaves a draft release. Read the draft and publish it, then run this:

```sh
gh workflow run publish.yml -R clover1417/sweethome -f app=glim -f version=0.4.0
```

It downloads the release and checks that everything in it is what it claims to be. Then it waits for you to approve it on the Actions page. After that it signs, publishes, and installs the app on clean machines to see if it really works. The linux ones also update from the previous version.

If it stops halfway, run it again. If the version itself is broken, don't try to replace it. Fix the app and publish a higher number.

## Adding an app

Copy the closest file in [apps/](apps) and fill it in. The app's `release.yml` has to pack its files under the names in [CONTRACT](CONTRACT) and finish by calling [draft.yml](.github/workflows/draft.yml) from here. The end of [mintop's](https://github.com/clover1417/mintop/blob/main/.github/workflows/release.yml) shows how. An app without a license won't be published.

## The signing key

There is one main key and it stays off github. What github gets instead is a signing key made from it, which runs out after a while. Ten of those are made at the start, about a year apart. Everybody who runs `setup.sh` already has the public half of all ten, so nobody notices when you switch to the next one.

Setting it up is needed once:

```sh
./key.py setup KEY_FOLDER BACKUP_FOLDER
```

It makes the ten keys, writes an encrypted backup and gives github the first one. Commit `sweethome.asc` and `setup.sh` afterwards, and keep the backup somewhere that isn't this computer.

About once a year, before the current one runs out:

```sh
./key.py next KEY_FOLDER
```

Then publish any app before the date it prints. Publishing also signs the older packages again, because apt and pacman refuse a signature once its key has run out.

If the key on github leaks:

```sh
./key.py leaked KEY_FOLDER BACKUP_FOLDER
```

Commit the two files again and publish something right away. This time people do need to run `setup.sh` once more, so say it at the top of the README.

If the main key itself leaks or gets lost, there's no clever way out. Revoke it with the certificate in the backup, make a new one, and then everybody has to set up again.

All of these can be run again if they get interrupted.

## Running the tests

```sh
./test.sh
```

The tests make their own throwaway keys and don't use the network. You need linux with bubblewrap, GnuPG, `dpkg-deb`, `rpmbuild`, `createrepo_c` and `repo-add`, and a checkout of `mintop` next to this one. If some of those tools aren't in the usual place, pass their folders: `./test.sh RPM_FOLDER DEB_FOLDER`.
