#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
root=$PWD
rev=c75c928bb4af01748aa107d9fb254e7ac79c49a9
cache=${GTS9_CACHE:-$HOME/.cache/gts9}
[[ $cache = /* && $cache != *[[:space:]]* ]] || { echo "Use an absolute Linux cache path without spaces" >&2; exit 1; }
fingerprint=$(find kernel -type f ! -name build.sh ! -name GPL-2.0 ! -path "kernel/configs/*" -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16)
base=$cache/$fingerprint
src=$base/build/linux-src-r1
out=$base/build/linux-out-r2
mkdir -p "$base/build"
exec 8>"$cache/kernel.lock"
flock 8
if [[ ! -d $src ]]; then
    repo=${LINUX_GIT:-$HOME/Samsung/galaxy_tab_s9_linux/.work/linux-mainline}
    if [[ ! -d $repo ]]; then
        [[ -z ${LINUX_GIT:-} ]] || { echo "Missing LINUX_GIT=$repo" >&2; exit 1; }
        repo=$cache/linux.git
        if [[ ! -d $repo ]]; then git init --bare "$repo"; fi
        if ! git -C "$repo" cat-file -e "$rev^{commit}" 2>/dev/null; then
            git -C "$repo" fetch --depth 1 https://github.com/gregkh/linux.git refs/tags/v7.3.7:refs/tags/v7.3.7
        fi
    fi
    git -C "$repo" cat-file -e "$rev^{commit}"
    stage=$(mktemp -d "$base/build/stage.XXXXXX")
    git -C "$repo" archive "$rev" | tar -xC "$stage"
    (cd "$stage" && git apply --whitespace=nowarn "$root/kernel/patches/0001-gts9wifi.patch")
    cp -R kernel/{drivers,include} "$stage/"
    cp kernel/dts/*.dts "$stage/arch/arm64/boot/dts/qcom/"
    mv "$stage" "$src"
fi
mkdir -p "$out"
sync_file() { cmp -s "$1" "$2" || cp "$1" "$2"; }
sync_file kernel/configs/linux-7.3.7-r4.config "$out/.config"
for cert in tf-release build; do
    openssl x509 -inform DER -in "kernel/$cert.x509" -out "$out/$cert.new"
    sync_file "$out/$cert.new" "$out/$cert.pem"
done
export KBUILD_BUILD_USER=gts9-mainline KBUILD_BUILD_HOST=reproducible
export KBUILD_BUILD_TIMESTAMP='Mon Nov 30 11:56:47 UTC 2026' KBUILD_BUILD_VERSION=1
export CCACHE_DIR=${CCACHE_DIR:-$cache/ccache} CCACHE_BASEDIR="$base"
export CCACHE_SLOPPINESS=include_file_ctime,include_file_mtime
args=(-C "$src" O="$out" ARCH=arm64 LLVM=1 LOCALVERSION="" CC="ccache clang" CONFIG_MODULE_SIG_KEY=build.pem)
make "${args[@]}" olddefconfig
cmp kernel/configs/linux-7.3.7-r4.config "$out/.config" || { echo 'R4 config drift, check clang/LLD and pahole versions.' >&2; exit 1; }
dt=sm8550-samsung-gts9wifi.dtb
echo "Building Image, DTB and modules. Log: $out/build.log"
make "${args[@]}" -j"${JOBS:-10}" Image qcom/$dt modules >"$out/build.log" 2>&1 || { tail -50 "$out/build.log"; exit 1; }
if grep -E '(sm5714_battery|sm5440_direct|sm5714_usbpd|ps5169|wacom-wez01|fts1ba90a|hi1337_gts9u|dw9808_vcm|keyboard-samsung-pogo|samsung-gts9wifi-sec-log).*warning:' "$out/build.log"; then
    echo "Warnings in R4 drivers" >&2
    exit 1
fi
cmp kernel/tf-release.x509 "$out/certs/x509_certificate_list"
cmp kernel/build.x509 "$out/certs/signing_key.x509"
grep -qx '7.3.7-gts9wifi' "$out/include/config/kernel.release"
dest=out/linux-7.3.7-r4
mkdir -p "$dest"
sha256sum "$out/arch/arm64/boot/Image" "$out/arch/arm64/boot/dts/qcom/$dt"
python3 -B scripts/verify-kernel.py "$out"
sync_file "$out/arch/arm64/boot/Image" "$dest/Image"
sync_file "$out/arch/arm64/boot/dts/qcom/$dt" "$dest/$dt"
sync_file "$out/.config" "$dest/config"
(cd "$dest" && sha256sum Image "$dt" config > SHA256SUMS)
