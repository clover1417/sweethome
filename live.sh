#!/usr/bin/env bash
# Only run inside a disposable distribution container.
set -euo pipefail
[[ -f /.dockerenv && -f /feeds/inventory.json ]] || exit 1
work=$(mktemp -d)
cat > "$work/plan"
[[ -s $work/plan ]] || { echo "The inventory has no packages for this CPU." >&2; exit 1; }
check_version() {
    local found
    found=$(installed "$1")
    echo "$1: installed $found, expected $2"
    [[ $found == "$2" ]]
}

if command -v apt-get >/dev/null; then
    apt-get update
    apt-get install -y ca-certificates curl gnupg
    install_packages() { apt-get install -y "$@"; }
    installed() { dpkg-query -W -f='${Version}' "$1"; }
    upgrade_packages() { apt-get update --error-on=any && apt-get install -y --only-upgrade "$@"; }
    remove_packages() { apt-get purge -y "$@"; }
elif command -v pacman >/dev/null; then
    # Containers often block pacman's download sandbox.
    sed -i '/^\[options\]/a DisableSandbox' /etc/pacman.conf
    pacman-key --init
    pacman-key --populate
    pacman -Syu --noconfirm --needed curl gnupg
    install_packages() { pacman -Syu --noconfirm "$@"; }
    install_previous() { pacman -U --noconfirm "$@"; }
    installed() { pacman -Q "$1" | cut -d' ' -f2; }
    upgrade_packages() { pacman -Syu --noconfirm; }
    remove_packages() { pacman -R --noconfirm "$@"; }
else
    installed() { rpm -q --qf '%{VERSION}-%{RELEASE}' "$1"; }
    if command -v zypper >/dev/null; then
        zypper -n install curl gpg2
        install_packages() { zypper -n --gpg-auto-import-keys refresh && zypper -n install "$@"; }
        upgrade_packages() { zypper -n refresh && zypper -n update "$@"; }
        remove_packages() { zypper -n remove "$@"; }
    else
        dnf install -y gnupg2
        command -v curl >/dev/null || dnf install -y curl
        install_packages() { dnf --refresh install -y "$@"; }
        upgrade_packages() { dnf --refresh upgrade -y "$@"; }
        remove_packages() { dnf remove -y "$@"; }
    fi
fi
bash /feeds/setup.sh
bash /feeds/setup.sh

# The inventory pins the checksums of old releases, including retired signatures.
gpg --batch --dearmor -o "$work/key.gpg" /feeds/sweethome.asc
names=() upgrades=() files=()
declare -A current prior
while read -r name version previous url file digest; do
    names+=("$name")
    current[$name]=$version
    if [[ $previous == - ]]; then
        echo "$name: first release, checking a clean install only."
        continue
    fi
    prior[$name]=$previous
    upgrades+=("$name")
    dir=$work/${url##*/}
    if [[ ! -d $dir ]]; then
        mkdir "$dir"
        for sums in SHA256SUMS SHA256SUMS.sig; do
            curl -fsSL "$url/$sums" -o "$dir/$sums"
        done
        echo "$digest  $dir/SHA256SUMS" | sha256sum --check --strict
        gpgv --status-fd 1 --keyring "$work/key.gpg" "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS" > "$dir/status"
    fi
    curl -fsSL "$url/$file" -o "$dir/$file"
    (cd "$dir" && awk -v file="$file" '$2==file' SHA256SUMS | sha256sum --check --strict)
    # Only the pinned upgrade fixtures can have retired signatures.
    if [[ $file == *.rpm ]] && command -v zypper >/dev/null && grep -Fq '[GNUPG:] REVKEYSIG ' "$dir/status"; then
        rpm --delsign "$dir/$file"
        install_previous() { zypper -n install --allow-unsigned-rpm "$@"; }
    elif [[ $file == *.pkg.tar.zst ]]; then
        curl -fsSL "$url/$file.sig" -o "$dir/$file.sig"
        (cd "$dir" && awk -v file="$file.sig" '$2==file' SHA256SUMS | sha256sum --check --strict)
        gpgv --status-fd 1 --keyring "$work/key.gpg" "$dir/$file.sig" "$dir/$file" > "$work/status"
        if grep -Eq '^\[GNUPG:\] (EXPKEYSIG|REVKEYSIG) ' "$work/status"; then
            mv "$dir/$file.sig" "$dir/$file.historical"
        fi
    fi
    files+=("$dir/$file")
done < "$work/plan"

if (( ${#upgrades[@]} )); then
    if declare -F install_previous >/dev/null; then
        install_previous "${files[@]}"
    else
        install_packages "${files[@]}"
    fi
    for name in "${upgrades[@]}"; do check_version "$name" "${prior[$name]}"; done
    upgrade_packages "${upgrades[@]}"
    for name in "${upgrades[@]}"; do check_version "$name" "${current[$name]}"; done
    remove_packages "${upgrades[@]}"
fi
# This is the one line from the README. curl feeds the script through stdin there too.
bash -s -- "${names[@]}" < /feeds/setup.sh
for name in "${names[@]}"; do check_version "$name" "${current[$name]}"; done
if [[ -v current[glim-dict] ]]; then glim-dict --help; fi
if [[ -v current[lunar-media] ]]; then test -x /usr/bin/lunar; fi
if [[ -v current[resa] ]] && command -v apt-get >/dev/null; then resa --version | grep -Fx "Resa ${current[resa]}"; fi
remove_packages "${names[@]}"
bash /feeds/setup.sh --remove
