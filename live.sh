#!/usr/bin/env bash
# Only run inside a disposable distribution container.
set -euo pipefail
[[ -f /.dockerenv && -f /feeds/inventory.json ]] || exit 1
work=$(mktemp -d)
cat > "$work/plan"
[[ -s $work/plan ]] || { echo "The inventory has no packages for this CPU." >&2; exit 1; }
raw=https://raw.githubusercontent.com/clover1417/glim-dictionary/main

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

    # An existing Glim installation must also update without running setup.
    curl -fsSL "$raw/glim.sources" > "$work/glim.sources"
    file=/etc/apt/sources.list.d/glim.sources
    sed 's|releases/latest/download|releases/download/v0.3.0|' "$work/glim.sources" > "$file"
    apt-get update --error-on=any
    install_packages glim-dictionary=0.3.0
    check_version glim-dictionary 0.3.0
    cp "$work/glim.sources" "$file"
    upgrade_packages glim-dictionary
    check_version glim-dictionary "$(awk '$1=="glim-dictionary" {print $2}' "$work/plan")"
    remove_packages glim-dictionary
elif command -v pacman >/dev/null; then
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

# Verify historical files against the signed checksums of their original tag.
key=/etc/sweethome/key.asc
gpg --batch --dearmor -o "$work/key.gpg" "$key"
if command -v rpm >/dev/null; then rpm --import "$key"; fi
names=() upgrades=() files=()
declare -A current prior
while read -r name version previous url file; do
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
        gpgv --keyring "$work/key.gpg" "$dir/SHA256SUMS.sig" "$dir/SHA256SUMS"
    fi
    curl -fsSL "$url/$file" -o "$dir/$file"
    (cd "$dir" && awk -v file="$file" '$2==file' SHA256SUMS | sha256sum --check --strict)
    if [[ $file == *.pkg.tar.zst ]]; then
        curl -fsSL "$url/$file.sig" -o "$dir/$file.sig"
        gpgv --keyring "$work/key.gpg" "$dir/$file.sig" "$dir/$file"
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
install_packages "${names[@]}"
for name in "${names[@]}"; do check_version "$name" "${current[$name]}"; done
glim-dictionary --help
if [[ -v current[lunar-media] ]]; then test -x /usr/bin/lunar; fi
remove_packages "${names[@]}"
bash /feeds/setup.sh --remove
