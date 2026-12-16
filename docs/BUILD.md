# Building for the SM-X710

Run [build.sh](../build.sh) from the repository root. The default target is v0.7.1-compact with the R4 kernel, low-power boot parameters and LZ4 compression. On Windows, open the checkout in WSL. If the mount does not preserve executable bits, use `bash build.sh doctor` and `bash build.sh`.

## Host requirements

The reference host runs Ubuntu 26.04 on x86-64. Install the main dependencies and check the versions before building.

```bash
sudo apt install git curl ca-certificates build-essential python3 flex bison bc perl \
  clang llvm lld ccache pahole libelf-dev libssl-dev openssl libncurses-dev \
  zstd xz-utils kmod gcc-aarch64-linux-gnu binutils-aarch64-linux-gnu \
  qemu-user device-tree-compiler cpio liblz4-1 libcairo2 fontconfig fonts-noto-cjk
```

The R4 configuration records Ubuntu clang 21.1.8 (6ubuntu1), LLD 21.1.8 and pahole v1.31. The build stops if the configuration or pinned output hashes differ. QEMU must support `-one-insn-per-tb`. Host tests alone need Python 3, Bash, a C11 compiler and liblz4.so.1.

## Device inputs

| File | Requirements |
| --- | --- |
| `.local-inputs/boot.img` | Original 96 MiB boot partition from the matching firmware. The builder checks its SHA-256. Set `GTS9_BOOT` to override the path. If neither is present, the script looks in the original workspace backup directory. |
| `.local-inputs/x710-live.dtb` | Android runtime device tree from the tablet, used to check the memory map and simulate boot. Override with `GTS9_DTB`. |
| `.tf-uuid` | One line containing the ext4 filesystem UUID of the first microSD partition, with hyphens or as 32 hexadecimal digits. A PARTUUID will not work. |

Git ignores all three files. The kernel-only target does not require them. Keep signing keys outside the checkout.

## Dependencies and caching

- [kernel/build.sh](../kernel/build.sh) exports Linux v7.3.7 at commit `c75c928bb4af01748aa107d9fb254e7ac79c49a9`. Set `LINUX_GIT` to a local Git repository containing that commit. Otherwise the script checks `~/Samsung/galaxy_tab_s9_linux/.work/linux-mainline`, then fetches the tag from gregkh/linux if needed. It extracts a separate source tree and leaves the original checkout untouched.
- The initramfs uses Ubuntu ARM64 busybox-static 1.36.1-6ubuntu3.1. If `.local-inputs/busybox` is missing, the builder downloads the package from Ubuntu Ports and verifies both the package and the executable. For offline builds, supply the executable and a local Linux Git repository in advance. See [dual.py](../bootloader/dual.py) for the executable hash.
- The cache defaults to `~/.cache/gts9`. Set `GTS9_CACHE` to an absolute Linux filesystem path without spaces to relocate it. The default is ten parallel jobs. Use `JOBS=4 ./build.sh` to lower it. The compiler log is under `<fingerprint>/build/linux-out-r2/build.log` in the cache. Driver, patch or device tree changes select a new cache directory.
- `./build.sh doctor` checks local tools and inputs without compiling, downloading or testing network access. Preserve historical inputs and test records under `out/`.

## Source and verification

1. The [kernel patch](../kernel/patches/0001-gts9wifi.patch) changes 29 upstream files. The added drivers, header and DTS come from the final R4 tree and include the driver fixes. Do not reapply the legacy `harden-drivers.py` script. See [COPYING](../kernel/COPYING), [GPL-2.0](../kernel/GPL-2.0) and individual driver notices. Both AOSP utilities retain their original headers and pinned hashes.
2. `build.x509` and `tf-release.x509` are public certificates. The build embeds them without generating private signing keys or running `modules_install`. The image targets the existing microSD installation.
3. The [ABI snapshot](../scripts/tf-abi.tsv) contains 1,345 distinct symbol and CRC pairs from 5,714 imports across 291 modules. The script compares these with the new kernel's `Module.symvers` and checks the release, certificates, configuration, Image and DTB. Recheck compatibility if you replace the distribution on the card.
4. Kernel outputs go to `out/linux-7.3.7-r4/`. The builder assembles the initramfs from source and ARM64 BusyBox, then packages Android, Linux and the device tree. It publishes to `out/release/` after size, unpacking, AVB structure and QEMU checks pass. Investigate hash changes and review the new baseline before updating pins.
5. The original v0.7.1 candidate had SHA-256 `0889a56bbadeb28131a14950c8b912b8f0c3bf4920edd5917ed1a69704c61adc`. A different card UUID, toolchain or font can change the image. QEMU checks execution up to kernel entry. The panel, buttons, OS startup and power use require hardware tests.
