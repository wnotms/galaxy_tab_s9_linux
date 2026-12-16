#!/usr/bin/env bash
# Stage 3 Linux 7.3.7-gts9wifi build:
# - Carries all Stage 1 & Stage 2 features (USER_NS, Docker nftables, built-in touch & S Pen,
#   SM5714 battery/USB-PD, SM5440 direct charger, PS5169, dual-role USB, DP Alt-Mode)
# - Adds full SM-X710 audio stack: QCOM_APR, QDSP6/AudioReach, SC8280XP machine driver
#   (with Linux 7.3.7 multi-codec MI2S format + BCLK PLL lock for 4x CS35L45),
#   CS35L45 I2C + WM_ADSP/CS_DSP speaker-protection DSP, LPASS VA Macro DMIC,
#   SM8550 LPASS LPI pinctrl, built-in GPIO_SHARED_PROXY, QCOM_PDR_HELPERS/MSG, QRTR_SMD
# - Preserves 7.3.7-gts9wifi ABI and original TF release signing certificate
set -euo pipefail

cd "$(dirname "$0")/.."
project="$HOME/Samsung/galaxy_tab_s9_linux"
base="$project/.work"
old="$base/build/linux-out"
src="$base/build/linux-src-r1"
# Incremental build on top of linux-out-r2 (finalized r2 artifacts are already archived in out/linux-7.3.7-r2)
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

# Patch sc8280xp.c for multi-codec MI2S (4x CS35L45) DAI format + BCLK PLL lock in Linux 7.3.7.
# Ensure tree has all Stage 1+2 patches/drivers cleanly if starting fresh.
if ! grep -q 'TYPEC_MUX_PS5169' "$src/drivers/usb/typec/mux/Kconfig" 2>/dev/null; then
    "$project/scripts/prepare-kernel.sh" "$src"
    for p in \
        tcpm-adopt-retained-source-ufp-role.patch \
        tcpm-use-retained-sink-data-role.patch \
        msm-dp-allow-unresolved-usbc-bridge.patch \
        msm-dp-associate-bridge-of-node.patch \
        msm-dp-defer-oob-hpd-until-resume.patch \
        match-samsung-sm8550-eusb2-phy-init.patch; do
        git -C "$src" apply "$pdir/$p"
    done
    install -m 0644 "$fdir/fts1ba90a.c" "$src/drivers/input/touchscreen/fts1ba90a.c"
    install -m 0644 "$fdir/wacom-wez01.c" "$src/drivers/input/touchscreen/wacom-wez01.c"
    install -m 0644 "$fdir/wacom_wez01.h" "$src/include/linux/wacom_wez01.h"
    install -m 0644 "$fdir/sm5714_battery.c" "$src/drivers/power/supply/sm5714_battery.c"
    install -m 0644 "$fdir/sm5440_direct.c" "$src/drivers/power/supply/sm5440_direct.c"
    install -m 0644 "$fdir/sm5714_usbpd.c" "$src/drivers/usb/typec/tcpm/sm5714_usbpd.c"
    install -m 0644 "$fdir/ps5169.c" "$src/drivers/usb/typec/mux/ps5169.c"
fi

python3 - "$src" <<'PYEOF'
from pathlib import Path
import sys

src = Path(sys.argv[1])
sc = src / "sound/soc/qcom/sc8280xp.c"
s = sc.read_text()

target = """\t\tif (data->priv->codec_dai_fmt) {
\t\t\tret = snd_soc_dai_set_fmt(codec_dai,
\t\t\t\t\t\t  data->priv->codec_dai_fmt);
\t\t\tif (ret && ret != -ENOTSUPP)
\t\t\t\treturn ret;
\t\t}"""

replacement = """\t\tif (data->priv->codec_dai_fmt) {
\t\t\tint i;

\t\t\tfor_each_rtd_codec_dais(rtd, i, codec_dai) {
\t\t\t\tret = snd_soc_dai_set_fmt(codec_dai,
\t\t\t\t\t\t\t  data->priv->codec_dai_fmt);
\t\t\t\tif (ret && ret != -ENOTSUPP)
\t\t\t\t\treturn ret;
\t\t\t\tif (!data->priv->codec_sysclk_set) {
\t\t\t\t\tret = snd_soc_dai_set_sysclk(codec_dai, 0,
\t\t\t\t\t\t\t\t     bclk_freq,
\t\t\t\t\t\t\t\t     SND_SOC_CLOCK_IN);
\t\t\t\t\tif (ret && ret != -ENOTSUPP)
\t\t\t\t\t\treturn ret;
\t\t\t\t}
\t\t\t}
\t\t}"""

if replacement not in s:
    assert s.count(target) == 1, "sc8280xp_snd_hw_params target mismatch"
    sc.write_text(s.replace(target, replacement, 1))
    print("Patched sc8280xp.c for multi-codec MI2S fmt + BCLK PLL lock")
else:
    print("sc8280xp.c already patched")
PYEOF

mkdir -p "$out"
if [ ! -f "$out/.config" ]; then
    cp /mnt/f/code/galaxy_tab_s9_linux/out/linux-7.3.7-r2/config "$out/.config"
fi
openssl x509 -inform DER -in "$old/certs/signing_key.x509" -out "$out/tf-release.pem"

cfg="$src/scripts/config"
"$cfg" --file "$out/.config" \
    --set-str SYSTEM_TRUSTED_KEYS tf-release.pem \
    -e SOUND \
    -e SND \
    -e SND_SOC \
    -e SND_SOC_TOPOLOGY \
    -e SOUNDWIRE \
    -e QCOM_APR \
    -e QCOM_SYSMON \
    -e QCOM_PDR_HELPERS \
    -e QCOM_PDR_MSG \
    -e QRTR_SMD \
    -e SND_SOC_QCOM \
    -e SND_SOC_QDSP6 \
    -e SND_SOC_SC8280XP \
    -e SND_SOC_CS35L45_I2C \
    -e SND_SOC_WM_ADSP \
    -e FW_CS_DSP \
    -e SND_SOC_LPASS_VA_MACRO \
    -e PINCTRL_LPASS_LPI \
    -e PINCTRL_SM8550_LPASS_LPI \
    -e GPIO_SHARED_PROXY

export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR="$base/ccache" CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang")

make "${args[@]}" olddefconfig
"$src/scripts/diffconfig" "$old/.config" "$out/.config" | tee "$out/config.diff"

for sym in \
    CONFIG_QCOM_APR=y \
    CONFIG_QCOM_PDR_HELPERS=y \
    CONFIG_SND_SOC_QCOM=y \
    CONFIG_SND_SOC_QDSP6=y \
    CONFIG_SND_SOC_SC8280XP=y \
    CONFIG_SND_SOC_CS35L45_I2C=y \
    CONFIG_SND_SOC_WM_ADSP=y \
    CONFIG_FW_CS_DSP=y \
    CONFIG_SND_SOC_LPASS_VA_MACRO=y \
    CONFIG_PINCTRL_LPASS_LPI=y \
    CONFIG_PINCTRL_SM8550_LPASS_LPI=y \
    CONFIG_GPIO_SHARED_PROXY=y; do
    grep -qx "$sym" "$out/.config" || { echo "MISSING $sym" >&2; exit 1; }
done

make "${args[@]}" -j10 Image qcom/sm8550-samsung-gts9wifi.dtb modules >"$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }

cmp "$old/certs/signing_key.x509" "$out/certs/x509_certificate_list"
test "$(cat "$out/include/config/kernel.release")" = "7.3.7-gts9wifi"

python3 -B android-handoff/check-modules.py "$out" | tee "$out/module-check.txt"

dest=out/linux-7.3.7-r3
mkdir -p "$dest"
cp "$out/arch/arm64/boot/Image" "$out/arch/arm64/boot/dts/qcom/sm8550-samsung-gts9wifi.dtb" \
   "$out/config.diff" "$out/module-check.txt" "$dest/"
cp "$out/.config" "$dest/config"
(cd "$dest" && sha256sum Image sm8550-samsung-gts9wifi.dtb config | tee SHA256SUMS)
stat -c '%s %n' "$dest/Image" "$dest/sm8550-samsung-gts9wifi.dtb"
