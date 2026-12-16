#!/usr/bin/env bash
# Pair the new kernel with the existing TF drivers and a signed touch module.
# Never export signing keys to the Windows tree.
set -euo pipefail
cd "$(dirname "$0")/.."
base="$HOME/Samsung/galaxy_tab_s9_linux/.work"
old="$base/build/linux-out"
src="$base/build/linux-src-gts9wifi"
out=${1:?pass the WSL output directory from build-userns.sh}
test "${out:0:1}" = /
test ! "$out" -ef "$old"
grep -qx CONFIG_USER_NS=y "$out/.config"
sha256sum -c <<EOF
1b8259ad603a4aee713823f69135131fc267a033b4ea240c1d8cc39f6fde3eb7  $old/certs/signing_key.x509
EOF
openssl x509 -inform DER -in "$old/certs/signing_key.x509" -out "$out/tf-release.pem"
"$src/scripts/config" --file "$out/.config" --set-str SYSTEM_TRUSTED_KEYS tf-release.pem
export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR="$base/ccache" CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang")
make "${args[@]}" olddefconfig
make "${args[@]}" -j10 Image modules >"$out/trust.log" 2>&1 || { tail -25 "$out/trust.log"; exit 1; }
cmp "$old/certs/signing_key.x509" "$out/certs/x509_certificate_list"
"$src/scripts/diffconfig" "$old/.config" "$out/.config" | tee "$out/config.diff"
test "$(wc -l < "$out/config.diff")" = 2
grep -qx 'CONFIG_SYSTEM_TRUSTED_KEYS="tf-release.pem"' "$out/.config"
grep -qx CONFIG_USER_NS=y "$out/.config"
touchsrc="$HOME/Samsung/gts9wifi-fedora-linux/kernel/files"
sha256sum -c <<EOF
93ec9250a91f08e33b4d2ecb8f032a3061bb6a120f7f6626435694cc7ac09476  $touchsrc/fts1ba90a.c
8bce569cbb105e835a5e9282adbef9612abd97c4540e82a03648a953772caa13  $touchsrc/wacom_wez01.h
EOF
work="$out/touch"
mkdir -p "$work/include/linux"
cp "$touchsrc/fts1ba90a.c" "$work/"
cp "$touchsrc/wacom_wez01.h" "$work/include/linux/"
printf '%s\n' 'obj-m := fts1ba90a.o' 'ccflags-y += -I$(src)/include' > "$work/Makefile"
make -C "$out" M="$work" ARCH=arm64 LLVM=1 LOCALVERSION="" modules
ko="$out/fts1ba90a.ko"
llvm-strip-21 --strip-debug "$work/fts1ba90a.ko" -o "$ko"
"$out/scripts/sign-file" sha3-256 "$out/certs/signing_key.pem" "$out/certs/signing_key.x509" "$ko"
test "$(modinfo -F sig_hashalgo "$ko")" = sha3-256
test -z "$(modinfo -F depends "$ko")"
python3 -B android-handoff/check-modules.py "$out" "$ko" | tee "$out/module-check.txt"
dest=out/userns-7.3.7
mkdir -p "$dest"
cp "$out/arch/arm64/boot/Image" "$ko" "$out/config.diff" "$out/module-check.txt" "$dest/"
cp "$out/.config" "$dest/config"
cd "$dest"
sha256sum Image fts1ba90a.ko config | tee SHA256SUMS
