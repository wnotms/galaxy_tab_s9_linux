import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';

let EdgeDragActionMod = null;
try {
    EdgeDragActionMod = await import('resource:///org/gnome/shell/ui/edgeDragAction.js');
} catch (_e) {
    EdgeDragActionMod = null;
}

const POGO_DRIVER_DIR = '/sys/bus/i2c/drivers/samsung-pogo-keyboard';
const GJSOSK_SCHEMA_DIR = `${GLib.get_home_dir()}/.local/share/gnome-shell/extensions/gjsosk@vishram1123.com/schemas`;
const GJSOSK_SCHEMA_ID = 'org.gnome.shell.extensions.gjsosk';
const GJSOSK_IND_SCHEMA_ID = 'org.gnome.shell.extensions.gjsosk.indicator';

const KEY_LEFTALT = 56;
const KEY_LEFT = 105;
const BACK_TRIGGER_PX = 36;
const KBD_POLL_INTERVAL_MS = 2500;
const FCITX_POLL_INTERVAL_MS = 350;
const TOUCH_WINDOW_US = 3500000;

const PILL_STYLE_IDLE =
    'background-color: rgba(32, 34, 38, 0.78); color: #ffffff; ' +
    'font-size: 24px; font-weight: bold; width: 44px; height: 44px; ' +
    'border-radius: 22px; text-align: center; padding-top: 6px;';
const PILL_STYLE_READY =
    'background-color: rgba(53, 132, 228, 0.94); color: #ffffff; ' +
    'font-size: 24px; font-weight: bold; width: 44px; height: 44px; ' +
    'border-radius: 22px; text-align: center; padding-top: 6px;';

const INTERNAL_KBD_TOKENS = [
    'pmic_',
    'gpio-keys',
    'fts1ba90a',
    'wacom',
    'headset jack',
    'book cover keyboard',
    'virtual',
    'meta-virtual',
    'clutter',
    'xtest',
    'power button',
    'gjs-osk',
];

export default class Gts9TabletUxExtension extends Extension {
    enable() {
        this._gestures = [];
        this._pill = null;
        this._pillReady = null;
        this._pillSide = null;
        this._virtualKbd = null;
        this._pollId = null;
        this._fcitxPollId = null;
        this._seatAddedId = 0;
        this._seatRemovedId = 0;
        this._stageEventId = 0;
        this._pogoFile = null;
        this._pogoReadInFlight = false;
        this._pogoConnected = false;
        this._lastPhysKbd = null;
        this._lastTouchUs = 0;
        this._lastFcitxFocused = false;
        this._fcitxInFlight = false;
        this._oskOpenedByFcitx = false;
        this._oskSettings = null;
        this._oskIndSettings = null;
        this._enabled = true;

        this._initOskSettings();
        this._resolvePogoFile();
        this._initKeyboardWatcher();
        this._initFcitxFocusWatcher();
        this._initEdgeBackGestures();
    }

    disable() {
        this._enabled = false;

        if (this._pollId) {
            GLib.source_remove(this._pollId);
            this._pollId = null;
        }
        if (this._fcitxPollId) {
            GLib.source_remove(this._fcitxPollId);
            this._fcitxPollId = null;
        }
        if (this._stageEventId) {
            global.stage.disconnect(this._stageEventId);
            this._stageEventId = 0;
        }

        const seat = Clutter.get_default_backend().get_default_seat();
        if (this._seatAddedId) {
            seat.disconnect(this._seatAddedId);
            this._seatAddedId = 0;
        }
        if (this._seatRemovedId) {
            seat.disconnect(this._seatRemovedId);
            this._seatRemovedId = 0;
        }

        for (const g of this._gestures) {
            try {
                global.stage.remove_action(g);
            } catch (_e) {
            }
        }
        this._gestures = [];

        if (this._pill) {
            this._pill.destroy();
            this._pill = null;
        }

        this._pillReady = null;
        this._pillSide = null;
        this._pogoFile = null;
        this._pogoReadInFlight = false;
        this._virtualKbd = null;
        this._oskSettings = null;
        this._oskIndSettings = null;
        this._lastPhysKbd = null;
        this._lastFcitxFocused = false;
        this._fcitxInFlight = false;
        this._oskOpenedByFcitx = false;
    }

    _initOskSettings() {
        try {
            const schemaDir = Gio.File.new_for_path(GJSOSK_SCHEMA_DIR);
            if (!schemaDir.query_exists(null))
                return;
            const source = Gio.SettingsSchemaSource.new_from_directory(
                GJSOSK_SCHEMA_DIR,
                Gio.SettingsSchemaSource.get_default(),
                false
            );
            const schema = source.lookup(GJSOSK_SCHEMA_ID, false);
            if (schema)
                this._oskSettings = new Gio.Settings({ settings_schema: schema });
            const indSchema = source.lookup(GJSOSK_IND_SCHEMA_ID, false);
            if (indSchema)
                this._oskIndSettings = new Gio.Settings({ settings_schema: indSchema });
        } catch (e) {
            console.warn(`gts9-tablet-ux: cannot load GJS-OSK settings: ${e.message}`);
        }
    }

    _resolvePogoFile() {
        try {
            const dir = Gio.File.new_for_path(POGO_DRIVER_DIR);
            if (!dir.query_exists(null))
                return;
            const en = dir.enumerate_children('standard::name', Gio.FileQueryInfoFlags.NONE, null);
            let info;
            while ((info = en.next_file(null)) !== null) {
                const name = info.get_name();
                if (name.endsWith('-002a')) {
                    this._pogoFile = Gio.File.new_for_path(`${POGO_DRIVER_DIR}/${name}/rearm`);
                    break;
                }
            }
            en.close(null);
        } catch (_e) {
        }
    }

    _pollPogoAsync() {
        if (!this._enabled || this._pogoReadInFlight)
            return;
        if (!this._pogoFile)
            this._resolvePogoFile();
        if (!this._pogoFile) {
            this._pogoConnected = false;
            this._applyOskMode();
            return;
        }
        this._pogoReadInFlight = true;
        this._pogoFile.load_contents_async(null, (file, res) => {
            this._pogoReadInFlight = false;
            if (!this._enabled)
                return;
            try {
                const [ok, bytes] = file.load_contents_finish(res);
                if (ok) {
                    const text = new TextDecoder().decode(bytes);
                    this._pogoConnected = /(^|\n)connect=1(\n|$)/.test(text);
                } else {
                    this._pogoConnected = false;
                }
            } catch (_e) {
                this._pogoConnected = false;
            }
            this._applyOskMode();
        });
    }

    _hasExternalKeyboard() {
        try {
            const seat = Clutter.get_default_backend().get_default_seat();
            for (const dev of seat.list_devices()) {
                if (dev.get_device_type() !== Clutter.InputDeviceType.KEYBOARD_DEVICE)
                    continue;
                const name = (dev.get_device_name() || '').toLowerCase();
                if (!name)
                    continue;
                if (INTERNAL_KBD_TOKENS.some(tok => name.includes(tok)))
                    continue;
                return true;
            }
        } catch (_e) {
        }
        return false;
    }

    _applyOskMode() {
        if (!this._oskSettings)
            this._initOskSettings();
        if (!this._oskSettings)
            return;

        const hasPhys = this._pogoConnected || this._hasExternalKeyboard();
        if (hasPhys === this._lastPhysKbd)
            return;

        this._lastPhysKbd = hasPhys;
        const targetMode = hasPhys ? 0 : 1;
        if (this._oskSettings.get_int('enable-tap-gesture') !== targetMode)
            this._oskSettings.set_int('enable-tap-gesture', targetMode);

        if (hasPhys) {
            this._oskOpenedByFcitx = false;
            if (this._oskIndSettings && this._oskIndSettings.get_boolean('keyboard-visible'))
                this._oskIndSettings.set_boolean('keyboard-visible', false);
        }
    }

    _initKeyboardWatcher() {
        const seat = Clutter.get_default_backend().get_default_seat();
        this._seatAddedId = seat.connect('device-added', () => this._applyOskMode());
        this._seatRemovedId = seat.connect('device-removed', () => this._applyOskMode());
        this._pollPogoAsync();
        this._pollId = GLib.timeout_add(GLib.PRIORITY_LOW, KBD_POLL_INTERVAL_MS, () => {
            this._pollPogoAsync();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _initFcitxFocusWatcher() {
        this._stageEventId = global.stage.connect('event', (_actor, event) => {
            const t = event.type();
            if (t === Clutter.EventType.TOUCH_BEGIN) {
                this._lastTouchUs = GLib.get_monotonic_time();
                return Clutter.EVENT_PROPAGATE;
            }
            if (t === Clutter.EventType.BUTTON_PRESS) {
                const src = event.get_source_device ? event.get_source_device() : null;
                const devType = src ? src.get_device_type() : null;
                if (devType === Clutter.InputDeviceType.TOUCHSCREEN_DEVICE ||
                    devType === Clutter.InputDeviceType.PEN_DEVICE ||
                    devType === Clutter.InputDeviceType.TABLET_DEVICE) {
                    this._lastTouchUs = GLib.get_monotonic_time();
                } else {
                    this._lastTouchUs = 0;
                }
            }
            return Clutter.EVENT_PROPAGATE;
        });

        this._fcitxPollId = GLib.timeout_add(GLib.PRIORITY_LOW, FCITX_POLL_INTERVAL_MS, () => {
            this._pollFcitxFocus();
            return GLib.SOURCE_CONTINUE;
        });
    }

    _pollFcitxFocus() {
        if (!this._enabled || this._fcitxInFlight || !this._oskIndSettings)
            return;
        if (this._lastPhysKbd !== false) {
            this._lastFcitxFocused = false;
            return;
        }

        // Only query fcitx5 shortly after a touch/pen tap, or while tracking an active focus/open OSK.
        const nowUs = GLib.get_monotonic_time();
        const recentTouch = (nowUs - this._lastTouchUs) <= TOUCH_WINDOW_US;
        if (!recentTouch && !this._lastFcitxFocused && !this._oskOpenedByFcitx)
            return;

        this._fcitxInFlight = true;
        Gio.DBus.session.call(
            'org.fcitx.Fcitx5',
            '/controller',
            'org.fcitx.Fcitx.Controller1',
            'State',
            null,
            GLib.VariantType.new('(i)'),
            Gio.DBusCallFlags.NONE,
            250,
            null,
            (conn, res) => {
                this._fcitxInFlight = false;
                if (!this._enabled || !this._oskIndSettings || this._lastPhysKbd !== false)
                    return;
                try {
                    const reply = conn.call_finish(res);
                    const [state] = reply.deepUnpack();
                    const focused = state > 0;
                    const stillRecentTouch = (GLib.get_monotonic_time() - this._lastTouchUs) <= TOUCH_WINDOW_US;

                    if (focused && !this._lastFcitxFocused) {
                        if (stillRecentTouch && !this._oskIndSettings.get_boolean('keyboard-visible')) {
                            this._oskOpenedByFcitx = true;
                            this._oskIndSettings.set_boolean('keyboard-visible', true);
                        }
                    } else if (!focused && this._lastFcitxFocused) {
                        if (this._oskOpenedByFcitx && this._oskIndSettings.get_boolean('keyboard-visible'))
                            this._oskIndSettings.set_boolean('keyboard-visible', false);
                        this._oskOpenedByFcitx = false;
                    } else if (focused && !this._oskIndSettings.get_boolean('keyboard-visible')) {
                        this._oskOpenedByFcitx = false;
                    }
                    this._lastFcitxFocused = focused;
                } catch (_e) {
                }
            }
        );
    }

    _ensurePill() {
        if (this._pill)
            return this._pill;
        this._pill = new St.Label({
            text: '\u2039',
            reactive: false,
            visible: false,
            style: PILL_STYLE_IDLE,
        });
        this._pillReady = false;
        this._pillSide = St.Side.LEFT;
        Main.uiGroup.add_child(this._pill);
        return this._pill;
    }

    _showPill(side, progress) {
        const pill = this._ensurePill();
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor)
            return;

        const ready = progress >= BACK_TRIGGER_PX;
        const offset = Math.min(Math.max(progress * 0.55, 8), 52);
        const [, pointerY] = global.get_pointer();
        const y = Math.round(Math.min(
            Math.max(pointerY - 22, monitor.y + 80),
            monitor.y + monitor.height - 124
        ));
        const x = side === St.Side.LEFT
            ? Math.round(monitor.x + offset - 22)
            : Math.round(monitor.x + monitor.width - offset - 22);

        if (this._pillSide !== side) {
            this._pillSide = side;
            pill.text = side === St.Side.LEFT ? '\u2039' : '\u203a';
        }
        if (this._pillReady !== ready) {
            this._pillReady = ready;
            pill.set_style(ready ? PILL_STYLE_READY : PILL_STYLE_IDLE);
        }
        pill.set_position(x, y);
        pill.opacity = Math.min(255, Math.round(110 + progress * 3));
        if (!pill.visible) {
            pill.show();
            Main.uiGroup.set_child_above_sibling(pill, null);
        }
    }

    _hidePill() {
        if (!this._pill || !this._pill.visible)
            return;
        this._pill.ease({
            opacity: 0,
            duration: 120,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onComplete: () => {
                if (this._pill)
                    this._pill.hide();
            },
        });
    }

    _emitBackKey() {
        try {
            if (Main.actionMode === Shell.ActionMode.OVERVIEW && Main.overview.visible) {
                Main.overview.hide();
                return;
            }
            if (!this._virtualKbd) {
                const seat = Clutter.get_default_backend().get_default_seat();
                this._virtualKbd = seat.create_virtual_device(
                    Clutter.InputDeviceType.KEYBOARD_DEVICE
                );
            }
            const t = GLib.get_monotonic_time();
            this._virtualKbd.notify_key(t, KEY_LEFTALT, Clutter.KeyState.PRESSED);
            this._virtualKbd.notify_key(t, KEY_LEFT, Clutter.KeyState.PRESSED);
            this._virtualKbd.notify_key(t, KEY_LEFT, Clutter.KeyState.RELEASED);
            this._virtualKbd.notify_key(t, KEY_LEFTALT, Clutter.KeyState.RELEASED);
        } catch (e) {
            console.warn(`gts9-tablet-ux: failed to emit Back shortcut: ${e.message}`);
        }
    }

    _addEdgeGesture(side, name) {
        const allowedModes = Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW;

        if (EdgeDragActionMod && typeof EdgeDragActionMod.EdgeDragAction === 'function') {
            const action = new EdgeDragActionMod.EdgeDragAction(side, allowedModes);

            action.connect('progress', (_a, progress) => {
                this._showPill(side, progress);
            });

            action.connect('activated', () => {
                this._hidePill();
                this._emitBackKey();
            });

            action.connect('gesture-cancel', () => {
                this._hidePill();
                return Clutter.EVENT_PROPAGATE;
            });

            global.stage.add_action_full(name, Clutter.EventPhase.CAPTURE, action);
            this._gestures.push(action);
            return;
        }

        if (typeof Shell.EdgeDragGesture === 'function') {
            const gesture = new Shell.EdgeDragGesture({ name, side });
            let lastProgress = 0;

            gesture.connect('may-recognize', () => Boolean(allowedModes & Main.actionMode));
            gesture.connect('progress', (_g, progress) => {
                lastProgress = progress;
                this._showPill(side, progress);
            });
            gesture.connect('end', () => {
                const shouldFire = lastProgress >= BACK_TRIGGER_PX;
                lastProgress = 0;
                this._hidePill();
                if (shouldFire)
                    this._emitBackKey();
            });
            gesture.connect('cancel', () => {
                lastProgress = 0;
                this._hidePill();
                return Clutter.EVENT_PROPAGATE;
            });

            global.stage.add_action(gesture);
            this._gestures.push(gesture);
            return;
        }

        console.warn('gts9-tablet-ux: neither EdgeDragAction nor Shell.EdgeDragGesture is available');
    }

    _initEdgeBackGestures() {
        this._addEdgeGesture(St.Side.LEFT, 'gts9-edge-back-left');
        this._addEdgeGesture(St.Side.RIGHT, 'gts9-edge-back-right');
    }
}
