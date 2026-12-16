"""Read-only checks. No builds, network access or device operations."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'bootloader'))
import build
import dual

target = sys.argv[1]
source, dtb, bb = map(Path, sys.argv[2:])
errors = []


def check(label, test):
    try:
        if not test():
            errors.append(label)
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        errors.append(f'{label}: {exc}')


def tools(names):
    for name in names.split():
        check(f'missing {name}', lambda: shutil.which(name))


def pinned(file, expected):
    check(f'wrong hash: {file}', lambda: dual.sha(Path(file).read_bytes()) == expected)


def output(*args):
    return subprocess.check_output(args, text=True).strip()


tools('flock sha256sum')
if target in ('doctor', 'all', 'kernel'):
    tools('git tar make cc clang ld.lld llvm-ar llvm-objcopy llvm-nm ccache flex bison openssl pahole bc perl')
    check('clang version differs from R4 config',
          lambda: output('clang', '--version').splitlines()[0] == 'Ubuntu clang version 21.1.8 (6ubuntu1)')
    check('pahole v1.31 required', lambda: output('pahole', '--version') == 'v1.31')
    check('JOBS must be positive', lambda: int(os.getenv('JOBS', '10')) > 0)
    if os.getenv('LINUX_GIT'):
        check('missing LINUX_GIT', lambda: Path(os.environ['LINUX_GIT']).is_dir())
    pinned('kernel/build.x509', '27ab3a3b26b611d97d34f1ae46557fa5b7436c16d1a11aaff2593cbf05824986')
    pinned('kernel/tf-release.x509', '1b8259ad603a4aee713823f69135131fc267a033b4ea240c1d8cc39f6fde3eb7')
    pinned('kernel/configs/linux-7.3.7-r4.config', '945382429e2f44c7005b0a81bf7cf07f3ecc311c0613fa9628043ea5413a1f36')

if target != 'kernel':
    tools('cc aarch64-linux-gnu-gcc aarch64-linux-gnu-as aarch64-linux-gnu-ld aarch64-linux-gnu-objcopy qemu-aarch64 cpio fdtget fdtput fc-match')
    for lib in ('libcairo.so.2', 'liblz4.so.1'):
        check(lib, lambda: ctypes.CDLL(lib))
    check('Noto Sans CJK SC', lambda: 'Noto Sans CJK SC' in output('fc-match', '-f', '%{family}', 'Noto Sans CJK SC'))
    check('TF UUID', dual.card_uuid)
    check(f'original boot image {source}', lambda: build.read_source(source))
    check(f'Android DTB {dtb}', lambda: output('fdtget', '-t', 'x', dtb, '/reserved-memory/uh_guest_region', 'reg') == '0 b1000000 0 3600000')
    pinned('initramfs/cmdline.txt', dual.PINS['cmdline.txt'])
    pinned('tools/avbtool.py', 'e5a664a38db623da00f080219bc0ee60a640a9dc4a872803616fae4938ac749b')
    pinned('tools/unpack_bootimg.py', 'a9d260978a63bd06a24b6347e7dee8a28ff96639793caea15dff6aa491316308')
    if bb.exists():
        pinned(bb, dual.BUSYBOX)
    else:
        print('BusyBox will be downloaded on build.')
        tools('curl dpkg-deb')
    if target in ('boot', 'check'):
        pinned(dual.LINUX_R4_DIR/'Image', dual.LINUX_R4_IMAGE_SHA)
        pinned(dual.LINUX_R4_DIR/'sm8550-samsung-gts9wifi.dtb', dual.LINUX_R4_DTB_SHA)
        check('missing R4 config', lambda: (dual.LINUX_R4_DIR/'config').is_file())
    if target == 'check':
        check('missing release image', lambda: Path('out/release/boot.img').is_file())

if errors:
    sys.exit('\n'.join(f'ERROR: {msg}' for msg in errors))
print(f'Input checks passed ({target})')
