#!/usr/bin/env bash
set -Eeuo pipefail
umask 022
die() { echo "$*" >&2; exit 1; }
trap 'die "Setup failed. Check the error above and your access to /etc, then run setup again."' ERR

fingerprint=7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C
digest=e063038c8336d43501ae6aaca761c4881ae4ef7acc497fac682ca696e37bf4b1
download=https://github.com/clover1417/sweethome/releases/latest/download
old=https://github.com/clover1417/glim-dictionary/releases/latest/download
keyurl=https://raw.githubusercontent.com/clover1417/sweethome/main/sweethome.asc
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
    [[ ! -L $etc/$filename && ! -L $state/key.asc ]] || die "Refusing linked repository settings."
    if [[ -f $state/include || ( -f $state/original && $filename == pacman.d/* ) ]]; then
        include="Include = /etc/$filename"
        [[ $(grep -Fxc "$include" "$pacconf") == 1 ]] || die "Restore the managed Include line in $pacconf first."
    fi
}
check_key() {
    local actual
    actual=$(gpg --quiet --homedir "$tmp" --batch --with-colons --show-keys "$1" |
        awk -F: '$1=="pub" {primary=1} primary && $1=="fpr" {print $10; primary=0}') || die "Unexpected public key. Expected $fingerprint."
    [[ $actual == "$fingerprint" ]] || die "Unexpected public key. Expected $fingerprint."
}
rpm_key() {
    local id=${fingerprint: -8}
    if [[ $(rpm --version) == *" 4."* ]]; then
        # RPM 4 indexes certificates by primary ID and can ignore an updated binding.
        local name=gpg-pubkey-${id,,}
        rpm -q "$name" --qf '%{DESCRIPTION}\n' > "$tmp/old.asc" 2>/dev/null || return 1
        command -v gpg >/dev/null || die "Install GnuPG to check the previous RPM key."
        check_key "$tmp/old.asc"
        rpm -e "$name" || die "Could not remove the previous RPM key."
    else
        rpmkeys --list "$fingerprint" >/dev/null 2>&1 || return 1
        if [[ $1 == remove ]]; then
            rpmkeys --delete "$fingerprint" || die "Could not remove the RPM key."
        fi
    fi
}
if [[ ${1-} == --remove ]]; then
    if [[ ! -f $state/managed ]]; then
        echo "There is no sweethome repository to remove."
        exit 0
    fi
    check_settings
    if [[ -f $state/include || ( -f $state/original && $filename == pacman.d/* ) ]]; then
        sed -i "$(grep -Fnx "$include" "$pacconf" | cut -d: -f1)d" "$pacconf"
        rm -f "$state/include"
    fi
    if [[ -f $state/key-added ]]; then
        pacman-key --gpgdir "$etc/pacman.d/gnupg" --delete "$fingerprint"
        rm "$state/key-added"
    fi
    if [[ -z $root && -f $state/rpm-added ]]; then
        tmp=$(mktemp -d)
        trap 'rm -rf "$tmp"' EXIT
        rpm_key remove || :
        rm "$state/rpm-added"
    fi
    rm -f "$state/original"
    rm "$etc/$filename"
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
    echo "To install an app: sudo $command PACKAGE"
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
managed=
if [[ -f $state/managed ]]; then
    check_settings
    managed=$filename
    if grep -Fxq "# $digest" "$state/managed"; then
        echo "The sweethome repository is already set up for $manager."
        explain
        refresh_apt
        exit 0
    fi
else
    [[ ! -e $state && ! -L $state ]] || die "$state already exists. Check its contents and move it aside before running setup."
fi
command -v curl >/dev/null || die "Setup needs curl to download the signing key. Install curl and run setup again."
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL --proto '=https' --proto-redir '=https' "$keyurl" -o "$tmp/key.asc" ||
    die "Could not download the signing key. Check your connection to $keyurl and try again."
bad_key() { die "The signing key did not match. Check the published fingerprint against $fingerprint before trying again."; }
[[ $(sha256sum < "$tmp/key.asc") == "$digest  -" ]] || bad_key
if command -v gpg >/dev/null; then check_key "$tmp/key.asc"; fi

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
if [[ -n $managed ]]; then filename=$managed; fi
for file in "${configs[@]}"; do
    [[ -f $file && $file != "$etc/$managed" ]] || continue
    active=$(sed '/^[[:space:]]*#/d' "$file")
    [[ $active != *"$download"* && $active != *"$pages"* ]] ||
        die "Sweethome is already listed in $file. Disable that entry before running setup."
    if [[ $active == *"$old"* || $active == *https://clover1417.github.io/glim-dictionary/rpm* ||
          $active == *https://raw.githubusercontent.com/clover1417/glim-dictionary/main/rpm* ]]; then
        [[ -z $legacy && -z $managed && ! -L $file ]] || die "Found duplicate or linked Glim settings in $file. Keep one regular Glim file and try again."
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
[[ -n $managed || -n $legacy || (! -e $etc/$filename && ! -L $etc/$filename) ]] || die "$etc/$filename is in use. Review it and move it aside before trying again."
if [[ $manager == pacman && -n $legacy ]]; then
    grep -Fxq "Include = /etc/$filename" "$pacconf" || die "The Glim repository is disabled. Restore its Include line in $pacconf or move $legacy aside."
fi
rpm_added=
if [[ -z $root && ( $manager == dnf || $manager == zypper ) ]]; then
    rpm_key refresh || rpm_added=yes
    rpmkeys --import "$tmp/key.asc"
fi
# DNF 5 caches metadata keys separately and accepts old signatures from revoked subkeys.
if [[ $manager == dnf ]] && command -v gpg >/dev/null; then
    gpg --homedir "$tmp" --quiet --batch --import "$tmp/key.asc"
    if gpg --homedir "$tmp" --batch --with-colons --list-keys "$fingerprint" | grep '^sub:r:' >/dev/null; then
        gpg --homedir "$tmp" --batch --armor --export-filter 'drop-subkey=revoked -t' --export "$fingerprint" > "$tmp/key.asc"
    fi
    for cached in "$root"/var/cache/libdnf5/sweethome-*/pubring/"${fingerprint: -16}.pub"; do
        [[ $cached =~ /sweethome-[0-9a-f]{16}/pubring/ ]] || continue
        [[ -f $cached && ! -L $cached ]] || die "Check $cached before running setup."
        check_key "$cached"
        gpg --homedir "$tmp" --batch --dearmor < "$tmp/key.asc" > "$tmp/dnf.gpg"
        install -m644 "$tmp/dnf.gpg" "$cached"
    done
fi
if [[ -z $managed ]]; then mkdir "$state"; fi
if [[ $rpm_added ]]; then touch "$state/rpm-added"; fi
if [[ $manager == pacman ]]; then
    keyring=$etc/pacman.d/gnupg
    if ! pacman-key --gpgdir "$keyring" --finger "$fingerprint" >/dev/null 2>&1; then
        touch "$state/key-added"
    fi
    pacman-key --gpgdir "$keyring" --add "$tmp/key.asc"
    pacman-key --gpgdir "$keyring" --lsign-key "$fingerprint"
    if [[ -n $legacy ]]; then
        touch "$state/include"
    elif [[ -z $managed ]] && ! grep -Fxq "$include" "$pacconf"; then
        printf '%s\n' "$include" >> "$pacconf"
        touch "$state/include"
    fi
fi
install -m644 "$tmp/key.asc" "$state/key.asc"
install -Dm644 "$tmp/repo" "$etc/$filename"
(cd "$etc" && sha256sum "$filename" sweethome/key.asc && echo "# $digest") > "$state/managed"
if [[ -n $legacy ]]; then echo "Replaced the old Glim repository with sweethome."; fi
echo "Added the sweethome repository and its signing key for $manager."
explain
refresh_apt
