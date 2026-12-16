# SM-X710 dual-boot engineering notes

See the [current build guide](BUILD.md) and [development log](HISTORY.md). Commands below reproduce historical builds using the original workspace. Paths under `out/` refer to local artifacts.

## Boot selection

With no input, the loader starts Android after five seconds. Either volume key cancels the countdown and the 30-second limit. Power confirms the selection.

Android keeps the Samsung device tree, original kernel and ramdisk. Linux uses the embedded 7.3.7-gts9wifi kernel, a separate device tree and a dedicated initramfs. The loader checks the actual load address and RAM map before handoff. If either check fails, it reselects Android and waits for confirmation.

Debian 13.7 boots from the first microSD partition. Replacing the Image on the card leaves the embedded kernel unchanged. Modules must match the embedded release.

## v0.5 memory layout

The builder produces one 96 MiB `boot.img`. Offsets are relative to the ARM64 Image after the 4,096-byte boot header.

| Offset | Contents |
| --- | --- |
| `0x0000000` | Position-independent menu and precomputed graphics |
| `0x0180000` | Linux device tree |
| `0x01f0000` | 64 KiB stack |
| `0x0200000` | Original Android Image with BSS space |
| `0x2cc0000` | Gzip microSD initramfs |
| `0x2e00000` | Uncompressed Linux Image |
| `0x5f80000` | Exclusive end of the runtime region for both kernels |

The layout follows the [ARM64 boot protocol](https://docs.kernel.org/arch/arm64/booting.html). Linux checks that the entire range fits in verified contiguous RAM at `[0xa8000000, 0xb01ff000)`. The mainline DTB takes its memory map from the test tree's `/memory/reg` and compares it byte for byte at boot. It preserves the full Samsung UH reservation and disables the internal UFS controller and PHY. The original ABL tree stays unchanged.

The live and embedded memory tables matched across all 144 bytes. Version 0.5 required a 2 MiB aligned menu base. Only the first of 512 page offsets passed with the same tree. The physical Android kernel address varied across boots, consistent with an alignment failure. The failing boot did not capture its menu base, so the exact cause remains unconfirmed. The original source snapshot is in `out/dual-menu-v0.5/source-v0.5.zip`.

The mainline Image has a zero `text_offset` and needs a 2 MiB aligned entry. Version 0.5.1 accepts a 4 KiB aligned menu base. After Linux confirmation and a successful final frame, the loader slides the initramfs and Image down by the entry's offset from the preceding 2 MiB boundary. It updates `linux,initrd-start` and `linux,initrd-end` in the Linux DTB. Aligned entries need no move.

Relocation stays inside the loaded image, reusing up to the last `0x1ff000` bytes of the Android copy in RAM. A failure after relocation begins requires a reboot to reload Android. The move writes no partitions.

| Code | Failure |
| --- | --- |
| E1 | Live or embedded memory table missing or mismatched |
| E2 | Image outside verified RAM or base not page aligned |
| E3 | Invalid embedded DTB header or initramfs address placeholders |
| E4 | Invalid Linux Image or gzip header, or a failed compressed payload check in later versions |

## Card checks and fallback

A temporary read-only mount with journal replay disabled confirmed `/sbin/init`, the module directory and boot files. Hashes for the original card Image, DTB and initramfs matched local artifacts.

The [PID 1 script](../initramfs/tf-init.sh) waits up to 20 seconds for `/dev/mmcblk1p1` and checks the ext4 UUID against `.tf-uuid` before mounting. This guards against selecting the wrong card. It cannot authenticate the contents. Debian normally reads and writes the card. The loader needs no internal misc boot marker, TWRP or kexec.

A missing card, wrong UUID, failed mount, missing init or missing module directory triggers a reboot attempt. Leave the keys untouched to return to Android. **Fallback requires a running PID 1 and working kernel reboot support.** It cannot recover from an early hardware hang, ABL rejecting the image or a failure after systemd takes over.

## Reproduction and hardware checks

Legacy builds require `fdtget`, `fdtput`, `lz4` and `cpio` in addition to the menu dependencies. The pinned bundle defaults to `~/Samsung/galaxy_tab_s9_linux/out/tf-boot-bundle/boot/gts9-linux`. Override it with `--bundle`.

```sh
python3 -B bootloader/build.py --dual
python3 -B bootloader/build.py --dual --check out/dual-menu-v0.5.1/boot.img
```

Host tests cover 512 page offsets and the RAM boundaries. QEMU simulates keys at five load addresses and checks the Linux entry, device tree, final frame, stack and argument registers. A test stub replaces the kernel body entry and exports relocated bytes for comparison with the input. Only the relocation test process permits writes to the kernel code segment. Mock devices and mount commands exercise init failures.

At example base `0xa81a8000`, the default Android entry was `0xa83a8000` and the aligned Linux entry was `0xaae00000`. The v0.5.1 candidate SHA-256 was `f92ad11a42fdcd8cd324c93af731eaa745e66c515b7a587393ba2942868be965`. See the local report in `out/dual-menu-v0.5.1/validation.txt`.

On hardware, verify default Android boot, then select Linux and check `uname -r`, `findmnt /`, `lsblk` and the desktop. Reboot normally from Debian and verify automatic Android boot. Physical cache maintenance, storage, display, wireless firmware, services and shutdown require hardware validation. Keep the independent recovery installation. The verified menu fallback was `out/android-menu-v0.3/boot.img` with SHA-256 `4ca36b81c2ec984d47d10079ffb2b384017b9c86f1928698e228619fa3ec607e`.

## v0.5.2 touchscreen candidate

`python3 -B bootloader/build.py --dual --touch` produced `out/dual-menu-v0.5.2`. Offline tests passed. The candidate was not flashed. [build-touch.sh](../android-handoff/build-touch.sh) depends on the original WSL kernel build and gts9wifi-fedora-linux sources. Review any module hash change before updating the pin.

PID 1 attempts to load FTS1BA90A only after checking the root filesystem, init and modules. Boot continues on load failure. Manual loading worked after desktop startup. Early loading was unverified in this version. The unsigned external module tainted the kernel. This build lacked CONFIG_USER_NS and did not change UPower or colord isolation.

## v0.6 compression

Every file is padded to 96 MiB. After the AVB reservation, avbtool permits a maximum input of 100,593,664 bytes. Usage includes the 4 KiB header, payload, alignment padding and 16-byte Samsung trailer.

| Release | Used bytes | Free bytes | Free MiB |
| --- | ---: | ---: | ---: |
| v0.5.2 | 99,532,816 | 1,060,848 | 1.01 |
| v0.6 | 84,656,144 | 15,937,520 | 15.20 |
| v0.6.1 | 84,836,368 | 15,757,296 | 15.03 |

The builder uses liblz4.so.1. The Android Image, Linux DTB and initramfs keep their original file offsets. The fixed initramfs slot had 298,389 bytes free in v0.6 and 297,643 in v0.6.1. Free partition space does not expand that slot.

1. Keep the first 4 KiB and the data after 32 MiB uncompressed. Encode the middle as one LZ4 block, pad to 4 KiB and verify a byte-for-byte round trip with the system library.
2. After Linux confirmation, check lengths, reference distances and output bounds. Structural errors display E4 and leave Android available. This check does not authenticate the stream.
3. After the Linux frame, round the menu base plus 6 MiB down to a 2 MiB boundary. Place the initramfs `0x140000` bytes before the entry. Decoding ends at or below base plus 38 MiB. The source starts beyond 46 MiB. Copy the tail forward to lower addresses, maintain caches and transfer control. A hardware fault during this step requires rebooting to restore Android in RAM.
4. QEMU checked the initramfs, decoded kernel and stub at five bases. Device decode time, driver initialization and desktop startup remained unmeasured for v0.6.

```sh
python3 -B bootloader/build.py --compact
python3 -B bootloader/build.py --compact --check out/dual-menu-v0.6/boot.img
```

## v0.6.1 desktop testing

On v0.5.1, UPower and colord failed to create user namespaces. GNOME Settings logged a 25-second D-Bus timeout. Temporarily disabling PrivateUsers for both services and reopening Settings restored smooth scrolling. The test did not isolate each factor.

Version 0.6.1 kept the 7.3.7-gts9wifi release name, enabled USER_NS and trusted the original card release certificate. Debian retained PrivateUsers. The rebuilt touchscreen module was signed. Offline checks verified its signature and both embedded certificates. Module signing left the boot AVB configuration unchanged. The 291 distribution modules and one touch module matched the release and all 5,751 symbol references. These checks used the local distribution package.

```sh
python3 -B bootloader/build.py --userns
python3 -B bootloader/build.py --userns --check out/dual-menu-v0.6.1/boot.img
```

For a legacy source rebuild, run `android-handoff/build-userns.sh` then `android-handoff/finish-userns.sh` with the same new absolute directory. Preserve the existing `out/userns-7.3.7` files before the second step. A fresh build generates a different signing key and changes the image and module hashes. Keep the private key in WSL and verify artifacts before updating pins in dual.py.

On 2026-12-14, default Android boot, manual Linux boot and a normal reboot from Debian back to Android all passed. Touch loaded automatically with correct coordinates. Settings was smooth and both services started with PrivateUsers enabled. The Linux splash lasted a long time. Decode time was not isolated. The kernel reached the graphical target in 9.927 seconds. Docker service and socket units and the Type-C lifecycle service still failed. Version 0.5.1 remained the earlier tested dual-boot fallback.

## v0.6.2 boot timing

Both variants retained the v0.6.1 kernels, card root, signed touch module and USER_NS configuration. Only the Linux device tree gained timing data. The compact build returned from Debian to One UI and all six partition hashes matched the post-flash values. The fast build was tested offline only.

| Variant | Used bytes | Free bytes | Linux handoff |
| --- | ---: | ---: | --- |
| fast | 99,729,424 | 864,240 | Uncompressed kernel. Jump directly if aligned, otherwise move down in 64-byte chunks. |
| compact | 84,836,368 | 15,757,296 | Validate LZ4, decode and copy the tail as in v0.6.1. |

Both files are 96 MiB. The fast build avoids decoding but requires the loader to read more data. Emulator times cannot predict hardware performance.

On 2026-12-14, one compact boot using the 19.2 MHz counter recorded these times.

| Stage | Milliseconds |
| --- | ---: |
| Payload validation | 4,501.954 |
| Final frame | 40.329 |
| Image preparation | 18,970.003 |
| Cache maintenance | 40.752 |
| Total | 23,553.039 |

Validation and preparation accounted for 99.66% of the interval. This run did not separate decoding from copying. Linux then reached graphical.target in about 10.237 seconds. Touch and Settings worked.

```sh
python3 -B bootloader/build.py --fast
python3 -B bootloader/build.py --timed-compact
python3 -B bootloader/timing.py out/dual-menu-v0.6.2-compact/boot-timing-20261214.bin
```

After Debian starts and before reboot, run `python3 -B bootloader/timing.py --adb` on the host or omit `--adb` on Debian. The read-only property `/proc/device-tree/chosen/gts9,boot-timing` holds six big-endian 64-bit values for frequency, confirmation, validation end, display end, preparation end and cache completion.

The script reports milliseconds. `prepare_image` includes address fixups, relocation and decoding as needed. `total` starts at debounced confirmation and ends just before the jump. It excludes Samsung loading, menu wait and Linux display takeover. Record each boot separately and use `systemd-analyze` for later startup stages.

## v0.6.3 decoder changes

The 82,733,568 bytes from the Android Image through the end of the payload match v0.6.2 compact, including the signed touch initramfs and compressed kernel. The AVB budget still has 15,757,296 bytes free. Flash and readback verification passed. The timing results below are from QEMU.

All eight cores reported CRC32 support. The builder verifies the block with liblz4 and records CRC32 over the compressed data and page padding. ARM64 checks the CRC after Linux confirmation. Failure shows E4 and permits manual Android confirmation. CRC detects accidental corruption only and excludes the raw tail.

The decoder checks lengths, distances and bounds during decoding, replacing the earlier full parsing pass. It uses aligned 64-bit accesses and register buffering. The initramfs and tail move in 64-byte chunks. If a fault occurs after overwriting Android in RAM, the loader stops and a reboot is required.

QEMU covered five load addresses and manual Android fallback after a single-bit corruption. Median handoff fell from 4,719.8 ms to 3,597.5 ms under instruction tracing. These figures do not predict tablet performance.

```sh
python3 -B bootloader/build.py --word-lz4
python3 -B bootloader/build.py --word-lz4 --check out/dual-menu-v0.6.3-compact/boot.img
```

The timing property now contains eight big-endian 64-bit values. Compare the previous `prepare_image` with the sum of `copy_initrd`, `decode_lz4` and `copy_tail`, allowing for timing, fixups and register restoration overhead. Compare hardware `total` against 23,553.039 ms and record `systemd-analyze` separately.
