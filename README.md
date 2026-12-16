# Galaxy Tab S9 dual boot

A second-stage boot menu for the **Samsung Galaxy Tab S9 Wi-Fi (SM-X710)**. Boot One UI from internal storage or Debian from a microSD card. The Linux kernel and initramfs live in the boot image. Debian uses the first partition on the card as its root filesystem.

| Control | Action |
| --- | --- |
| No input | Boot One UI after five seconds |
| Volume up or down | Cancel the countdown and cycle through the options |
| Power | Confirm the selection |

The on-device menu uses Chinese labels. The recovery option requires an existing recovery installation.

**Device compatibility** — This project targets board ID `04`, firmware `X710ZCU5CYH4`, a 96 MiB boot partition and the tested device's unlock and verification settings. The image replaces only `boot`. Keep an original backup and a working recovery method before flashing.

## Build

From the repository root on Linux or WSL, follow the [build guide](docs/BUILD.md) to prepare the toolchain and device inputs. The scripts do not connect to or flash the tablet.

```bash
./build.sh doctor   # Check local inputs without downloading or compiling
./build.sh          # Build the kernel, menu and boot image, then run offline checks
```

The default target is **v0.7.1-compact**, with the R4 kernel, low-power boot parameters and LZ4 compression. A successful build writes `out/release/boot.img`, a SHA-256 checksum, previews and a validation report.

**Verification status** — Local input checks passed. A complete build through the new entry point and device testing of its output are still pending. See the [development log](docs/HISTORY.md) for earlier hardware results.

| Command | Purpose |
| --- | --- |
| `./build.sh kernel` | Build the kernel, device tree and modules. Check certificates, module ABI and hashes. |
| `./build.sh boot` | Reuse verified R4 artifacts and rebuild the menu and boot image. |
| `./build.sh check` | Rebuild the boot image and compare it byte for byte with the release candidate. |
| `bash scripts/test-host.sh` | Run host decoder tests and simulated PID 1 tests without a tablet. |

## Repository layout

| Directory | Contents |
| --- | --- |
| [bootloader](bootloader/) | ARM64 entry code, display, buttons, menu, LZ4 decoder and image builder |
| [kernel](kernel/) | Linux 7.3.7 configurations, patches, drivers, device tree, public certificates and build script |
| [initramfs](initramfs/) | Early userspace scripts and Linux command line |
| [tools](tools/) | AOSP AVB and boot image unpacking tools |
| [scripts](scripts/) | Preflight checks, module ABI snapshot and tests |
| [debian](debian/) | GNOME tablet extensions and power management. Review usernames, UIDs and staging paths before deployment. |
| [android-handoff](android-handoff/) | Compatibility entry point and legacy scripts that depend on the original WSL workspace |

See [boot layout, timing and fallback](docs/DUAL.md) for the handoff protocol, failure codes and timing measurements.
