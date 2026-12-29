#!/usr/bin/env bash
set -Eeuo pipefail
umask 022
die() { echo "$*" >&2; exit 1; }
trap 'die "Setup failed. Check the error above and your access to /etc, then run setup again."' ERR

fingerprint=7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C
download=https://github.com/clover1417/sweethome/releases/latest/download
old=https://github.com/clover1417/glim-dictionary/releases/latest/download
keyurl=https://raw.githubusercontent.com/clover1417/glim-dictionary/main/glim.asc
pages=https://clover1417.github.io/sweethome/rpm/
root=
if [[ ${1-} == --root ]]; then
    [[ -d ${2-} ]] || die "The system folder is missing. Supply an existing folder after --root."
    root=$(realpath -e "$2")
    [[ $root != / ]] || die "Use --root only for a separate system tree."
    shift 2
fi
[[ -n $root || $EUID == 0 ]] || die "Setup needs permission to write to /etc. Run it with sudo."
[[ $# == 0 || ($# == 1 && $1 == --remove) ]] || die "Unknown option. Run setup.sh to add sweethome or setup.sh --remove to undo it."
etc=$root/etc
state=$etc/sweethome
pacconf=$etc/pacman.conf
include='Include = /etc/pacman.d/sweethome.conf'
check_settings() {
    (cd "$etc" && sha256sum --check --quiet sweethome/managed) ||
        die "The sweethome files changed. Back up your edits and restore the listed files before trying again."
    read -r _ filename < "$state/managed"
}
if [[ ${1-} == --remove ]]; then
    if [[ ! -f $state/managed ]]; then
        echo "There is no sweethome repository to remove."
        exit 0
    fi
    check_settings
    if [[ -f $state/include ]]; then
        sed -i '\|^Include = /etc/pacman\.d/sweethome\.conf$|d' "$pacconf"
        rm "$state/include"
    fi
    if [[ -f $state/key-added ]]; then
        pacman-key --gpgdir "$etc/pacman.d/gnupg" --delete "$fingerprint"
        rm "$state/key-added"
    fi
    if [[ -f $state/original ]]; then
        mv "$state/original" "$etc/$filename"
        echo "Restored your previous Glim repository."
    else
        rm "$etc/$filename"
    fi
    rm "$state/managed" "$state/key.asc"
    rmdir "$state"
    echo "Removed the sweethome repository. Your installed apps are still in place."
    exit 0
fi

cpu=$(uname -m)
case $cpu in x86_64|aarch64) ;; *) die "No packages are available for $cpu. Use a 64-bit x86 or ARM system.";; esac
managers=(pacman zypper apt-get dnf)
if [[ -f $etc/os-release ]]; then
    case $(grep -E '^(ID|ID_LIKE)=' "$etc/os-release") in
        *debian*|*ubuntu*) managers=(apt-get) ;;
        *suse*) managers=(zypper) ;;
        *fedora*|*rhel*) managers=(dnf) ;;
        *arch*) managers=(pacman) ;;
    esac
fi
for manager in "${managers[@]}"; do
    [[ -x $root/usr/bin/$manager ]] && break
done
[[ -x $root/usr/bin/$manager ]] || die "No supported package manager found. Use a distribution with APT, DNF, Zypper or pacman."
explain() {
    case $manager in
        apt-get) command='apt install' ;;
        dnf) command='dnf install' ;;
        zypper) command='zypper install' ;;
        pacman) command='pacman -Syu' ;;
    esac
    echo "To install Glim: sudo $command glim-dictionary"
    if [[ -f $0 ]]; then
        printf 'To remove the repository: sudo bash %q --remove\n' "$0"
    else
        echo "To remove the repository: curl -fsSL https://raw.githubusercontent.com/clover1417/sweethome/main/setup.sh | sudo bash -s -- --remove"
    fi
}
refresh_apt() {
    if [[ $manager == apt-get && -z $root ]]; then
        apt-get -qq -o "Dir::Etc::sourcelist=$etc/$filename" -o Dir::Etc::sourceparts=- update --error-on=any ||
            die "APT could not refresh sweethome. Check your connection and run sudo apt update before installing an app."
    fi
}
if [[ -f $state/managed ]]; then
    check_settings
    echo "The sweethome repository is already set up for $manager."
    explain
    refresh_apt
    exit 0
fi
[[ ! -e $state ]] || die "$state already exists. Check its contents and move it aside before running setup."
command -v curl >/dev/null || die "Setup needs curl to download the signing key. Install curl and run setup again."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --proto '=https' --proto-redir '=https' "$keyurl" -o "$tmp/key.asc" ||
    die "Could not download the signing key. Check your connection to $keyurl and try again."
bad_key() { die "The signing key did not match. Check the published fingerprint against $fingerprint before trying again."; }
if command -v gpg >/dev/null; then
    actual=$(gpg --quiet --homedir "$tmp" --batch --with-colons --show-keys "$tmp/key.asc" |
        awk -F: '$1=="pub" {primary=1} primary && $1=="fpr" {print $10; primary=0}') || bad_key
    [[ $actual == "$fingerprint" ]] || bad_key
else
    # Minimal APT images have gpgv only. Accept only the exact public key with this fingerprint.
    digest=e063038c8336d43501ae6aaca761c4881ae4ef7acc497fac682ca696e37bf4b1
    [[ $(sha256sum < "$tmp/key.asc") == "$digest  -" ]] || bad_key
fi

shopt -s nullglob
case $manager in
    apt-get)
        filename=apt/sources.list.d/sweethome.sources
        configs=("$etc"/apt/sources.list "$etc"/apt/sources.list.d/*.{list,sources})
        cat > "$tmp/repo" <<EOF
Types: deb
URIs: $download/
Suites: ./
Architectures: amd64 arm64
Signed-By: /etc/sweethome/key.asc
EOF
        ;;
    dnf|zypper)
        dir=yum.repos.d
        if [[ $manager == zypper ]]; then dir=zypp/repos.d; fi
        filename=$dir/sweethome.repo
        configs=("$etc/$dir"/*.repo)
        cat > "$tmp/repo" <<EOF
[sweethome]
name=sweethome
baseurl=$pages
enabled=1
autorefresh=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=file:///etc/sweethome/key.asc
EOF
        ;;
    pacman)
        filename=pacman.d/sweethome.conf
        configs=("$pacconf" "$etc"/pacman.d/*.conf)
        printf '[sweethome-%s]\nSigLevel = Required\nServer = %s\n' "$cpu" "$download" > "$tmp/repo"
        printf '[glim-%s]\nSigLevel = Required\nServer = %s\n' "$cpu" "$old" > "$tmp/old"
        ;;
esac

legacy=
for file in "${configs[@]}"; do
    [[ -f $file ]] || continue
    active=$(sed '/^[[:space:]]*#/d' "$file")
    [[ $active != *"$download"* && $active != *"$pages"* ]] ||
        die "Sweethome is already listed in $file. Disable that entry before running setup."
    if [[ $active == *"$old"* || $active == *https://clover1417.github.io/glim-dictionary/rpm* ||
          $active == *https://raw.githubusercontent.com/clover1417/glim-dictionary/main/rpm* ]]; then
        [[ -z $legacy && ! -L $file ]] || die "Found duplicate or linked Glim settings in $file. Keep one regular Glim file and try again."
        case $(sha256sum < "$file" | cut -d' ' -f1) in
            e63284a8c0cca4e39b9d64281a74f639317690f716a471efaf8dd30fe5d7819d|\
            1559d446ad9fcc818036120aaad7ece15c07156144e80d8956294564e6d59fdf|\
            6cbc609abde8bec3b38398ca131c0d19daf7ef63404d8c84a9d3f876bb8f95d6|\
            81ba2484a143a0d72e0ad3c1cfac88c859cf022b6a357d6d8da30d039d3347bd) ;;
            *) cmp -s "$tmp/old" "$file" || die "The Glim settings in $file were customized. Back them up and disable that entry before running setup." ;;
        esac
        filename=${file#"$etc"/}
        legacy=$file
    fi
done
[[ -n $legacy || (! -e $etc/$filename && ! -L $etc/$filename) ]] || die "$etc/$filename is in use. Review it and move it aside before trying again."
if [[ $manager == pacman && -n $legacy ]]; then
    grep -Fxq "Include = /etc/$filename" "$pacconf" || die "The Glim repository is disabled. Restore its Include line in $pacconf or move $legacy aside."
fi
mkdir "$state"
install -m644 "$tmp/key.asc" "$state/key.asc"
if [[ -n $legacy ]]; then cp -p "$legacy" "$state/original"; fi
if [[ $manager == pacman ]]; then
    keyring=$etc/pacman.d/gnupg
    if ! pacman-key --gpgdir "$keyring" --finger "$fingerprint" >/dev/null 2>&1; then
        pacman-key --gpgdir "$keyring" --add "$state/key.asc"
        touch "$state/key-added"
    fi
    pacman-key --gpgdir "$keyring" --lsign-key "$fingerprint"
    if [[ -z $legacy ]] && ! grep -Fxq "$include" "$pacconf"; then
        printf '%s\n' "$include" >> "$pacconf"
        touch "$state/include"
    fi
fi
install -Dm644 "$tmp/repo" "$etc/$filename"
(cd "$etc" && sha256sum "$filename" sweethome/key.asc > sweethome/managed)
if [[ -n $legacy ]]; then echo "Replaced the Glim repository. Removing sweethome will restore it."; fi
echo "Added the sweethome repository and its signing key for $manager."
explain
refresh_apt
