#!/usr/bin/env bash
# Run the full local suite with an isolated package database and no network.
set -euo pipefail
cd "$(dirname "$0")"
rpm_prefix=${1:-/usr}
deb_prefix=${2:-/usr}
exec unshare -Urn bwrap --unshare-pid --clearenv --dev /dev --proc /proc \
    --ro-bind /usr /usr --ro-bind /etc /etc --symlink usr/bin /bin \
    --symlink usr/lib /lib --symlink usr/lib /lib64 --tmpfs /tmp --tmpfs /run \
    --ro-bind "$rpm_prefix" /rpm --ro-bind "$deb_prefix" /deb \
    --ro-bind ../mintop /mintop --ro-bind ../glim-dictionary /glim-dictionary \
    --bind "$PWD" /sweethome --chdir /sweethome --setenv HOME /tmp \
    --setenv PATH /rpm/bin:/usr/bin:/deb/bin --setenv LD_LIBRARY_PATH /rpm/lib \
    --setenv RPM_CONFIGDIR /rpm/lib/rpm python3 -B -m unittest -v
