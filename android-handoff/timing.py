"""Decode the current boot's Linux-only /chosen/gts9,boot-timing property."""
from pathlib import Path
import struct
import subprocess
import sys


def decode(data):
    if len(data) not in (48,64,88):
        raise ValueError("Expected six, eight or eleven 64-bit cells")
    count = 6 if len(data)==48 else 8
    hz, *stamps = struct.unpack(f'>{count}Q', data[:count*8])
    if not 1_000_000 <= hz <= 1_000_000_000 or not stamps[0] or stamps[-1] <= stamps[0]:
        raise ValueError("Invalid counter frequency or timestamps")
    if stamps != sorted(stamps):
        raise ValueError("Out-of-order boot timestamps")
    ms = [(b-a)*1000/hz for a,b in zip(stamps, stamps[1:])]
    names = ('validate','display','prepare_image','cache','total')
    if count == 8:
        names = ('validate','display','copy_initrd','decode_lz4','copy_tail','cache','total')
    return dict(zip(names, ms+[sum(ms)]))


def decode_cpu(data):
    if len(data) != 88:
        return None
    el, before, after = struct.unpack('>3Q', data[64:88])
    return dict(el=el, sctlr_before=before, sctlr_after=after)


def fmt_sctlr(val):
    return f"{val:#010x} (M={val&1} C={(val>>2)&1} I={(val>>12)&1})"


PROPERTY = '/proc/device-tree/chosen/gts9,boot-timing'


def read_device():
    # Capture raw bytes without shell or PowerShell text conversion.
    def read(path):
        return subprocess.check_output(['adb','-s','gts9wifi-0001','exec-out','cat',path],timeout=8)
    boot_id = read('/proc/sys/kernel/random/boot_id').decode().strip()
    if read('/proc/sys/kernel/osrelease').strip() != b'7.3.7-gts9wifi':
        raise ValueError("Unexpected kernel")
    data = read(PROPERTY)
    if boot_id != read('/proc/sys/kernel/random/boot_id').decode().strip():
        raise ValueError("Boot changed during capture")
    print('Debian boot ID',boot_id)
    return data


if __name__ == '__main__':
    arg = sys.argv[1] if len(sys.argv)>1 else PROPERTY
    try:
        raw = read_device() if arg == '--adb' else Path(arg).read_bytes()
        times = decode(raw)
        cpu = decode_cpu(raw)
    except (ValueError,OSError,subprocess.SubprocessError) as exc:
        sys.exit(f'Cannot read boot timing ({exc}). Requires a timed Linux boot.')
    for name, value in times.items():
        print(f'{name:15s} {value:10.3f} ms')
    if cpu:
        el = (cpu['el'] >> 2) & 3
        print(f"{'cpu_el':15s} EL{el} ({cpu['el']:#x})")
        print(f"{'sctlr_before':15s} {fmt_sctlr(cpu['sctlr_before'])}")
        print(f"{'sctlr_after':15s} {fmt_sctlr(cpu['sctlr_after'])}")
