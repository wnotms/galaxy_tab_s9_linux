#!/usr/bin/env bash
set -euo pipefail
base="$HOME/Samsung/galaxy_tab_s9_linux/.work"
src="$base/build/linux-src-gts9wifi"
old="$base/build/linux-out"
out=${1:?pass an empty absolute WSL build directory}
test "${out:0:1}" = /
mkdir "$out"
sha256sum -c <<EOF
5a52e89cc89d7f12e7aae801b33b795ab2012b6828d50e197dd3959bd7a491ff  $old/.config
af4bbe0333ca07bf37b6100815961eaf035a7765bb475a92d148918b752a320c  $old/arch/arm64/boot/Image
EOF
cp "$old/.config" "$out/.config"
"$src/scripts/config" --file "$out/.config" -e USER_NS
export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR="$base/ccache" CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang")
make "${args[@]}" olddefconfig
"$src/scripts/diffconfig" "$old/.config" "$out/.config"
grep -qx CONFIG_USER_NS=y "$out/.config"
make "${args[@]}" -j10 Image modules >"$out/build.log" 2>&1 || { tail -25 "$out/build.log"; exit 1; }
cd "$out"
sha256sum arch/arm64/boot/Image .config
stat -c %s arch/arm64/boot/Image
cat include/config/kernel.release
awk 'NR==FNR {crc[$2]=$1; next} crc[$2] != $1 {print $2, $1, crc[$2]}' Module.symvers "$old/Module.symvers" > abi-changes.txt
wc -l abi-changes.txt
head abi-changes.txt
