#!/usr/bin/env bash
# Stage 4 Linux 7.3.7-gts9wifi build:
# - Carries all Stage 1-3 features (Docker nftables, built-in touch + S Pen, SM5714/SM5440/PS5169,
#   dual-role USB & DP Alt-Mode, QDSP6/AudioReach + 4x CS35L45 speakers + VA DMIC)
# - Applies full audited driver safety hardening via android-handoff/harden-drivers.py:
#   * SM5714: JEITA cold+hot protection, fail-safe temp, float voltage ceiling, u32 underflow fix,
#     native charge limit protection, dual-charger lock arbitration, safe .shutdown
#   * SM5440: signed temp/error separation, 8C cold cutoff, charge-limit & VBUS OVP guards, .shutdown
#   * SM5714 USB-PD: IRQ AB-BA deadlock fix, TX bounds check, locking, safe remove/.shutdown
#   * PS5169, Wacom WEZ01 (timer_delete_sync + spinlock), FTS1BA90A, HI1337, DW9808, POGO, sec-log
# - Adds Qualcomm Iris VPU 3.0 hardware video decoder (VIDEO_QCOM_IRIS, SM_VIDEOCC_8550)
# - Adds Rear 13MP + Front 12MP HI1337 cameras + DW9808 VCM + CAMSS + CCI (SM_CAMCC_8550)
# - Preserves 7.3.7-gts9wifi ABI and original TF release signing certificate
set -euo pipefail

cd "$(dirname "$0")/.."
project="$HOME/Samsung/galaxy_tab_s9_linux"
base="$project/.work"
old="$base/build/linux-out"
src="$base/build/linux-src-r1"
out=${1:-$base/build/linux-out-r2}
test "${out:0:1}" = /
test ! "$out" -ef "$old"

sha256sum -c <<EOF
5a52e89cc89d7f12e7aae801b33b795ab2012b6828d50e197dd3959bd7a491ff  $old/.config
1b8259ad603a4aee713823f69135131fc267a033b4ea240c1d8cc39f6fde3eb7  $old/certs/signing_key.x509
EOF

fdir="$HOME/Samsung/gts9wifi-fedora-linux/kernel/files"
pogo_orig="$project/kernel/drivers/keyboard-samsung-pogo.c"
seclog_orig="$project/kernel/drivers/samsung-gts9wifi-sec-log.c"
sha256sum -c <<EOF
5524318027f538a436dade984a5a68c641390424c76d1a362566a59a6b696bef  $fdir/sm5714_battery.c
278d44ccc66044acf8f3376aa8d34f65ec8bcae02e1c9d1ce18c0738515f25e0  $fdir/sm5440_direct.c
9f350bc62e004f251929f18d1427e4accf26da434f67be3aa5a884f49fc657db  $fdir/sm5714_usbpd.c
be127eff580e0857a23f67aecff2651b0ce1ed39a93d74ed132ba8006058d758  $fdir/ps5169.c
93ec9250a91f08e33b4d2ecb8f032a3061bb6a120f7f6626435694cc7ac09476  $fdir/fts1ba90a.c
d0d0cf547ee387384ba7e69d169981044b829317dc27f5316770e0e30efd6118  $fdir/wacom-wez01.c
142fbc762d900606709ea42939f48734ac5035bb7d09ce34e8cfdf8728059b78  $fdir/hi1337_gts9u.c
558bcdb90b9f95f41c49df31a0164fbeb62d056d3f3f15047d5a471241a0b8ea  $fdir/hi1337_gts9u_tables.h
74753bd26e0e89318cd4f6b8b77ad283c5b9685052852c1a6ff1cf21948183e5  $fdir/dw9808_vcm.c
eff8ca0667b3f1dbccee2a8e253ae6dc7022e01db904122d112bb54a92a7c49c  $pogo_orig
f2e436b0ae148a0da921eff050450b0c68a84525ffc8911a9d2ece95bbe7264d  $seclog_orig
EOF

# Always re-install pristine driver sources before applying Stage 4 hardening cleanly
install -m 0644 "$fdir/sm5714_battery.c" "$src/drivers/power/supply/sm5714_battery.c"
install -m 0644 "$fdir/sm5440_direct.c" "$src/drivers/power/supply/sm5440_direct.c"
install -m 0644 "$fdir/sm5714_usbpd.c" "$src/drivers/usb/typec/tcpm/sm5714_usbpd.c"
install -m 0644 "$fdir/ps5169.c" "$src/drivers/usb/typec/mux/ps5169.c"
install -m 0644 "$fdir/fts1ba90a.c" "$src/drivers/input/touchscreen/fts1ba90a.c"
install -m 0644 "$fdir/wacom-wez01.c" "$src/drivers/input/touchscreen/wacom-wez01.c"
install -m 0644 "$fdir/hi1337_gts9u.c" "$src/drivers/media/i2c/hi1337_gts9u.c"
install -m 0644 "$fdir/hi1337_gts9u_tables.h" "$src/drivers/media/i2c/hi1337_gts9u_tables.h"
install -m 0644 "$fdir/dw9808_vcm.c" "$src/drivers/media/i2c/dw9808_vcm.c"
install -m 0644 "$pogo_orig" "$src/drivers/input/keyboard/keyboard-samsung-pogo.c"
install -m 0644 "$seclog_orig" "$src/drivers/soc/qcom/samsung-gts9wifi-sec-log.c"

python3 - "$src" <<'PYEOF'
from pathlib import Path
import sys

src = Path(sys.argv[1])

# Wire HI1337 + DW9808 in drivers/media/i2c/{Kconfig,Makefile}
kc = src / "drivers/media/i2c/Kconfig"
s = kc.read_text()
if "VIDEO_HI1337_GTS9U" not in s:
    marker = "\nendif # VIDEO_DEV"
    i = s.rstrip().rfind(marker)
    assert i >= 0
    s = s[:i] + """
config VIDEO_HI1337_GTS9U
\ttristate "Hynix HI1337 camera sensor driver (shared S9/S9 Ultra)"
\tdepends on I2C && VIDEO_DEV
\tdepends on MEDIA_CONTROLLER
\tdepends on OF

config VIDEO_DW9808_VCM
\ttristate "DW9808 lens voice coil support"
\tdepends on I2C && VIDEO_DEV
\tdepends on MEDIA_CONTROLLER
""" + s[i:]
    kc.write_text(s)

mk = src / "drivers/media/i2c/Makefile"
m = mk.read_text()
for line in (
    "obj-$(CONFIG_VIDEO_HI1337_GTS9U)\t+= hi1337_gts9u.o\n",
    "obj-$(CONFIG_VIDEO_DW9808_VCM)\t\t+= dw9808_vcm.o\n",
):
    if line.split()[0] not in m:
        m += line
mk.write_text(m)
PYEOF

python3 -B android-handoff/harden-drivers.py "$src"

mkdir -p "$out"
if [ ! -f "$out/.config" ]; then
    cp /mnt/f/code/galaxy_tab_s9_linux/out/linux-7.3.7-r3/config "$out/.config"
fi
openssl x509 -inform DER -in "$old/certs/signing_key.x509" -out "$out/tf-release.pem"

cfg="$src/scripts/config"
"$cfg" --file "$out/.config" \
    --set-str SYSTEM_TRUSTED_KEYS tf-release.pem \
    -e SM_VIDEOCC_8550 \
    -e SM_CAMCC_8550 \
    -e I2C_QCOM_CCI \
    -e VIDEO_QCOM_IRIS \
    -e VIDEO_QCOM_CAMSS \
    -e VIDEO_HI1337_GTS9U \
    -e VIDEO_DW9808_VCM

export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR="$base/ccache" CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang")

make "${args[@]}" olddefconfig
"$src/scripts/diffconfig" "$old/.config" "$out/.config" | tee "$out/config.diff"

for sym in \
    CONFIG_SM_VIDEOCC_8550=y \
    CONFIG_SM_CAMCC_8550=y \
    CONFIG_I2C_QCOM_CCI=y \
    CONFIG_VIDEO_QCOM_IRIS=y \
    CONFIG_VIDEO_QCOM_CAMSS=y \
    CONFIG_VIDEO_HI1337_GTS9U=y \
    CONFIG_VIDEO_DW9808_VCM=y; do
    grep -qx "$sym" "$out/.config" || { echo "MISSING $sym" >&2; exit 1; }
done

make "${args[@]}" -j10 Image qcom/sm8550-samsung-gts9wifi.dtb modules >"$out/build.log" 2>&1 || { tail -80 "$out/build.log"; exit 1; }

# Check for compiler warnings in any of our hardened out-of-tree drivers
if grep -E "(sm5714_battery|sm5440_direct|sm5714_usbpd|ps5169|wacom-wez01|fts1ba90a|hi1337_gts9u|dw9808_vcm|keyboard-samsung-pogo|samsung-gts9wifi-sec-log).*warning:" "$out/build.log"; then
    echo "WARNING: compiler warnings detected in hardened drivers!" >&2
    exit 1
fi
echo "Zero compiler warnings in all hardened drivers: PASS"

cmp "$old/certs/signing_key.x509" "$out/certs/x509_certificate_list"
test "$(cat "$out/include/config/kernel.release")" = "7.3.7-gts9wifi"

python3 -B android-handoff/check-modules.py "$out" | tee "$out/module-check.txt"

dest=out/linux-7.3.7-r4
mkdir -p "$dest"
cp "$out/arch/arm64/boot/Image" "$out/arch/arm64/boot/dts/qcom/sm8550-samsung-gts9wifi.dtb" \
   "$out/config.diff" "$out/module-check.txt" "$dest/"
cp "$out/.config" "$dest/config"
(cd "$dest" && sha256sum Image sm8550-samsung-gts9wifi.dtb config | tee SHA256SUMS)
stat -c '%s %n' "$dest/Image" "$dest/sm8550-samsung-gts9wifi.dtb"
