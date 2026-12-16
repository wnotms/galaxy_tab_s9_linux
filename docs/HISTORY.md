# Galaxy Tab S9 development log

See the [README](../README.md) for the current build and [dual-boot notes](DUAL.md) for memory layout, timing and recovery. Images, previews and raw logs under `out/` are local artifacts. The original hardware logs use the filename `device-test-20261214.txt` in each candidate directory.

## Release history

| Version | Changes and test results |
| --- | --- |
| v0.7.1-compact | Current R4 low-power build target. The original candidate passed offline checks. The new build pipeline has passed preflight only. |
| v0.6.3 | Optimized LZ4 decoding with 15.03 MiB to spare. Flash and readback verification passed. Hardware timing is pending. See [decoder changes](DUAL.md#v063-decoder-changes). |
| v0.6.2 | The compressed build took 23.553 seconds from Linux confirmation to kernel handoff. Touch and Settings worked in Debian. Only the compressed variant completed hardware testing. See [boot timing](DUAL.md#v062-boot-timing). |
| v0.6.1 | One UI booted by default. Debian loaded the signed touchscreen module automatically. Touch coordinates were correct and Settings scrolled smoothly. The Linux startup screen remained visible for a long time. This build enabled user namespaces and retained partial LZ4 compression with 15.03 MiB free. |
| v0.6 | Compressed reference build with the original Linux kernel. |
| v0.5.1 | Relocating the kernel and initramfs fixed the alignment issue. Both default One UI boot and manual Debian 13.7 boot passed. Temporary touch and Settings fixes expired on reboot. A later connection showed One UI running, but the intervening reboot path was not recorded. |
| v0.5 | Only the boot partition was written. One UI started by default. Linux selection failed the memory layout check before kernel entry. The menu returned to Android and One UI booted successfully. |
| v0.4 | The first volume key event cancels automatic boot and removes the 30-second limit. This standalone candidate was not flashed. Extended manual selection was untested. |
| v0.3 | Two normal reboots passed. The countdown showed 5 through 1, then started One UI. Selection was smooth and the power key started Android early. Neither run reproduced display corruption. Volume keys restarted the five-second countdown, subject to a 30-second limit. |
| v0.2 | Display tests failed with colored horizontal noise, missing regions and black screens. One run required a forced restart. Volume selection and automatic Android boot worked. Timing suggested early power-key confirmation. Avoid this version for daily use. |

## Menu behavior in v0.4

Android on internal storage starts after five seconds without input. Release any keys held at power-on. Either volume key cycles through the two options and cancels automatic boot, even if you return to Android. Holding a key counts once. Key combinations cannot confirm a choice.

Power confirms Android immediately. In this version Linux was a placeholder. Selecting it displayed an unavailable message and returned to Android for manual confirmation without accessing the card.

The loader skips the menu if it cannot recognize the device tree or framebuffer. If a key channel fails, automatic mode keeps the original deadline. Manual mode starts a new five-second Android countdown.

## Legacy builds

Run these commands in WSL from the repository root with Python 3, GCC, AArch64 GNU tools, qemu-aarch64, Cairo, fontconfig and Noto Sans CJK SC. Legacy commands look under `~/Samsung` for the test DTB and AOSP tools. Override the locations with `--dtb` and `--tools`. The test DTB stays outside the image.

```sh
python3 -B bootloader/build.py --menu
python3 -B bootloader/build.py --menu --check out/android-menu-v0.4/boot.img
python3 -B bootloader/build.py --check out/android-handoff/boot.img
```

The menu build writes to `out/android-menu-v0.4/` and preserves earlier artifacts. Three PNGs show Android selected, Linux selected and Android handoff. Running without menu options builds the original pass-through image. Fonts and compiler versions can affect the image hash.

A 2 MiB prefix holds position-independent code, pixel data and a 64 KiB stack. The original Android Image follows intact. At handoff the loader restores SP and x0 through x3 and keeps the device tree and ramdisk from ABL. It produces a boot image with an unsigned AVB hash footer and needs no other partition writes.

## Display and input

Versions 0.3 and 0.4 use Samsung's existing framebuffer. The host precomputes the first frame and state differences, encoding consecutive pixels of the same color on each line as runs. Each pixel is written once on the first frame. Selection changes update outlines, icons and selection markers while retaining text and backgrounds. Each countdown tick changes only the digit and the affected progress bar segment.

The loader uses the primary CTL, command-mode DSI and 2560 × 1600 linear 32-bit framebuffer configured by ABL. Drawing stays within the reserved splash region. The [SPMI v7 observer](https://github.com/torvalds/linux/blob/master/drivers/spmi/spmi-pmic-arb.c) reads PMK8550 PON and PM8550 GPIO6.

Before drawing, the loader checks CTL and the active interface's [write pointer and refresh state](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/dpu_hw_intf.c). Automatic refresh needs no extra trigger. Manual refresh uses one [CTL_START](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/dpu_hw_ctl.c) per update. The loader waits at least 25 ms before checking for idle, including after the last frame. A timeout of about 83 ms or a new [DPU underrun flag](https://github.com/torvalds/linux/blob/master/drivers/gpu/drm/msm/disp/dpu1/catalog/dpu_9_0_sm8550.h) ends drawing and hands off to Android. Clock, routing, panel and interrupt settings stay unchanged.

With a single buffer, refresh can start during a write after an idle sample. Underrun flags do not cover every DSI FIFO fault. Partial updates reduce CPU writes. Firmware still controls the panel transfer size.

## Test coverage

Host tests simulate registers, keys and time, comparing partial redraws with full frames pixel by pixel. QEMU runs the ARM64 payload up to the original kernel body and checks the initial and handoff frames. Hardware tests must cover ABL clock retention, register access, panel refresh and key levels. A bus fault may interrupt boot before fallback.

On hardware, test the default countdown first, then switch twice, check the Linux prompt and confirm Android early. If only the Samsung logo appears, compare its duration with pass-through boot. An extra five seconds can help distinguish a refresh failure from a skipped menu. Keep the verified pass-through image and original partition backups.
