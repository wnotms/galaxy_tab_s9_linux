#!/usr/bin/env bash
# Stage 2 Linux 7.3.7-gts9wifi build:
# - Carries all Stage 1 features (USER_NS, Docker nftables, built-in touch + S Pen)
# - Adds SM5714 battery/charger/fuel-gauge, SM5440 direct charger (safe default off),
#   SM5714 USB-PD/TCPM dual-role, Parade PS5169 Type-C redriver, GPIO SBU mux,
#   PMK8550 ADC5 Gen3, Type-C DP Alt-Mode, and Samsung eUSB2 PHY init timing
# - Updates board DTB to enable dual-role USB (&usb_1 OTG) and deferred-HPD &mdss_dp0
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
pdir="$HOME/Samsung/gts9wifi-fedora-linux/kernel/patches"
sha256sum -c <<EOF
93ec9250a91f08e33b4d2ecb8f032a3061bb6a120f7f6626435694cc7ac09476  $fdir/fts1ba90a.c
d0d0cf547ee387384ba7e69d169981044b829317dc27f5316770e0e30efd6118  $fdir/wacom-wez01.c
8bce569cbb105e835a5e9282adbef9612abd97c4540e82a03648a953772caa13  $fdir/wacom_wez01.h
5524318027f538a436dade984a5a68c641390424c76d1a362566a59a6b696bef  $fdir/sm5714_battery.c
278d44ccc66044acf8f3376aa8d34f65ec8bcae02e1c9d1ce18c0738515f25e0  $fdir/sm5440_direct.c
9f350bc62e004f251929f18d1427e4accf26da434f67be3aa5a884f49fc657db  $fdir/sm5714_usbpd.c
be127eff580e0857a23f67aecff2651b0ce1ed39a93d74ed132ba8006058d758  $fdir/ps5169.c
EOF

if [ ! -d "$src/.git" ] && [ ! -f "$src/.git" ]; then
    git -C "$base/linux-mainline" worktree add --detach "$src" c75c928bb4af01748aa107d9fb254e7ac79c49a9
fi

"$project/scripts/prepare-kernel.sh" "$src"

# Apply Stage 2 upstream-adjacent patches (TCPM dual-role retention, MSM DP, eUSB2 PHY)
for p in \
    tcpm-adopt-retained-source-ufp-role.patch \
    tcpm-use-retained-sink-data-role.patch \
    msm-dp-allow-unresolved-usbc-bridge.patch \
    msm-dp-associate-bridge-of-node.patch \
    msm-dp-defer-oob-hpd-until-resume.patch \
    match-samsung-sm8550-eusb2-phy-init.patch; do
    echo "applying $p"
    git -C "$src" apply "$pdir/$p"
done

# Stage 1 drivers (touch + S Pen)
install -m 0644 "$fdir/fts1ba90a.c" "$src/drivers/input/touchscreen/fts1ba90a.c"
install -m 0644 "$fdir/wacom-wez01.c" "$src/drivers/input/touchscreen/wacom-wez01.c"
install -m 0644 "$fdir/wacom_wez01.h" "$src/include/linux/wacom_wez01.h"

# Stage 2 drivers (battery/charger, direct charger, USB-PD/TCPM, PS5169 redriver)
install -m 0644 "$fdir/sm5714_battery.c" "$src/drivers/power/supply/sm5714_battery.c"
install -m 0644 "$fdir/sm5440_direct.c" "$src/drivers/power/supply/sm5440_direct.c"
install -m 0644 "$fdir/sm5714_usbpd.c" "$src/drivers/usb/typec/tcpm/sm5714_usbpd.c"
install -m 0644 "$fdir/ps5169.c" "$src/drivers/usb/typec/mux/ps5169.c"

python3 - "$src" <<'PYEOF'
from pathlib import Path
import sys

src = Path(sys.argv[1])

def insert_before_last(path, marker, text):
    s = path.read_text()
    if text.strip().splitlines()[0] in s:
        return
    i = s.rstrip().rfind(marker)
    assert i >= 0, f"marker {marker!r} not found in {path}"
    path.write_text(s[:i] + text + s[i:])

def append_lines(path, lines):
    s = path.read_text()
    for line in lines:
        if line.split()[0] not in s:
            s += line + "\n"
    path.write_text(s)

# Touchscreen + Wacom
insert_before_last(src / "drivers/input/touchscreen/Kconfig", "\nendif", """
config TOUCHSCREEN_FTS1BA90A
\ttristate "STMicroelectronics FTS1BA90A touchscreen"
\tdepends on OF && I2C

config TOUCHSCREEN_WACOM_WEZ01
\ttristate "Wacom WEZ01 S Pen digitizer"
\tdepends on OF && I2C
""")
append_lines(src / "drivers/input/touchscreen/Makefile", [
    "obj-$(CONFIG_TOUCHSCREEN_FTS1BA90A)\t+= fts1ba90a.o",
    "obj-$(CONFIG_TOUCHSCREEN_WACOM_WEZ01)\t+= wacom-wez01.o",
])

# SM5714 battery + SM5440 direct charger
insert_before_last(src / "drivers/power/supply/Kconfig", "\nendif # POWER_SUPPLY", """
config BATTERY_SM5714
\ttristate "Silicon Mitus SM5714 charger and fuel gauge"
\tdepends on I2C
\tdepends on IIO

config CHARGER_SM5440_DIRECT
\ttristate "Silicon Mitus SM5440 direct charger for Samsung SM-X710"
\tdepends on I2C
\tdepends on BATTERY_SM5714
""")
append_lines(src / "drivers/power/supply/Makefile", [
    "obj-$(CONFIG_BATTERY_SM5714)\t\t+= sm5714_battery.o",
    "obj-$(CONFIG_CHARGER_SM5440_DIRECT)\t+= sm5440_direct.o",
])

# SM5714 USB-PD TCPM
insert_before_last(src / "drivers/usb/typec/tcpm/Kconfig", "\nendif # TYPEC_TCPM", """
config TYPEC_SM5714
\ttristate "Silicon Mitus SM5714 USB Type-C and PD controller"
\tdepends on I2C
\tdepends on TYPEC_TCPM
\tdepends on BATTERY_SM5714
""")
append_lines(src / "drivers/usb/typec/tcpm/Makefile", [
    "obj-$(CONFIG_TYPEC_SM5714)\t\t+= sm5714_usbpd.o",
])

# Parade PS5169 Type-C redriver
mux_kconfig = src / "drivers/usb/typec/mux/Kconfig"
s = mux_kconfig.read_text()
if "TYPEC_MUX_PS5169" not in s:
    mux_kconfig.write_text(s + """
config TYPEC_MUX_PS5169
\ttristate "Parade PS5169 Type-C redriver"
\tdepends on I2C
\tdepends on TYPEC
\tdepends on USB_ROLE_SWITCH
""")
append_lines(src / "drivers/usb/typec/mux/Makefile", [
    "obj-$(CONFIG_TYPEC_MUX_PS5169)\t\t+= ps5169.o",
])

# Update board DTS: unlock &usb_1 dual-role (remove forced peripheral) and enable &mdss_dp0
dts = src / "arch/arm64/boot/dts/qcom/sm8550-samsung-gts9wifi.dts"
t = dts.read_text()
old_usb = '\tdr_mode = "peripheral";\n\tstatus = "okay";'
new_usb = '\tstatus = "okay";'
assert t.count(old_usb) == 1, "Expected exactly one &usb_1 dr_mode = peripheral"
t = t.replace(old_usb, new_usb, 1)

old_dp = """&mdss_dp0 {
\t/*
\t * Disabled: on mainline the DisplayPort controller is one of the
\t * components the msm DRM master waits for, and here it never finishes
\t * probing, so no DRM card, framebuffer or console is created.  The DP
\t * comes back when DP support is ported; Type-C/USB host mode is
\t * unaffected either way.
\t */
\tstatus = "disabled";
};"""
new_dp = """&mdss_dp0 {
\tqcom,defer-hpd-until-first-resume;
\tstatus = "okay";
};"""
assert t.count(old_dp) == 1, "Expected exact &mdss_dp0 block"
t = t.replace(old_dp, new_dp, 1)
dts.write_text(t)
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
    -e NETFILTER_XT_MATCH_PHYSDEV \
    -e QCOM_SPMI_ADC5_GEN3 \
    -e BATTERY_SM5714 \
    -e CHARGER_SM5440_DIRECT \
    -e TYPEC_SM5714 \
    -e TYPEC_MUX_PS5169 \
    -e TYPEC_MUX_GPIO_SBU \
    -e TYPEC_DP_ALTMODE \
    -e DRM_AUX_HPD_BRIDGE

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
    CONFIG_QCOM_SPMI_ADC5_GEN3=y \
    CONFIG_BATTERY_SM5714=y \
    CONFIG_CHARGER_SM5440_DIRECT=y \
    CONFIG_TYPEC_SM5714=y \
    CONFIG_TYPEC_MUX_PS5169=y \
    CONFIG_TYPEC_MUX_GPIO_SBU=y \
    CONFIG_TYPEC_DP_ALTMODE=y \
    CONFIG_DRM_AUX_HPD_BRIDGE=y; do
    grep -qx "$sym" "$out/.config" || { echo "MISSING $sym" >&2; exit 1; }
done

make "${args[@]}" -j10 Image qcom/sm8550-samsung-gts9wifi.dtb modules >"$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }

cmp "$old/certs/signing_key.x509" "$out/certs/x509_certificate_list"
test "$(cat "$out/include/config/kernel.release")" = "7.3.7-gts9wifi"

python3 -B android-handoff/check-modules.py "$out" | tee "$out/module-check.txt"

dest=out/linux-7.3.7-r2
mkdir -p "$dest"
cp "$out/arch/arm64/boot/Image" "$out/arch/arm64/boot/dts/qcom/sm8550-samsung-gts9wifi.dtb" \
   "$out/config.diff" "$out/module-check.txt" "$dest/"
cp "$out/.config" "$dest/config"
(cd "$dest" && sha256sum Image sm8550-samsung-gts9wifi.dtb config | tee SHA256SUMS)
stat -c '%s %n' "$dest/Image" "$dest/sm8550-samsung-gts9wifi.dtb"
