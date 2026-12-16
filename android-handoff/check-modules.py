"""Compare every versioned import in the TF distribution against a new build."""
from pathlib import Path
import subprocess
import sys

build = Path(sys.argv[1])
project = Path.home()/'Samsung/galaxy_tab_s9_linux'
old = project/'out/kernel-gts9wifi'
release = (build/'include/config/kernel.release').read_text().strip()
if release != '7.3.7-gts9wifi':
    raise SystemExit('Unexpected release')
modules = sorted((old/'modules-root/lib/modules'/release).rglob('*.ko'))
if len(modules) != 291:
    raise SystemExit(f'Expected 291 TF modules, got {len(modules)}')
modules.extend(Path(p) for p in sys.argv[2:])
versions = {}
for line in (build/'Module.symvers').read_text().splitlines():
    crc, name, *_ = line.split()
    versions[name] = int(crc,16)
failed = 0
imports = 0
for module in modules:
    magic = subprocess.check_output(['modinfo','-F','vermagic',module],text=True).strip()
    if magic != '7.3.7-gts9wifi SMP preempt mod_unload modversions aarch64':
        raise SystemExit(f'{module.name}: unexpected vermagic {magic}')
    symbols = subprocess.check_output(['modprobe','--show-modversions',module],text=True)
    if 'module_layout' not in symbols.split():
        raise SystemExit(f'{module.name}: no module_layout CRC')
    bad = []
    for line in symbols.splitlines():
        crc, name = line.split()
        imports += 1
        if versions.get(name) != int(crc,16):
            bad.append(name)
    if bad:
        print(module.name, len(bad), 'mismatches:', *bad[:6])
        failed += 1
print(f'{len(modules)} modules, {imports} symbol imports, {failed} incompatible modules')
sys.exit(bool(failed))
