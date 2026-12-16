#!/usr/bin/env bash
# Compile an external module for the exact kernel shipped in the dual menu.
set -eu
cd "$(dirname "$0")/.."
kernel="$HOME/Samsung/galaxy_tab_s9_linux/.work/build/linux-out"
src="$HOME/Samsung/gts9wifi-fedora-linux/kernel/files"
test "$(cat "$kernel/include/config/kernel.release")" = 7.3.7-gts9wifi
sha256sum -c <<EOF
af4bbe0333ca07bf37b6100815961eaf035a7765bb475a92d148918b752a320c  $kernel/arch/arm64/boot/Image
5a52e89cc89d7f12e7aae801b33b795ab2012b6828d50e197dd3959bd7a491ff  $kernel/.config
93ec9250a91f08e33b4d2ecb8f032a3061bb6a120f7f6626435694cc7ac09476  $src/fts1ba90a.c
EOF
work="$PWD/out/touch-7.3.7/build"
mkdir -p "$work/include/linux"
cp "$src/fts1ba90a.c" "$work/"
cp "$src/wacom_wez01.h" "$work/include/linux/"
printf '%s\n' 'obj-m := fts1ba90a.o' 'ccflags-y += -I$(src)/include' > "$work/Makefile"
make -C "$kernel" M="$work" ARCH=arm64 LLVM=-21 modules
test -z "$(modinfo -F depends "$work/fts1ba90a.ko")"
mkdir -p out/touch-7.3.7
llvm-strip-21 --strip-debug "$work/fts1ba90a.ko" -o out/touch-7.3.7/fts1ba90a.ko
cd out/touch-7.3.7
modinfo fts1ba90a.ko
sha256sum fts1ba90a.ko | tee SHA256SUMS
