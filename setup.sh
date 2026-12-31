#!/usr/bin/env bash
set -Eeuo pipefail
umask 022
die() { echo "$*" >&2; exit 1; }
trap 'die "Setup failed. Check the error above and your access to /etc, then run setup again."' ERR

fingerprint=7D2EA9B109AA2F88BCB8A5CC8DA9979C3F77576C
digest=722d3a21ef0382b0249d12fe8827c69addb05e0d51b85f0ce4a7c9f2181fb262
download=https://github.com/clover1417/sweethome/releases/latest/download
raw=https://raw.githubusercontent.com/clover1417/sweethome/main
pages=https://clover1417.github.io/sweethome/rpm/

root=
if [[ ${1-} == --root ]]; then
    [[ -d ${2-} ]] || die "The system folder is missing. Supply an existing folder after --root."
    root=$(realpath -e "$2")
    [[ $root != / ]] || die "Use --root only for a separate system tree."
    shift 2
fi
[[ -n $root || $EUID == 0 ]] || die "Setup needs permission to write to /etc. Run it with sudo."
apps=()
if [[ $# != 1 || $1 != --remove ]]; then apps=("$@"); fi
for app in "${apps[@]}"; do
    [[ $app =~ ^[a-z0-9][a-z0-9.+-]*$ ]] ||
        die "Unknown option $app. Run setup.sh APP to install an app or setup.sh --remove to undo the setup."
done
[[ -z $root || ${#apps[@]} == 0 ]] || die "Apps can't be installed into a separate system tree."

etc=$root/etc
state=$etc/sweethome
pacconf=$etc/pacman.conf
include='Include = /etc/pacman.d/sweethome.conf'
managed=
if [[ -f $state/managed ]]; then
    read -r _ managed < "$state/managed"
    case $managed in
        apt/sources.list.d/sweethome.sources|pacman.d/sweethome.conf) ;;
        yum.repos.d/sweethome.repo|zypp/repos.d/sweethome.repo) ;;
        *) die "Unexpected repository file in $state/managed." ;;
    esac
    [[ ! -L $state && ! -L $state/managed && ! -L $etc/$managed && ! -L $state/key.asc ]] ||
        die "Refusing linked repository settings."
    (cd "$etc" && sha256sum --check --strict --quiet sweethome/managed) ||
        die "The sweethome files changed. Back up your edits and restore the listed files before trying again."
    if [[ -f $state/include ]]; then
        include_line=$(grep -Fnx "$include" "$pacconf" | cut -d: -f1 || :)
        [[ $include_line =~ ^[0-9]+$ ]] || die "Restore the managed Include line in $pacconf first."
    fi
elif [[ ${1-} == --remove ]]; then
    echo "There is no sweethome repository to remove."
    exit 0
elif [[ -e $state || -L $state ]]; then
    die "$state already exists. Check its contents and move it aside before running setup."
fi

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
gpg_tmp() { gpg --homedir "$tmp" --batch "$@"; }

check_key() {
    local actual
    actual=$(gpg_tmp --quiet --with-colons --show-keys "$1" |
        awk -F: '$1=="pub" {primary=1} primary && $1=="fpr" {print $10; primary=0}') || die "Unexpected public key. Expected $fingerprint."
    [[ $actual == "$fingerprint" ]] || die "Unexpected public key. Expected $fingerprint."
}

rpm_key() {
    local id=${fingerprint: -8}
    if [[ $(rpm --version) == *" 4."* ]]; then
        # RPM 4 indexes certificates by primary ID and can ignore an updated binding.
        local name=gpg-pubkey-${id,,}
        rpm -q "$name" --qf '%{DESCRIPTION}\n' > "$tmp/rpm.asc" 2>/dev/null || return 1
        command -v gpg >/dev/null || die "Install GnuPG to check the previous RPM key."
        check_key "$tmp/rpm.asc"
        rpm -e "$name" || die "Could not remove the previous RPM key."
    else
        rpmkeys --list "$fingerprint" >/dev/null 2>&1 || return 1
        if [[ $1 == remove ]]; then
            rpmkeys --delete "$fingerprint" || die "Could not remove the RPM key."
        fi
    fi
}

if [[ ${1-} == --remove ]]; then
    if [[ -f $state/include ]]; then
        sed -i "${include_line}d" "$pacconf"
        rm "$state/include"
    fi
    if [[ -f $state/key-added ]]; then
        pacman-key --gpgdir "$etc/pacman.d/gnupg" --delete "$fingerprint"
        rm "$state/key-added"
    fi
    if [[ -z $root && -f $state/rpm-added ]]; then
        rpm_key remove || :
        rm "$state/rpm-added"
    fi
    rm "$etc/$managed" "$state/managed" "$state/key.asc"
    rmdir "$state"
    echo "Removed the sweethome repository. Your installed apps are still in place."
    exit 0
fi

cpu=$(uname -m)
[[ $cpu == x86_64 || $cpu == aarch64 ]] || die "No packages are available for $cpu. Use a 64-bit x86 or ARM system."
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

install_cmd="$manager install"
shopt -s nullglob
case $manager in
    apt-get)
        install_cmd="apt install"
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
        install_cmd="pacman -Syu"
        filename=pacman.d/sweethome.conf
        configs=("$pacconf" "$etc"/pacman.d/*.conf)
        printf '[sweethome-%s]\nSigLevel = Required\nServer = %s\n' "$cpu" "$download" > "$tmp/repo"
        ;;
esac

# DNF 5 caches metadata keys separately and accepts old signatures from revoked subkeys.
refresh_dnf_keys() {
    gpg_tmp --quiet --import "$tmp/key.asc"
    if gpg_tmp --with-colons --list-keys "$fingerprint" | grep '^sub:r:' >/dev/null; then
        gpg_tmp --armor --export-filter 'drop-subkey=revoked -t' --export "$fingerprint" > "$tmp/key.asc"
    fi
    for cached in "$root"/var/cache/libdnf5/sweethome-*/pubring/"${fingerprint: -16}.pub"; do
        [[ $cached =~ /sweethome-[0-9a-f]{16}/pubring/ ]] || continue
        [[ -f $cached && ! -L $cached ]] || die "Check $cached before running setup."
        check_key "$cached"
        gpg_tmp --dearmor < "$tmp/key.asc" > "$tmp/dnf.gpg"
        install -m644 "$tmp/dnf.gpg" "$cached"
    done
}

install_repo() {
    for file in "${configs[@]}"; do
        [[ -f $file && $file != "$etc/$managed" ]] || continue
        active=$(sed '/^[[:space:]]*#/d' "$file")
        [[ $active != *"$download"* && $active != *"$pages"* ]] ||
            die "Sweethome is already listed in $file. Disable that entry before running setup."
    done

    command -v curl >/dev/null ||
        die "Setup needs curl to download the signing key. Install curl and run setup again."
    curl -fsSL --proto '=https' --proto-redir '=https' "$raw/sweethome.asc" -o "$tmp/key.asc" ||
        die "Could not download the signing key. Check your connection to $raw/sweethome.asc and try again."
    [[ $(sha256sum < "$tmp/key.asc") == "$digest  -" ]] ||
        die "The signing key did not match. Check the published fingerprint against $fingerprint."
    if command -v gpg >/dev/null; then check_key "$tmp/key.asc"; fi

    rpm_added=
    if [[ -z $root && ( $manager == dnf || $manager == zypper ) ]]; then
        rpm_key refresh || rpm_added=yes
        rpmkeys --import "$tmp/key.asc"
    fi
    if [[ $manager == dnf ]] && command -v gpg >/dev/null; then refresh_dnf_keys; fi
    if [[ -z $managed ]]; then mkdir "$state"; fi
    if [[ $rpm_added ]]; then touch "$state/rpm-added"; fi
    if [[ $manager == pacman ]]; then
        keyring=$etc/pacman.d/gnupg
        if ! pacman-key --gpgdir "$keyring" --finger "$fingerprint" >/dev/null 2>&1; then
            touch "$state/key-added"
        fi
        pacman-key --gpgdir "$keyring" --add "$tmp/key.asc"
        pacman-key --gpgdir "$keyring" --lsign-key "$fingerprint"
        if [[ -z $managed ]] && ! grep -Fxq "$include" "$pacconf"; then
            printf '%s\n' "$include" >> "$pacconf"
            touch "$state/include"
        fi
    fi
    install -m644 "$tmp/key.asc" "$state/key.asc"
    if [[ -z $managed ]]; then install -Dm644 "$tmp/repo" "$etc/$filename"; fi
    (cd "$etc" && sha256sum "$filename" sweethome/key.asc && echo "# $digest") > "$state/managed"
}

if [[ -n $managed && $managed != "$filename" ]]; then
    die "Sweethome already uses $etc/$managed. Run setup.sh --remove first."
elif [[ -z $managed && ( -e $etc/$filename || -L $etc/$filename ) ]]; then
    die "$etc/$filename is in use. Review it and move it aside before trying again."
elif [[ -n $managed ]] && grep -Fxq "# $digest" "$state/managed"; then
    echo "The sweethome repository is already set up for $manager."
else
    install_repo
    echo "Added the sweethome repository and its signing key for $manager."
fi

if (( ! ${#apps[@]} )); then echo "To install an app: sudo $install_cmd PACKAGE"; fi
if [[ -f $0 ]]; then
    printf 'To remove the repository: sudo bash %q --remove\n' "$0"
else
    echo "To remove the repository: curl -fsSL $raw/setup.sh | sudo bash -s -- --remove"
fi
if [[ $manager == apt-get && -z $root ]]; then
    apt-get -qq --no-list-cleanup -o "Dir::Etc::sourcelist=$etc/$filename" -o Dir::Etc::sourceparts=- update --error-on=any ||
        die "APT could not refresh sweethome. Check your connection and run sudo apt update before installing an app."
fi

if (( ${#apps[@]} )); then
    yes=-y
    case $manager in
        apt-get)
            install=(apt-get install)
            apt-get -qq update || :
            ;;
        dnf) install=(dnf --refresh install) ;;
        zypper)
            install=(zypper install)
            zypper --gpg-auto-import-keys refresh sweethome < /dev/null
            ;;
        pacman)
            install=(pacman -Syu)
            yes=--noconfirm
            ;;
    esac
    # stdin is this script when it comes from curl, so the questions go to the terminal.
    if { exec 3< /dev/tty; } 2>/dev/null; then
        "${install[@]}" "${apps[@]}" <&3 || failed=yes
    else
        "${install[@]}" "$yes" "${apps[@]}" < /dev/null || failed=yes
    fi
    [[ -z ${failed-} ]] || die "Sweethome is set up, but the install didn't finish. To try again: sudo $install_cmd ${apps[*]}"
fi
