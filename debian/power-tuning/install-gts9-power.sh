#!/bin/sh
# Install Galaxy Tab S9 (SM8550) Power, ZRAM, Android EAS/UCLAMP Scheduling & Suspend Recovery
set -eu

install -m 0755 /tmp/gts9-power /usr/local/sbin/gts9-power
install -m 0755 /tmp/gts9-power-profile-sync /usr/local/libexec/gts9-power-profile-sync

# 1. Boot-time SM8550 sync_state + EAS/UCLAMP tuning service
cat > /etc/systemd/system/gts9-power-tune.service <<'EOF'
[Unit]
Description=Apply Galaxy Tab S9 SM8550 sync_state, TEO cpuidle, and Android-style EAS/UCLAMP tuning
After=local-fs.target systemd-udev-settle.service
Before=power-profiles-daemon.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/gts9-power boot
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF

# 2. Event-driven power-profiles-daemon sync service
cat > /etc/systemd/system/gts9-power-profile-sync.service <<'EOF'
[Unit]
Description=Sync GNOME Power Profiles with Galaxy Tab S9 SM8550 CPU/GPU/UCLAMP tuning
After=power-profiles-daemon.service gts9-power-tune.service
Wants=power-profiles-daemon.service

[Service]
Type=simple
ExecStart=/usr/local/libexec/gts9-power-profile-sync
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# 3. Clean USB NCM + FunctionFS ADB recovery helper & suspend/resume hook
cat > /usr/local/sbin/gts9-usb-recover <<'EOF'
#!/bin/sh
# Cleanly teardown and rebuild the gts9 composite USB gadget (NCM + FunctionFS ADB)
# after s2idle suspend/resume or USB transport disconnect.
set -u
G=/sys/kernel/config/usb_gadget/gts9
FFS=/dev/usb-ffs/adb

[ -d "$G" ] || exit 0
echo "" > "$G/UDC" 2>/dev/null || true
rm -f "$G/configs/c.1/ffs.adb" "$G/os_desc/c.1"
echo 0 > "$G/os_desc/use" 2>/dev/null || true

systemctl stop gts9-usb-adb-hold.service gts9-adbd.service 2>/dev/null || true
sleep 0.2
umount "$FFS" 2>/dev/null || umount -l "$FFS" 2>/dev/null || true
rm -f /run/gts9-usb-adb.mount-id /run/gts9-usb-adb.holder

systemctl restart gts9-usb-adb-prepare.service 2>/dev/null || true
systemctl start gts9-adbd.service 2>/dev/null || true
systemctl start gts9-usb-adb-hold.service 2>/dev/null || true
systemctl restart gts9-usb-acm.service 2>/dev/null || true
EOF
chmod 0755 /usr/local/sbin/gts9-usb-recover

# 3b2. Prevent systemd 257 redundant user.slice cgroup freeze from eating waking KEY_POWER / SW_LID
mkdir -p /etc/systemd/system/systemd-suspend.service.d
cat > /etc/systemd/system/systemd-suspend.service.d/10-no-freeze-user-sessions.conf <<'EOF'
[Service]
Environment=SYSTEMD_SLEEP_FREEZE_USER_SESSIONS=false
EOF

# 3b3. Post-resume screen wake guard (clears Mutter PowerSaveMode=0 cleanly, zero uinput ENODEV)
cat > /usr/local/libexec/gts9-wake-screen <<'EOF'
#!/bin/sh
# Ensure GNOME Mutter clears PowerSaveMode=0 promptly on resume from s2idle.
for delay in 0.15 0.5; do
    sleep "$delay"
    su - ms -c '
        export XDG_RUNTIME_DIR=/run/user/1000
        export DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus
        busctl --user set-property org.gnome.Mutter.DisplayConfig \
            /org/gnome/Mutter/DisplayConfig org.gnome.Mutter.DisplayConfig \
            PowerSaveMode i 0
    ' >/dev/null 2>&1 || true
done
EOF
chmod 0755 /usr/local/libexec/gts9-wake-screen

mkdir -p /usr/lib/systemd/system-sleep
cat > /usr/lib/systemd/system-sleep/gts9-power-resume <<'EOF'
#!/bin/sh
case "$1" in
    pre)
        touch /run/gts9-suspending 2>/dev/null || true
        ;;
    post)
        awk '{print $1}' /proc/uptime > /run/gts9-last-resume-boot 2>/dev/null || true
        rm -f /run/gts9-suspending 2>/dev/null || true
        # Non-blocking: immediately ensure screen lights up on first wake, then apply power/USB
        systemd-run --no-block --unit=gts9-post-resume sh -c "
            /usr/local/libexec/gts9-wake-screen >/dev/null 2>&1 || true
            /usr/local/sbin/gts9-power boot >/dev/null 2>&1 || true
            sleep 2
            /usr/local/sbin/gts9-usb-recover >/dev/null 2>&1 || true
        " >/dev/null 2>&1 || true
        ;;
esac
EOF
chmod 0755 /usr/lib/systemd/system-sleep/gts9-power-resume

# 3c. NetworkManager WoWLAN (magic = 0x2) keeps ath11k in MHI M3 fast suspend/resume
mkdir -p /etc/NetworkManager/conf.d
cat > /etc/NetworkManager/conf.d/60-gts9-wowlan.conf <<'EOF'
[connection]
wifi.wake-on-wlan=0x2
EOF
chmod 644 /etc/NetworkManager/conf.d/60-gts9-wowlan.conf

# 3a. Prevent FTS1BA90A level-triggered touchscreen IRQ 195 from aborting s2idle immediately
cat > /etc/udev/rules.d/62-gts9-wakeup.rules <<'EOF'
# Prevent FTS1BA90A level-triggered touchscreen IRQ 195 from aborting s2idle immediately
ACTION=="add|change", SUBSYSTEM=="i2c", ATTR{name}=="fts1ba90a", ATTR{power/wakeup}="disabled"
EOF
chmod 644 /etc/udev/rules.d/62-gts9-wakeup.rules

# 3b. Option B: Android-style smart power-key handler & Book Cover lid (SW_LID) suspend/wake
if systemctl is-enabled --quiet gts9-power-key.service 2>/dev/null || systemctl is-active --quiet gts9-power-key.service 2>/dev/null; then
    systemctl disable --now gts9-power-key.service >/dev/null 2>&1 || true
fi
install -m 0755 /tmp/gts9-smart-pwrkey /usr/local/libexec/gts9-smart-pwrkey
cat > /etc/systemd/system/gts9-smart-pwrkey.service <<'EOF'
[Unit]
Description=Galaxy Tab S9 smart Android-style power-key handler (wake blanked screen or s2idle suspend)
After=local-fs.target systemd-logind.service

[Service]
Type=simple
ExecStart=/usr/local/libexec/gts9-smart-pwrkey
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
chmod 644 /etc/systemd/system/gts9-smart-pwrkey.service

mkdir -p /etc/systemd/logind.conf.d
cat > /etc/systemd/logind.conf.d/99-gts9-suspend.conf <<'EOF'
[Login]
HandlePowerKey=ignore
HandlePowerKeyLongPress=ignore
HandleLidSwitch=suspend
HandleLidSwitchExternalPower=suspend
HandleLidSwitchDocked=ignore
EOF
chmod 644 /etc/systemd/logind.conf.d/99-gts9-suspend.conf

# 4. Android-style ZRAM & TF-card-friendly writeback sysctl tuning
cat > /etc/default/zramswap <<'EOF'
ALGO=lzo-rle
PERCENT=50
PRIORITY=100
EOF

cat > /etc/sysctl.d/60-gts9-power.conf <<'EOF'
# Android-style ZRAM & low-wakeup TF-card writeback tuning for Galaxy Tab S9
vm.swappiness = 100
vm.page-cluster = 0
vm.dirty_writeback_centisecs = 1500
vm.dirty_expire_centisecs = 3000
vm.laptop_mode = 5
EOF
sysctl --system >/dev/null 2>&1 || true

# 5. Disable ModemManager (SM-X710 is Wi-Fi only)
if systemctl is-enabled --quiet ModemManager.service 2>/dev/null || systemctl is-active --quiet ModemManager.service 2>/dev/null; then
    systemctl disable --now ModemManager.service >/dev/null 2>&1 || true
fi

# 6. Enable & start services
systemctl daemon-reload
systemctl enable --now gts9-power-tune.service
systemctl enable --now power-profiles-daemon.service
systemctl enable --now gts9-power-profile-sync.service
systemctl restart zramswap.service

echo "GTS9_POWER_SUITE_INSTALLED_OK"
