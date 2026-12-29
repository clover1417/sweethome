# Releasing an app

Every app builds and tests itself in its own repository. This one signs the finished files and puts them in the package managers. Nothing gets rebuilt on the way, so people install the same files that were tested.

## Publishing a version

1. Tag the version in the app's repository, for example `v0.4.0`. Its release workflow builds and tests everything, then leaves a draft release.
2. Read the draft and publish it.
3. Run this:

   ```sh
   gh workflow run publish.yml -R clover1417/sweethome -f app=glim -f version=0.4.0
   ```

4. It downloads the release, checks where the files came from, their checksums, versions and license, and then waits. Approve it on the Actions page.
5. After that it signs, publishes, and installs the app on clean machines to see if it really works. The Linux ones also update from the previous version.

If it stops halfway, run it again. If the version itself is broken, don't try to replace it. Fix the app and publish a higher number.

## Adding an app

Copy the closest file in [apps/](apps) and fill it in. The app's `release.yml` has to pack its files under the names in [CONTRACT](CONTRACT) and finish by calling the shared workflow here:

```yaml
uses: clover1417/sweethome/.github/workflows/draft.yml@main
```

Any of the existing apps is a good example to copy from. An app without a license won't be published.

## The signing key

There is one main key, and it stays off GitHub. GitHub only gets a signing key made from it, which runs out after a while. Ten of those are made at the start, about a year apart, and everybody who runs `setup.sh` already has the public half of all ten. So switching to the next one changes nothing for them.

Setting it up is needed once:

```sh
./key.py setup KEY_FOLDER BACKUP_FOLDER
```

It makes the ten keys, writes an encrypted backup, and gives GitHub the first one. Commit `sweethome.asc` and `setup.sh` afterwards, and keep the backup somewhere that isn't this computer.

About once a year, before the current one runs out:

```sh
./key.py next KEY_FOLDER
```

Then publish any app before the date it prints. Publishing also signs the older packages again, because apt and pacman refuse a signature once its key has run out.

If the key on GitHub leaks:

```sh
./key.py leaked KEY_FOLDER BACKUP_FOLDER
```

Commit the two files again and publish something right away. This time people do need to run `setup.sh` once more, so say it at the top of the README.

If the main key itself leaks or gets lost, there's no clever way out. Revoke it with the certificate in the backup, make a new one, and ask everybody to set up again.

All of these can be run again if they get interrupted.

## Running the tests

```sh
./test.sh
```

The tests make their own throwaway keys and don't use the network. You need Linux with bubblewrap, GnuPG, `dpkg-deb`, `rpmbuild`, `createrepo_c` and `repo-add`, and a checkout of `mintop` next to this one. If some of those tools aren't in the usual place, pass their folders: `./test.sh RPM_FOLDER DEB_FOLDER`.
