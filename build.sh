#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
target=${1:-all}
usage() {
    echo "Usage: ./build.sh [doctor|all|kernel|boot|check]"
    echo "doctor only inspects inputs. all (default) builds R4 and the compressed boot image."
}
case $target in
    -h|--help) usage; exit 0 ;;
    all|kernel|boot|check|doctor) ;;
    *) usage >&2; exit 2 ;;
esac
[[ $# -le 1 ]] || { usage >&2; exit 2; }
source_img=${GTS9_BOOT:-.local-inputs/boot.img}
if [[ -z ${GTS9_BOOT:-} && ! -f $source_img ]]; then
    source_img=SM-X710-X710ZCU5CYH4-20261214/boot.img
fi
dtb=${GTS9_DTB:-.local-inputs/x710-live.dtb}
bb=.local-inputs/busybox
dest=out/release
python3 -B scripts/preflight.py "$target" "$source_img" "$dtb" "$bb"
if [[ $target == doctor ]]; then exit 0; fi
mkdir -p out
exec 9>out/.gts9.lock
flock -n 9 || { echo "Another build is active" >&2; exit 1; }
if [[ $target != kernel && ! -f $bb ]]; then
    mkdir -p .local-inputs
    stage=$(mktemp -d .local-inputs/busybox.XXXXXX)
    pkg=busybox-static_1.36.1-6ubuntu3.1_arm64.deb
    curl -fLsS --proto '=https' --retry 2 -o "$stage/$pkg" "https://ports.ubuntu.com/ubuntu-ports/pool/main/b/busybox/$pkg"
    echo "d96535e0402c011e0ee43449799df2f4504d44b842e4f2b3a6cbc845508eaafc  $stage/$pkg" | sha256sum -c -
    dpkg-deb -x "$stage/$pkg" "$stage/root"
    busybox=$(find "$stage/root" -type f -name busybox -print -quit)
    echo "52151e7f322f926b64049cdaa1410dc3ea6485525e0624b05813791c219ae933  $busybox" | sha256sum -c -
    mv "$busybox" "$bb"
fi
if [[ $target == all || $target == kernel ]]; then
    bash kernel/build.sh
    if [[ $target == kernel ]]; then exit 0; fi
fi
args=(--linux-r4-lp --source "$source_img" --tools tools --dtb "$dtb" --busybox "$bb")
if [[ $target == check ]]; then
    args+=(--check "$dest/boot.img")
else
    args+=(--output "$dest")
fi
python3 -B bootloader/build.py "${args[@]}"
(cd "$dest" && sha256sum -c SHA256SUMS)
echo "Verified: $dest/boot.img"
