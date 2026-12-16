#!/bin/busybox sh
# PID 1, running entirely from the embedded initramfs until switch_root.
BB=/bin/busybox
card=/dev/mmcblk1p1
expected=@TF_UUID@

fail() {
    echo "Tab S9: $1. Restarting; leave keys released for Android."
    "$BB" sync
    "$BB" sleep 3
    "$BB" reboot -f
    exit 1
}

card_id() {
    # ext4 superblock starts at byte 1024. UUID begins at offset 104.
    "$BB" dd if="$1" bs=1 skip=1128 count=16 2>/dev/null |
        "$BB" od -An -v -tx1 | "$BB" tr -d '[:space:]'
}

"$BB" mount -t devtmpfs devtmpfs /dev || fail devtmpfs
"$BB" mount -t proc proc /proc || fail proc
"$BB" mount -t sysfs sysfs /sys || fail sysfs
"$BB" mount -t tmpfs tmpfs /run || fail tmpfs
echo "Tab S9: waiting for Debian TF card"
waited=0
while [ ! -b "$card" ]; do
    [ "$waited" -lt 20 ] || fail "TF card missing"
    "$BB" sleep 1
    waited=$((waited + 1))
done
[ "$(card_id "$card")" = "$expected" ] || fail "TF card UUID mismatch"
"$BB" timeout 15 "$BB" mount -t ext4 -o rw,noatime "$card" /newroot || fail "TF mount"
[ -x /newroot/sbin/init ] || fail "Debian init missing"
[ -d "/newroot/lib/modules/$("$BB" uname -r)" ] || fail "Matching kernel modules missing"
for dir in dev proc sys run; do
    "$BB" mount -o move "/$dir" "/newroot/$dir" || fail "Moving /$dir"
done
exec /bin/busybox switch_root /newroot /sbin/init
