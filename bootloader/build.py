#!/usr/bin/env python3
"""Build and test a boot-only Android pass-through for one SM-X710 backup.

Run in WSL with AArch64 GNU binutils, qemu-aarch64 and the project's AOSP
tools. The live DTB is only a test fixture. ABL supplies the actual FDT at boot.
Use --check out/android-handoff/boot.img to compare with a clean rebuild.
"""
import argparse
import dual
import timing
import hashlib
import mmap
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time


HERE = Path(__file__).resolve().parent
BACKUP = HERE.parent / "SM-X710-X710ZCU5CYH4-20261214" / "boot.img"
SOURCE_SHA256 = "94fa9dc845ee439166df71da0cde1331d197649027db15f3eedd4b8584d1b8ad"
PARTITION_SIZE = 96 * 1024 * 1024
PAGE = 4096
OFFSET = 2 * 1024 * 1024
TRAILER = b"SEANDROIDENFORCE"
DEFAULT_PROJECT = Path.home() / "Samsung" / "galaxy_tab_s9_linux"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(*command, cwd):
    return subprocess.run(command, cwd=cwd, check=True, stdout=subprocess.PIPE,
                          text=True, timeout=60).stdout


def read_source(path):
    require(path.is_file() and path.stat().st_size == PARTITION_SIZE, "Invalid backup size")
    data = path.read_bytes()
    require(digest(data) == SOURCE_SHA256, "Expected the verified X710ZCU5CYH4 backup")
    kernel_size, ramdisk_size, _, header_size = struct.unpack_from("<4I", data, 8)
    require(data[:8] == b"ANDROID!" and header_size == 1584 and
            struct.unpack_from("<I", data, 40)[0] == 4, "Expected boot header v4")
    require(ramdisk_size == 0 and data[1580:1584] == bytes(4), "Unexpected ramdisk/signature")
    kernel = data[PAGE:PAGE + kernel_size]
    require(kernel[56:60] == b"ARMd", "Expected a raw arm64 Image")
    offset, runtime_size, flags = struct.unpack_from("<3Q", kernel, 8)
    require(offset == 0 and runtime_size >= kernel_size and flags == 0xa,
            "Unexpected arm64 placement or runtime size")
    tail = PAGE + ((kernel_size + PAGE - 1) // PAGE) * PAGE
    require(data[tail:tail + len(TRAILER)] == TRAILER, "Unexpected Samsung trailer")
    return data[:PAGE], kernel


def assemble(tmp, source, **symbols):
    obj = tmp / (source + ".o")
    args = []
    for name, value in symbols.items():
        args.extend(["--defsym", f"{name}={value}"])
    run("aarch64-linux-gnu-as", *args, HERE / (source + ".S"), "-o", obj, cwd=tmp)
    return obj


def build(tmp, header, kernel, avbtool, menu, linux=None, recovery=False, vimix=False):
    runtime_size, flags = struct.unpack_from("<QQ", kernel, 16)
    (tmp / "android.Image").write_bytes(kernel)
    options = dict(ANDROID_OFFSET=OFFSET,
                   ANDROID_RUNTIME_SIZE=runtime_size, ANDROID_FLAGS=flags)
    if menu:
        from labels import render
        render(tmp, bool(linux), recovery, vimix)
        defines = []
        linker = []
        if linux:
            options.update(DUAL_BOOT=1, ANDROID_RUNTIME_SIZE=linux.runtime-OFFSET)
            linker = ["--defsym", f"linux_start={dual.LINUX}",
                      "--defsym", f"rd_start={dual.RD}",
                      "--defsym", f"linux_file_end={dual.LINUX+len(linux.image)}"]
            defines = ["-DDUAL_BOOT"]
            if recovery:
                defines.append("-DRECOVERY_MENU")
            if vimix:
                defines.append("-DVIMIX_UI")
            if linux.timing is not None:
                # The last two stamps are emitted in entry.S. The word
                # decoder records two additional boundaries before them.
                options.update(DT_TIMING=linux.timing+(16 if linux.word else 0))
            if linux.saved:
                options.update(PACKED_IMAGE=1, RD_GAP_PAGES=(dual.LINUX-dual.RD)//4096,
                               RAW_BYTES=len(linux.image))
                linker += ["--defsym", f"final_start={dual.FINAL}"]
        obj = assemble(tmp, "entry", **options, BOOT_MENU=1)
        run("cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", tmp,
            *defines, HERE / "compose.c", "labels.S", "-Wl,-z,noexecstack", "-o", "compose", cwd=tmp)
        run("./compose", cwd=tmp)
        runs_s = '.section .masks,"a"\n.balign 8\n.global spans\nspans:\n.incbin "runs.bin"\n'
        if vimix:
            runs_s += '.balign 8\n.global bg_stream\nbg_stream:\n.incbin "bg.bin"\n'
        (tmp / "runs.S").write_text(runs_s)
        run("aarch64-linux-gnu-as", "runs.S", "-o", "runs.o", cwd=tmp)
        run("aarch64-linux-gnu-gcc", "-std=c11", "-Os", "-Wall", "-Wextra", "-Werror",
            "-ffreestanding", "-fno-builtin", "-fpie", "-fno-stack-protector",
            "-fno-unwind-tables", "-fno-asynchronous-unwind-tables", "-mgeneral-regs-only",
            "-mstrict-align", "-I", tmp, *defines, "-c", HERE / "menu.c", "-o", "menu.o", cwd=tmp)
        run("aarch64-linux-gnu-ld", "-T", HERE / "menu.ld", "-o", "menu.elf",
            *linker, obj, "menu.o", "runs.o", cwd=tmp)
        run("aarch64-linux-gnu-objcopy", "-O", "binary", "menu.elf", "wrapped.Image", cwd=tmp)
    else:
        obj = assemble(tmp, "entry", **options)
        run("aarch64-linux-gnu-objcopy", "-O", "binary", "-j", ".text", obj, "wrapped.Image", cwd=tmp)
    payload = (tmp / "wrapped.Image").read_bytes()
    if linux:
        payload = linux.payload(payload)
    page = bytearray(header)
    struct.pack_into("<I", page, 8, len(payload))
    body = page + payload + bytes(-len(payload) % PAGE) + TRAILER
    require(len(body) < PARTITION_SIZE - 65536, "Boot payload exceeds AVB budget")
    image = tmp / "boot.img"
    image.write_bytes(body)
    # The device already uses verification-disabled vbmeta. Recompute a
    # deterministic, unsigned boot hash footer without reusing the OEM signature.
    run(sys.executable, avbtool, "add_hash_footer", "--image", image,
        "--partition_name", "boot", "--partition_size", str(PARTITION_SIZE),
        "--algorithm", "NONE", "--salt", digest(body), cwd=tmp)
    return image


def verify(tmp, image, tools, header, kernel, menu, linux=None):
    data = image.read_bytes()
    require(len(data) == PARTITION_SIZE, "Wrong output partition size")
    expected = bytearray(header)
    length = dual.LINUX+len(linux.stored) if linux else OFFSET+len(kernel)
    struct.pack_into("<I", expected, 8, length)
    require(data[:PAGE] == expected, "Unexpected boot header changes")
    trailer_start = PAGE + length
    padding = bytes(-trailer_start % PAGE)
    original_size = trailer_start + len(padding) + len(TRAILER)
    require(data[trailer_start:original_size] == padding + TRAILER, "Bad Samsung trailer")
    require(data[-64:-60] == b"AVBf" and
            struct.unpack_from(">Q", data, len(data) - 52)[0] == original_size, "Bad AVB extent")
    info = run(sys.executable, tools / "avbtool.py", "verify_image", "--image", image, cwd=tmp)
    require("Successfully verified footer and NONE vbmeta" in info and
            "boot: Successfully verified sha256 hash" in info and
            f"for image of {original_size} bytes" in info, "AVB hash verification incomplete")
    run(sys.executable, tools / "unpack_bootimg.py", "--boot_img", image,
        "--out", tmp / "unpack", cwd=tmp)
    payload = (tmp / "unpack/kernel").read_bytes()
    require(len(payload)==length and payload[OFFSET:OFFSET+len(kernel)] == kernel,
            "Embedded Android kernel mismatch")
    if linux:
        require(payload[dual.LINUX:]==linux.stored and
                payload[dual.DT:dual.DT+len(linux.dt)]==linux.dt and
                payload[dual.RD:dual.RD+len(linux.ramdisk)]==linux.ramdisk,
                "Embedded Linux component mismatch")
        # The destination is computed at runtime. Check BR x10 and verify
        # the actual PC and the bytes at that address in the QEMU probes.
        require(0xd61f0140 in struct.unpack_from("<96I",payload,64), "Missing Linux jump")
    require(payload[4:8] == bytes(4) and payload[8:16] == kernel[8:16] and payload[24:60] == kernel[24:60]
            and payload[60:64] == bytes(4), "Unexpected wrapper header")
    runtime_size = struct.unpack_from("<Q", kernel, 16)[0]
    require(struct.unpack_from("<Q", payload, 16)[0] == (linux.runtime if linux else OFFSET + runtime_size),
            "Image must reserve Android BSS as well as file bytes")
    require(branch(payload, 0) == 64, "Unexpected wrapper entry")
    if menu:
        require(branch(payload, 64 + (13 if linux else 12)*4) == OFFSET, "Unexpected menu handoff branch")
        require(not any(payload[OFFSET-65536:OFFSET]), "Stack not reserved")
    else:
        require(branch(payload, 64) == OFFSET, "Unexpected handoff branch")
        require(not any(payload[68:OFFSET]), "Unexpected code in wrapper gap")
    return payload


def branch(data, offset):
    instruction = struct.unpack_from("<I", data, offset)[0]
    require(instruction >> 26 == 0b000101, "Expected an unconditional B")
    immediate = instruction & 0x03ffffff
    if immediate & (1 << 25):
        immediate -= 1 << 26
    return offset + 4 * immediate


def drive_keys(tmp, command, output, reject=False, twrp=False):
    """Provide a held-low/released sequence through mock PMIC registers."""
    with (tmp/'observer').open('w+b') as f:
        f.truncate(4096)
        with mmap.mmap(f.fileno(),4096) as regs:
            for off in (8,40,56):
                struct.pack_into('<I',regs,off,1)
            if twrp:
                struct.pack_into('<I',regs,0x48,1)
                regs[0x58] = 3  # SDAM restart@48: bit 0 preserved, recovery bit set
            proc = subprocess.Popen(command, cwd=tmp, stdin=f, stdout=output)
            try:
                deadline = time.monotonic()+6
                while not struct.unpack_from('<I',regs,0)[0]:
                    require(proc.poll() is None and time.monotonic()<deadline,
                            "ARM64 test did not read the power channel")
                    time.sleep(.01)
                time.sleep(.6)
                for _ in range(2 if twrp else 1):
                    regs[24] = 64  # Volume down
                    time.sleep(.2)
                    regs[24] = 0
                    time.sleep(.2)
                regs[24] = 128  # Power
                if reject:
                    time.sleep(.45)
                    regs[24] = 0
                    time.sleep(.45)
                    require(proc.poll() is None,"Bad payload did not wait for manual confirmation")
                    regs[24] = 128  # Confirm Android after E4
                require(proc.wait(timeout=90)==0,"Linux/TWRP handoff register check failed")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()


def probe(tmp, payload, nested_offset, load_base, menu=False, tf=None, reject=False, icache_sim=None, twrp=False, bg_pixel=None):
    # The backed-up kernel starts with MZ/CCMP followed by B primary_entry.
    target = branch(payload, nested_offset + 4)
    if tf and tf.saved:
        require(target >= dual.LINUX+dual.BLOCK_END, "Probe overlaps LZ4 block")
        target -= tf.saved
    require(nested_offset + 64 <= target < len(payload), "Kernel entry outside Image")
    if reject:
        require(not tf and nested_offset == OFFSET, "Expected Android after failed CRC")
        payload = bytearray(payload)
        payload[dual.LINUX+4096+123] ^= 1
    (tmp / "probe.Image").write_bytes(payload)
    active = 1 if (tf or twrp) else {0x80000000: 1, 0x180000000: 0, 0xa8000000: 2, 0xa81a8000: 1}[load_base]
    extra = {"TEST_DISPLAY": active} if menu else {}
    if bg_pixel is not None and menu:
        extra.update(TEST_BG_PIXEL=bg_pixel)
    if icache_sim is not None:
        sim_el, sim_sctlr, sim_ic, sim_el_reads = icache_sim
        extra.update(TEST_ICACHE=1, TEST_EL=sim_el, TEST_SCTLR_INIT=sim_sctlr,
                     TEST_EXPECT_ON=1 if sim_ic else 0, TEST_EXPECT_IC=sim_ic,
                     TEST_EXPECT_EL=sim_el_reads)
    if twrp:
        extra.update(TEST_RECOVERY=1)
    if tf or reject or twrp:
        extra.update(TEST_KEYS=1)
    # The menu checks both embedded headers even if Android wins.
    if menu and len(payload) > dual.LINUX:
        extra.update(FULL_PAYLOAD=1)
    if tf:
        slide = load_base % OFFSET + tf.extra
        if tf.saved:
            extra.update(PACKED_PROBE=1, DT_ADDR=load_base+dual.DT,
                         RD_ADDR=load_base+dual.RD-slide)
        extra.update(TEST_TF=1, DT_SIZE=len(tf.dt), TEST_SLIDE=slide,
                     RD_OFFSET=dual.RD, COPY_SIZE=len(payload)+tf.saved-dual.RD)
    obj = assemble(tmp, "probe", STOP_OFFSET=target, **extra)
    base = hex(load_base - OFFSET)
    link = ["-T", HERE / "probe.ld", "--defsym", "BASE="+base] if menu else ["-Ttext", base]
    if tf and slide:
        link = ["--defsym", "RELOCATING=1", *link]
    run("aarch64-linux-gnu-ld", *link, "-o", "probe.elf", obj, cwd=tmp)
    if tf:
        run("aarch64-linux-gnu-objcopy", "-O", "binary", "-j", ".nested",
            "probe.elf", "nested.bin", cwd=tmp)
        nested_offset -= slide
        target += tf.saved-slide
    trace = tmp / "probe.log"
    frame = tmp / "arm64.raw"
    before = time.monotonic()
    with frame.open("wb") as output:
        command = ["qemu-aarch64", "-one-insn-per-tb", "-d", "in_asm", "-D",
                   trace, "./probe.elf"]
        if tf or reject or twrp:
            drive_keys(tmp,command,output,reject,twrp)
        else:
            subprocess.run(command, cwd=tmp, stdout=output, timeout=60, check=True)
    elapsed = time.monotonic() - before
    pcs = [int(pc, 16) for pc in re.findall(r"^0x([\da-fA-F]+):", trace.read_text(), re.M)]
    start = pcs.index(load_base)
    if twrp:
        require(pcs[start+1] == load_base+64 and load_base+OFFSET not in pcs,
                "Unexpected execution on TWRP recovery path")
        require(frame.read_bytes() == (tmp/"twrp.raw").read_bytes(),
                "ARM64 TWRP framebuffer differs from host raster")
        return (f"{hex(load_base)} -> 2x volume down + power -> SDAM 0x7148=0x03, "
                f"IMEM 0x146aa65c=0x77665502, PSCI 0x84000009 SMC (twrp pixels PASS)")
    if menu:
        kernel = pcs.index(load_base+nested_offset, start)
        require(pcs[start+1] == load_base+64 and
                pcs[kernel:kernel+3] == [load_base+nested_offset, load_base+nested_offset+4,
                                         load_base+target],
                f"Wrong kernel handoff: {pcs[start:start+2]} {pcs[kernel:kernel+3]} vs {load_base+target}")
        if tf:
            blob = frame.read_bytes()
            expected_dt = bytearray(tf.resolved_dt(load_base))
            note = ''
            if tf.timing is not None:
                field = slice(tf.timing,tf.timing+(88 if tf.icache else 64 if tf.word else 48))
                times = timing.decode(blob[field])
                expected_dt[field] = blob[field]
                note = f", counter PASS, QEMU handoff {times['total']:.1f} ms"
                if tf.word:
                    note += " " + " ".join(f"{k}={v:.2f}" for k,v in times.items() if k!='total')
                if tf.icache:
                    cpu = timing.decode_cpu(blob[field])
                    sim_el, sim_sctlr, _, _ = icache_sim
                    require(cpu and cpu['el'] == (sim_el << 2) and
                            cpu['sctlr_before'] == sim_sctlr and
                            cpu['sctlr_after'] == (sim_sctlr | 0x1000),
                            f"Unexpected I-cache state in DTB: {cpu}")
                    note += f" EL{sim_el} I:{(cpu['sctlr_before']>>12)&1}->{((cpu['sctlr_after']>>12)&1)} restored"
            require(blob[:len(tf.dt)]==expected_dt, "Linux DTB mismatch")
            expected = (tmp/"nested.bin").read_bytes()[dual.RD-OFFSET:]
            if tf.saved:
                gap = dual.LINUX-dual.RD
                expected = expected[:gap]+tf.image[:dual.BLOCK_END]+expected[gap+dual.BLOCK_END-tf.saved:]
            end = len(tf.dt)+len(expected)
            require(len(expected)==len(payload)+tf.saved-dual.RD and blob[len(tf.dt):end]==expected,
                    "Relocated initrd or Image differs from QEMU input")
            require(blob[end:]==(tmp/"debian.raw").read_bytes(),"Linux UI mismatch")
            require(pcs[kernel] % OFFSET == 0, "Linux entry misaligned")
            require(load_base+OFFSET not in pcs, "Android executed on the Linux path")
            return (f"{hex(load_base)} -> volume down + power -> {hex(pcs[kernel])} "
                    f"-> Linux primary_entry {hex(load_base+target)} (initrd, Image, DTB and pixels PASS{note})")
        if reject:
            require(frame.read_bytes()==(tmp/"starting.raw").read_bytes(),
                    "Android confirmation frame differs after failed CRC")
            return "PASS: single-bit LZ4 corruption -> manual Android confirmation -> original kernel entry"
        if active == 1:
            require(4.95 <= elapsed < 10, "Unexpected menu duration")
        else:
            require(elapsed < 4, "Menu fallback did not return promptly")
        state = ["no display", "mock autorefresh", "stalled CTL_START"][active]
        if active:
            name = "starting" if active == 1 else "menu"
            require(frame.read_bytes() == (tmp / (name + ".raw")).read_bytes(),
                    "ARM64 framebuffer differs from host raster: " + name)
            state += f", {name} pixels PASS"
        return (f"{hex(load_base)} -> {state} "
                f"-> {hex(pcs[kernel])} -> {hex(load_base+target)} ({elapsed:.2f}s)")
    expected = [0, 64] if nested_offset else []
    expected.extend([nested_offset, nested_offset + 4, target])
    actual = [pc - load_base for pc in pcs[start:start + len(expected)]]
    require(actual == expected, f"Unexpected QEMU execution path: {actual}")
    return " -> ".join(hex(pc) for pc in pcs[start:start + len(expected)])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--menu", action="store_true", help="Build SM-X710 boot menu separately")
    parser.add_argument("--dual", action="store_true", help="Build v0.5.1 Android + TF Debian menu")
    parser.add_argument("--touch", action="store_true", help="Include the tested FTS1BA90A module (v0.5.2)")
    parser.add_argument("--compact", action="store_true", help="Compress Linux and include touch")
    parser.add_argument("--userns", action="store_true", help="Compact desktop kernel with user namespaces")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fast",action="store_true",help="Timed raw desktop Image, no LZ4")
    mode.add_argument("--timed-compact",action="store_true",help="Timed LZ4 desktop reference")
    mode.add_argument("--word-lz4",action="store_true",help="v0.6.3 aligned LZ4 desktop")
    mode.add_argument("--icache-lz4",action="store_true",help="v0.6.4 temporary I-cache + aligned LZ4 desktop")
    mode.add_argument("--twrp",action="store_true",help="v0.6.5 I-cache LZ4 desktop + TWRP recovery menu option")
    mode.add_argument("--vimix",action="store_true",help="v0.6.6 Vimix-4k themed 3-option I-cache LZ4 menu")
    mode.add_argument("--linux-r1",action="store_true",help="v0.6.7 Vimix-4k menu + Stage 1 Linux (Docker nftables, built-in touch & S Pen)")
    mode.add_argument("--linux-r2",action="store_true",help="v0.6.8 Vimix-4k menu + Stage 2 Linux (Battery/Charging, Type-C PD/Host, PS5169, DP)")
    mode.add_argument("--linux-r3",action="store_true",help="v0.6.9 Vimix-4k menu + Stage 3 Linux (Stage 2 + CS35L45 Quad Speakers & DMIC Audio)")
    mode.add_argument("--linux-r4",action="store_true",help="v0.7.0 Vimix-4k menu + Stage 4 Linux (Stage 3 + Battery Charge Limit, Iris VPU 3.0, HI1337/DW9808 Cameras, s2idle)")
    mode.add_argument("--linux-r4-lp",action="store_true",help="v0.7.1 Vimix-4k menu + Stage 4 Linux Low-Power (removes ignore_unused bringup flags, disables unused UFS-ICE/QCE/UART DT nodes, adds fw_devlink.sync_state=timeout & pcie_aspm.policy=powersave)")
    parser.add_argument("--bundle", type=Path, default=DEFAULT_PROJECT / "out/tf-boot-bundle/boot/gts9-linux")
    parser.add_argument("--busybox", type=Path, help="Build Stage 4 initramfs directly from pinned ARM64 BusyBox")
    parser.add_argument("--output", type=Path, help="Publish verified artifacts to this directory")
    parser.add_argument("--source", type=Path, default=BACKUP)
    parser.add_argument("--tools", type=Path, default=DEFAULT_PROJECT / ".work/tools")
    parser.add_argument("--dtb", type=Path, default=DEFAULT_PROJECT.parent / "x710-live.dtb")
    parser.add_argument("--check", type=Path, help="Verify an existing boot.img without publishing")
    args = parser.parse_args()
    if args.fast and (args.compact or args.userns):
        parser.error("--fast cannot be combined with a compressed profile")
    vimix = args.vimix or args.linux_r1 or args.linux_r2 or args.linux_r3 or args.linux_r4 or args.linux_r4_lp
    recovery = args.twrp or vimix
    icache = args.icache_lz4 or recovery
    word = args.word_lz4 or icache
    timed = args.fast or args.timed_compact or word
    args.userns |= timed
    args.compact |= args.userns and not args.fast
    args.touch |= args.compact or args.fast
    args.dual |= args.touch
    args.menu |= args.dual
    version = 'v0.5.2' if args.touch else 'v0.5.1'
    if args.compact:
        version = 'v0.6.1' if args.userns else 'v0.6'
    if timed:
        version = 'v0.6.2-fast' if args.fast else 'v0.6.2-compact'
    if word:
        version = ('v0.7.1-compact' if args.linux_r4_lp else
                   'v0.7.0-compact' if args.linux_r4 else
                   'v0.6.9-compact' if args.linux_r3 else
                   'v0.6.8-compact' if args.linux_r2 else
                   'v0.6.7-compact' if args.linux_r1 else
                   'v0.6.6-compact' if vimix else
                   'v0.6.5-compact' if recovery else
                   'v0.6.4-compact' if icache else 'v0.6.3-compact')
    header, kernel = read_source(args.source)
    tools = args.tools.resolve()
    dtb = args.dtb.read_bytes()
    require(40 <= len(dtb) <= OFFSET - 24 and dtb[:4] == bytes.fromhex("d00dfeed")
            and struct.unpack_from(">I", dtb, 4)[0] == len(dtb), "Invalid probe FDT")
    with tempfile.TemporaryDirectory(prefix="x710-handoff-") as directory:
        tmp = Path(directory)
        (tmp / "probe.dtb").write_bytes(dtb)
        linux = dual.Dual(tmp,args.bundle,kernel,args.touch,args.compact,args.userns,timed,word,icache,args.linux_r1,args.linux_r2,args.linux_r3,args.linux_r4,args.linux_r4_lp,busybox=args.busybox) if args.dual else None
        rebuilt = build(tmp, header, kernel, tools / "avbtool.py", args.menu, linux, recovery, vimix)
        image = args.check.resolve() if args.check else rebuilt
        if args.check:
            require(image.is_file() and image.stat().st_size == PARTITION_SIZE,
                    "Expected a regular 96 MiB boot image")
            require(image.read_bytes() == rebuilt.read_bytes(), "Candidate differs from clean rebuild")
        payload = verify(tmp, image, tools, header, kernel, args.menu, linux)
        report = [
            f"Source boot SHA256: {SOURCE_SHA256}",
            f"Embedded Image SHA256 (byte-identical): {digest(kernel)}",
            f"Payload bytes: {len(payload)}, prefix: {OFFSET}, Android: {len(kernel)}",
            "Android boot v4 / SEANDROIDENFORCE / unsigned AVB hash footer: PASS",
        ]
        previews = []
        if linux:
            maximum = int(run(sys.executable, tools/"avbtool.py","add_hash_footer",
                              "--partition_size",str(PARTITION_SIZE),"--calc_max_image_size",cwd=tmp))
            used = PAGE + (len(payload)+PAGE-1)//PAGE*PAGE + len(TRAILER)
            require(used <= maximum, "AVB budget exceeded")
            if timed:
                report.append("Timed Linux path: " + ("raw" if args.fast else "LZ4") +
                              ". QEMU timings are instrumentation checks, not hardware predictions.")
            report.append(f"AVB body {used}/{maximum} bytes, spare {maximum-used}, "
                          f"initrd slot spare {dual.LINUX-dual.RD-len(linux.ramdisk)}")
            if args.compact:
                if linux.word:
                    run("cc","-std=c11","-O2","-Wall","-Wextra","-Werror",
                        HERE/"test-word.c","-l:liblz4.so.1","-o","test-word",cwd=tmp)
                    report.append(run("./test-word",cwd=tmp).strip())
                    report.append(f"Aligned LZ4 compressed region CRC32: {linux.crc:08x}")
                run("cc","-std=c11","-Wall","-Wextra","-Werror","-O2",
                    HERE/"test-compact.c","-o","test-compact",cwd=tmp)
                report.append(run("./test-compact",cwd=tmp).strip())
                report.append(f"LZ4 saved {linux.saved} bytes, aligned destination +{dual.FINAL:#x} before slide")
            if args.linux_r4_lp:
                report.append("Embedded Stage 4 Low-Power Linux: Stage 4 + clean PM bootargs (no *_ignore_unused), fw_devlink.sync_state=timeout, pcie_aspm.policy=powersave, unused UFS-ICE/QCE/UART disabled")
            elif args.linux_r4:
                report.append("Embedded Stage 4 Linux: Stage 3 + JEITA/charge-limit hardened SM5714/SM5440/USBPD, Iris VPU 3.0, HI1337/DW9808, Wacom/FTS/POGO fixes, s2idle")
            elif args.linux_r3:
                report.append("Embedded Stage 3 Linux: Stage 2 + QDSP6/AudioReach, 4x CS35L45 MI2S speakers, WM_ADSP protection, LPASS VA DMIC")
            elif args.linux_r2:
                report.append("Embedded Stage 2 Linux: USER_NS, Docker nftables, built-in touch & S Pen, SM5714 battery/USB-PD, SM5440 direct charger, PS5169, dual-role USB & DP")
            elif args.linux_r1:
                report.append("Embedded CONFIG_USER_NS=y, Docker nftables, built-in FTS1BA90A touch + Wacom WEZ01 S Pen, original TF release certificate")
            elif args.touch:
                if args.userns:
                    report.append("Embedded CONFIG_USER_NS=y, original TF release certificate and signed touch")
                report.append("FTS1BA90A initramfs module SHA256: " +
                              (dual.USERNS_TOUCH_SHA if args.userns else dual.TOUCH_SHA))
            report.append(run(sys.executable, "-B", HERE / "test-init.py", cwd=tmp).strip())
            report.extend([f"Linux Image 7.3.7-gts9wifi SHA256: {digest(linux.image)}",
                           f"Runtime extent {linux.runtime:#x}, DTB +{dual.DT:#x}, initrd +{dual.RD:#x}, Linux +{dual.LINUX:#x}",
                           f"DTB {len(linux.dt)} bytes, initramfs {len(linux.ramdisk)} bytes, UFS disabled",
                           "TF root mmcblk1p1, UUID check, ARM64 BusyBox, init syntax: PASS"])
        if args.menu:
            from labels import preview
            test_defs = ((["-DDUAL_BOOT"] if linux else []) +
                         (["-DRECOVERY_MENU"] if recovery else []) +
                         (["-DVIMIX_UI"] if vimix else []))
            run("cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", "-I", tmp,
                *test_defs, HERE / "test-menu.c",
                "runs.S", "labels.S", "-Wl,-z,noexecstack", "-o", "test-menu", cwd=tmp)
            bg_note = f", bg stream: {(tmp / 'bg.bin').stat().st_size} bytes" if vimix else ""
            report.append(f"{version if linux else 'v0.4'} compiled pixel runs: {(tmp / 'runs.bin').stat().st_size} bytes{bg_note}")
            report.append(run("./test-menu", cwd=tmp).strip())
            for name in ["menu", "linux", "starting"] + (["debian"] if linux else []) + (["twrp"] if recovery else []):
                preview(tmp, name)
                previews.append(name + ".png")
        report.append("QEMU raw arm64 entry, SP preserved, x0=FDT, x1-x3=0, stop before kernel body:")
        bg_px = 0xff272628 if vimix else None
        bg_ic = (1, 0x30d00800, 2, 1) if vimix else None
        for base in (0x80000000, 0x180000000):
            report.append("  baseline: " + probe(tmp, kernel, 0, base))
            sim = bg_ic if (args.menu and base == 0x80000000) else None
            report.append("  wrapped:  " + probe(tmp, payload, OFFSET, base, args.menu, icache_sim=sim, bg_pixel=bg_px))
        if args.menu:
            report.append("  wrapped:  " + probe(tmp, payload, OFFSET, 0xa8000000, True, icache_sim=bg_ic, bg_pixel=bg_px))
        if linux:
            no_ic = bg_ic if vimix else ((1, 0x30d00800, 0, 0) if linux.icache else None)
            report.append("  wrapped:  " + probe(tmp, payload, OFFSET, 0xa81a8000, True, icache_sim=no_ic, bg_pixel=bg_px))
            if linux.word:
                report.append("  CRC: " + probe(tmp,payload,OFFSET,0xa81a8000,True,reject=True,icache_sim=no_ic,bg_pixel=bg_px))
            if recovery:
                report.append("  TWRP: " + probe(tmp,payload,OFFSET,0xa81a8000,True,icache_sim=no_ic,twrp=True,bg_pixel=bg_px))
            extra_ic = 2 if vimix else 0
            extra_el = 1 if vimix else 0
            sims = {
                0xa8000000: (1, 0x30d00800, 2 + extra_ic, 1 + extra_el),
                0xa8001000: (1, 0x30d00800, 2 + extra_ic, 1 + extra_el),
                0xa81a8000: (2, 0x30c50830, 2 + extra_ic, 1 + extra_el),
                0xa81ff000: (1, 0x30d01800, 0, 1 + extra_el),
                0xaa000000: (1, 0x30d00800, 2 + extra_ic, 1 + extra_el),
            }
            for base in (0xa8000000, 0xa8001000, 0xa81a8000, 0xa81ff000, 0xaa000000):
                report.append("  TF Linux: " + probe(tmp,payload,dual.LINUX,base,True,linux,
                                                     icache_sim=sims[base] if linux.icache else None,
                                                     bg_pixel=bg_px))
        report.append("Offline tests passed. Samsung ABL, panel, keys and One UI require hardware.")
        if linux:
            report.append("Linux kernel body, real TF mount, Debian and reboot fallback were not executed.")
        sha = digest(image.read_bytes())
        report.append(f"Candidate SHA256: {sha}")
        print("\n".join(report))
        if not args.check:
            out = args.output or HERE.parent / ("out/dual-menu-"+version if linux else
                                 "out/android-menu-v0.4" if args.menu else "out/android-handoff")
            out.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=out) as stage:
                stage = Path(stage)
                shutil.copyfile(image, stage / "boot.img")
                require(digest((stage / "boot.img").read_bytes()) == sha, "Copy mismatch")
                (stage / "SHA256SUMS").write_text(f"{sha}  boot.img\n")
                (stage / "validation.txt").write_text("\n".join(report) + "\n")
                for name in previews:
                    shutil.copyfile(tmp / name, stage / name)
                for name in ("boot.img", "validation.txt", "SHA256SUMS", *previews):
                    os.replace(stage / name, out / name)


if __name__ == "__main__":
    main()
