"""Exercise PID 1 decisions on synthetic files. All device actions are stubs."""
from pathlib import Path
import subprocess
import tempfile
import dual

TEST_UUID = "0123456789abcdef" * 2


STUB = r'''
mock() {
    case "$1" in
        dd|od|tr) command "$@" ;;
        uname) echo 7.3.7-gts9wifi ;;
        insmod) echo "LOAD $*"; [ "$scenario" != touch_error ] ;;
        sleep|sync) : ;;
        reboot) echo REBOOT ;;
        mount)
            echo "MOUNT $*"
            if [ "$2" = -t ] && [ "$3" = ext4 ] && [ "$scenario" = mount_error ]; then
                return 1
            fi
            return 0 ;;
        timeout) shift 3; mock "$@" ;;
        switch_root) echo "HANDOFF $*" ;;
        *) exit 77 ;;
    esac
}
'''


def exercise(tmp, scenario):
    root = tmp/'newroot'
    card = tmp/'card'
    if scenario != 'missing':
        uuid = TEST_UUID if scenario != 'wrong' else '00'*16
        card.write_bytes(bytes(1128)+bytes.fromhex(uuid))
    if scenario != 'no_init':
        (root/'sbin').mkdir(parents=True)
        (root/'sbin/init').touch(mode=0o755)
    if scenario != 'no_modules':
        (root/'lib/modules/7.3.7-gts9wifi').mkdir(parents=True)
    touch = scenario != 'good'
    script = dual.init_script(touch, TEST_UUID).decode()
    script = (script.replace('BB=/bin/busybox','BB=mock')
              .replace('card=/dev/mmcblk1p1','card=./card')
              .replace('! -b "$card"','! -f "$card"')
              .replace('exec /bin/busybox switch_root','mock switch_root')
              .replace('/newroot','./newroot'))
    dual.check('/bin/busybox ' not in script.split('\n',1)[1], 'Unmocked BusyBox')
    r = subprocess.run(['/bin/sh','-c',STUB+script],env={'scenario':scenario,'PATH':'/usr/bin:/bin'},
                       cwd=tmp,capture_output=True,text=True,timeout=4)
    ok = scenario in ('good','touch_ok','touch_error')
    dual.check(r.stdout.count('LOAD insmod /fts1ba90a.ko') == int(touch and ok)
               and ('touchscreen module unavailable' in r.stdout) == (scenario=='touch_error'),
               'Unexpected touch load: '+r.stdout)
    dual.check(r.returncode == (0 if ok else 1) and
               ('HANDOFF switch_root ./newroot /sbin/init' in r.stdout) == ok and
               ('REBOOT' in r.stdout) != ok and
               ('MOUNT mount -t ext4' in r.stdout) == (scenario not in ('missing','wrong')),
               f'Unexpected init decision for {scenario}: {r.stdout} {r.stderr}')


for case in ('good','touch_ok','touch_error','missing','wrong','mount_error','no_init','no_modules'):
    with tempfile.TemporaryDirectory() as d:
        exercise(Path(d),case)
print("PASS: mock PID 1 card checks, missing/wrong card, mount failure, missing init/modules, optional touch success/failure, switch_root")
