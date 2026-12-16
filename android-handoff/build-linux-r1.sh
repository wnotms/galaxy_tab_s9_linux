#!/usr/bin/env bash
# Stage 1 Linux 7.3.7-gts9wifi build:
# - Preserves 7.3.7-gts9wifi ABI and trusts the original TF release certificate
# - Enables USER_NS + full nftables/iptables-nft + container support for Docker
# - Builds FTS1BA90A touchscreen + Wacom WEZ01 S Pen (with palm rejection) in-tree
# Never exports signing keys to the Windows tree.
set -euo pipefail

cd "$(dirname "$0")/.."
project="$HOME/Samsung/galaxy_tab_s9_linux"
base="$project/.work"
old="$base/build/linux-out"
src="$base/build/linux-src-r1"
out=${1:-$base/build/linux-out-r1}
test "${out:0:1}" = /
test ! "$out" -ef "$old"

sha256sum -c <<EOF
5a52e89cc89d7f12e7aae801b33b795ab2012b6828d50e197dd3959bd7a491ff  $old/.config
1b8259ad603a4aee713823f69135131fc267a033b4ea240c1d8cc39f6fde3eb7  $old/certs/signing_key.x509
EOF

touchsrc="$HOME/Samsung/gts9wifi-fedora-linux/kernel/files"
sha256sum -c <<EOF
93ec9250a91f08e33b4d2ecb8f032a3061bb6a120f7f6626435694cc7ac09476  $touchsrc/fts1ba90a.c
d0d0cf547ee387384ba7e69d169981044b829317dc27f5316770e0e30efd6118  $touchsrc/wacom-wez01.c
8bce569cbb105e835a5e9282adbef9612abd97c4540e82a03648a953772caa13  $touchsrc/wacom_wez01.h
EOF

if [ ! -d "$src/.git" ] && [ ! -f "$src/.git" ]; then
    git -C "$base/linux-mainline" worktree add --detach "$src" c75c928bb4af01748aa107d9fb254e7ac79c49a9
fi

"$project/scripts/prepare-kernel.sh" "$src"

install -m 0644 "$touchsrc/fts1ba90a.c" "$src/drivers/input/touchscreen/fts1ba90a.c"
install -m 0644 "$touchsrc/wacom-wez01.c" "$src/drivers/input/touchscreen/wacom-wez01.c"
install -m 0644 "$touchsrc/wacom_wez01.h" "$src/include/linux/wacom_wez01.h"

python3 - "$src/drivers/input/touchscreen/Kconfig" "$src/drivers/input/touchscreen/Makefile" <<'PYEOF'
from pathlib import Path
import sys

kconfig = Path(sys.argv[1])
s = kconfig.read_text()
entry = """
config TOUCHSCREEN_FTS1BA90A
\ttristate "STMicroelectronics FTS1BA90A touchscreen"
\tdepends on OF && I2C

config TOUCHSCREEN_WACOM_WEZ01
\ttristate "Wacom WEZ01 S Pen digitizer"
\tdepends on OF && I2C
"""
if "TOUCHSCREEN_FTS1BA90A" not in s:
    i = s.rstrip().rfind("\nendif")
    kconfig.write_text(s[:i] + entry + s[i:])

makefile = Path(sys.argv[2])
m = makefile.read_text()
for line in (
    "obj-$(CONFIG_TOUCHSCREEN_FTS1BA90A)\t+= fts1ba90a.o\n",
    "obj-$(CONFIG_TOUCHSCREEN_WACOM_WEZ01)\t+= wacom-wez01.o\n",
):
    if line.split()[0] not in m:
        m += line
makefile.write_text(m)
PYEOF

rm -rf "$out"
mkdir -p "$out"
cp "$old/.config" "$out/.config"
openssl x509 -inform DER -in "$old/certs/signing_key.x509" -out "$out/tf-release.pem"

cfg="$src/scripts/config"
"$cfg" --file "$out/.config" \
    --set-str SYSTEM_TRUSTED_KEYS tf-release.pem \
    -e USER_NS \
    -e TOUCHSCREEN_FTS1BA90A \
    -e TOUCHSCREEN_WACOM_WEZ01 \
    -e NF_TABLES_IPV4 \
    -e NF_TABLES_IPV6 \
    -e NF_TABLES_INET \
    -e NF_TABLES_BRIDGE \
    -e NFT_COMPAT \
    -e NFT_CT \
    -e NFT_MASQ \
    -e NFT_NAT \
    -e NFT_REDIR \
    -e NFT_REJECT \
    -e NFT_REJECT_INET \
    -e NFT_REJECT_IPV4 \
    -e NFT_REJECT_IPV6 \
    -e NFT_LIMIT \
    -e NFT_LOG \
    -e NFT_FIB \
    -e NFT_FIB_IPV4 \
    -e NFT_FIB_IPV6 \
    -e NFT_FIB_INET \
    -e MACVLAN \
    -e POSIX_MQUEUE \
    -e NETFILTER_XT_MATCH_PHYSDEV

export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR="$base/ccache" CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang")

make "${args[@]}" olddefconfig
"$src/scripts/diffconfig" "$old/.config" "$out/.config" | tee "$out/config.diff"

for sym in \
    CONFIG_USER_NS=y \
    CONFIG_TOUCHSCREEN_FTS1BA90A=y \
    CONFIG_TOUCHSCREEN_WACOM_WEZ01=y \
    CONFIG_NF_TABLES_IPV4=y \
    CONFIG_NF_TABLES_IPV6=y \
    CONFIG_NF_TABLES_INET=y \
    CONFIG_NFT_COMPAT=y \
    CONFIG_NFT_CT=y \
    CONFIG_NFT_MASQ=y \
    CONFIG_NFT_NAT=y \
    CONFIG_MACVLAN=y \
    CONFIG_POSIX_MQUEUE=y; do
    grep -qx "$sym" "$out/.config" || { echo "MISSING $sym" >&2; exit 1; }
done

make "${args[@]}" -j10 Image modules >"$out/build.log" 2>&1 || { tail -40 "$out/build.log"; exit 1; }

cmp "$old/certs/signing_key.x509" "$out/certs/x509_certificate_list"
test "$(cat "$out/include/config/kernel.release")" = "7.3.7-gts9wifi"

python3 -B android-handoff/check-modules.py "$out" | tee "$out/module-check.txt"

dest=out/linux-7.3.7-r1
mkdir -p "$dest"
cp "$out/arch/arm64/boot/Image" "$out/config.diff" "$out/module-check.txt" "$dest/"
cp "$out/.config" "$dest/config"
(cd "$dest" && sha256sum Image config | tee SHA256SUMS)
stat -c '%s %n' "$dest/Image"
