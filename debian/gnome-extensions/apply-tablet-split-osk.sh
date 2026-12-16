#!/bin/sh
# Apply Gboard-style (4-row split, Picture 1) and Samsung-style (5-row split, Picture 2)
# tablet layouts plus 11-column portrait layout to GJS OSK on Debian (Galaxy Tab S9).
# Usage: sh apply-tablet-split-osk.sh [gboard|samsung]
set -eu

DEFAULT_STYLE="${1:-gboard}"
EXT="/home/ms/.local/share/gnome-shell/extensions/gjsosk@vishram1123.com"

# Make 4-row layouts (like Picture 1 Gboard split) use uniform full height on row 0
# instead of shrinking q..t / y..p to 3/4 height (5+ row layouts keep compact number row).
if [ ! -f "$EXT/extension.js.orig" ]; then
    cp "$EXT/extension.js" "$EXT/extension.js.orig"
fi
python3 - <<'EOF'
from pathlib import Path
ext = Path("/home/ms/.local/share/gnome-shell/extensions/gjsosk@vishram1123.com")
js = (ext / "extension.js.orig").read_text()

# 1) Uniform full height on row 0 for 4-row tablet layouts (keep compact number row for 5+ rows)
old1 = 'currentGrid.attach(keyBtn, c, 5 + r, (("width" in keydef) ? keydef.width : 1) * 2, r == 0 ? 3 : (("height" in keydef) ? keydef.height : 1) * 4)'
new1 = 'currentGrid.attach(keyBtn, c, 5 + r, (("width" in keydef) ? keydef.width : 1) * 2, (r == 0 && currentLayout.length > 5) ? 3 : (("height" in keydef) ? keydef.height : 1) * 4)'
old2 = 'r += r == 0 ? 3 : 4'
new2 = 'r += (r == 0 && currentLayout.length > 5) ? 3 : 4'
assert old1 in js and old2 in js, "row-height anchor missing in extension.js.orig"
js = js.replace(old1, new1, 1).replace(old2, new2, 1)

# 2) Fix touch-event race for Wayland text-input-v3 & honor enable-tap-gesture == 0 (Never)
#    AND avoid 300ms stage restack relayout while keyboard is closed!
old_stack = '''                this.Keyboard.get_parent().set_child_at_index(this.Keyboard, this.Keyboard.get_parent().get_n_children() - 1);
                this.Keyboard.set_child_at_index(this.Keyboard.box, this.Keyboard.get_n_children() - 1);'''
new_stack = '''                if (this.Keyboard.opened) {
                    const _p = this.Keyboard.get_parent();
                    if (_p && _p.get_last_child() !== this.Keyboard)
                        _p.set_child_at_index(this.Keyboard, _p.get_n_children() - 1);
                }'''
assert old_stack in js, "stack anchor missing in extension.js.orig"
js = js.replace(old_stack, new_stack, 1)

old_open = 'if (!this.Keyboard.openedFromButton && this.lastInputMethod) {'
new_open = 'if (!this.Keyboard.openedFromButton && this.lastInputMethod && (this.settings.get_boolean("indicator-enabled") ? this.settings.get_int("enable-tap-gesture") : 0) !== 0) {'
assert old_open in js, "openInterval anchor missing in extension.js.orig"
js = js.replace(old_open, new_open, 1)

old_tap = '''        this.tapConnect = global.stage.connect("event", (_actor, event) => {
            if (event.type() !== 4 && event.type() !== 5) {
                this.lastInputMethod = [false, event.type() >= 9 && event.type() <= 12, true][this.settings.get_boolean("indicator-enabled") ? this.settings.get_int("enable-tap-gesture") : 0]
            }
        })'''
new_tap = '''        this.tapConnect = global.stage.connect("event", (_actor, event) => {
            const t = event.type();
            if (t !== Clutter.EventType.TOUCH_BEGIN && t !== Clutter.EventType.TOUCH_END &&
                t !== Clutter.EventType.BUTTON_PRESS && t !== Clutter.EventType.BUTTON_RELEASE)
                return;
            const mode = this.settings.get_boolean("indicator-enabled") ? this.settings.get_int("enable-tap-gesture") : 0;
            if (mode === 0) {
                this.lastInputMethod = false;
                return;
            }
            if (t === Clutter.EventType.TOUCH_BEGIN || t === Clutter.EventType.TOUCH_END) {
                this.lastInputMethod = true;
            } else {
                const src = event.get_source_device ? event.get_source_device() : null;
                const devType = src ? src.get_device_type() : null;
                const isTouchOrPen = (
                    devType === Clutter.InputDeviceType.TOUCHSCREEN_DEVICE ||
                    devType === Clutter.InputDeviceType.PEN_DEVICE ||
                    devType === Clutter.InputDeviceType.TABLET_DEVICE
                );
                this.lastInputMethod = (mode === 2) || isTouchOrPen;
            }
        })'''
assert old_tap in js, "tapConnect anchor missing in extension.js.orig"
js = js.replace(old_tap, new_tap, 1)

old_maybe = 'let lastInputMethod = [e.type() == 11, e.type() == 11, e.type() == 7 || e.type() == 11][this.settings.get_boolean("indicator-enabled") ? this.settings.get_int("enable-tap-gesture") : 0]'
new_maybe = 'const _tapMode = this.settings.get_boolean("indicator-enabled") ? this.settings.get_int("enable-tap-gesture") : 0; const _evType = e.type(); let lastInputMethod = [false, _evType === Clutter.EventType.TOUCH_BEGIN, _evType === Clutter.EventType.BUTTON_PRESS || _evType === Clutter.EventType.TOUCH_BEGIN][_tapMode]'
assert old_maybe in js, "maybeHandleEvent anchor missing in extension.js.orig"
js = js.replace(old_maybe, new_maybe, 1)

(ext / "extension.js").write_text(js)
print("GJS_OSK_JS_PATCHED_OK")
EOF
chown ms:ms "$EXT/extension.js"

# Ensure light/dark tablet keycap styling is applied
if [ -f "$EXT/stylesheet.css.orig" ]; then
    python3 - <<'EOF'
from pathlib import Path

ext = Path("/home/ms/.local/share/gnome-shell/extensions/gjsosk@vishram1123.com")
css = (ext / "stylesheet.css.orig").read_text()

old_head = """.regular:pressed {
     background-color: rgba(255, 255, 255, 0.2);
     color: white;
     border: 0;
}

.inverted:pressed {
     background-color: rgba(0, 0, 0, 0.2);
     color: black;
     border: 0;
}

.regular {
     background-color: rgba(255, 255, 255, 0.05);
     color: white;
}

.inverted {
     background-color: rgba(0, 0, 0, 0.05);
     color: black;
}"""

new_head = """.regular:pressed {
     background-color: rgba(255, 255, 255, 0.34);
     color: #ffffff;
     border: 0;
}

.inverted:pressed {
     background-color: rgba(185, 194, 206, 0.96);
     color: #111315;
     border: 0;
}

.regular {
     background-color: rgba(255, 255, 255, 0.14);
     color: #f4f6f8;
}

.inverted {
     background-color: rgba(255, 255, 255, 0.94);
     color: #1c1e21;
}

.moveHandle.inverted {
     background-color: rgba(0, 0, 0, 0.07);
}

.moveHandle.regular {
     background-color: rgba(255, 255, 255, 0.08);
}"""

if old_head in css:
    (ext / "stylesheet.css").write_text(css.replace(old_head, new_head, 1))
EOF
    chown ms:ms "$EXT/stylesheet.css"
fi

su - ms -c "DEFAULT_STYLE='$DEFAULT_STYLE' python3 - <<'PYEOF'
import json, subprocess, os

style = os.environ.get('DEFAULT_STYLE', 'gboard')
env = os.environ.copy()
env['XDG_RUNTIME_DIR'] = '/run/user/1000'
env['DBUS_SESSION_BUS_ADDRESS'] = 'unix:path=/run/user/1000/bus'
schemadir = '/home/ms/.local/share/gnome-shell/extensions/gjsosk@vishram1123.com/schemas'

def k(code, width=None, height=None):
    d = {'key': code}
    if width is not None:
        d['width'] = width
    if height is not None:
        d['height'] = height
    return d

def sp(width):
    return {'width': width}

SPLIT = {'split': True}

# Custom 0 (idx 10): Samsung One UI 5-row Split Tablet (Picture 2) - 6.0 left + 6.0 right
samsung_split = [
    # Row 0 (number row): 1 2 3 4 5 | 6 7 8 9 0 Del
    [k('AE01'), k('AE02'), k('AE03'), k('AE04'), k('AE05'), sp(1),
     SPLIT,
     k('AE06'), k('AE07'), k('AE08'), k('AE09'), k('AE10'), k('DELE')],
    # Row 1: q w e r t | y u i o p Backspace
    [sp(0.5), k('AD01'), k('AD02'), k('AD03'), k('AD04'), k('AD05'), sp(0.5),
     SPLIT,
     k('AD06'), k('AD07'), k('AD08'), k('AD09'), k('AD10'), k('BKSP')],
    # Row 2: a s d f g | h j k l Enter
    [sp(1), k('AC01'), k('AC02'), k('AC03'), k('AC04'), k('AC05'),
     SPLIT,
     sp(0.5), k('AC06'), k('AC07'), k('AC08'), k('AC09'), k('RTRN', 1.5)],
    # Row 3: Shift z x c v | b n m , . Shift
    [k('LFSH', 1.5), k('AB01'), k('AB02'), k('AB03'), k('AB04'), sp(0.5),
     SPLIT,
     k('AB05'), k('AB06'), k('AB07'), k('AB08'), k('AB09'), k('RTSH')],
    # Row 4: Ctrl Alt Tab Space | Space / Left Right
    [k('LCTL'), k('LALT'), k('TAB'), k('SPCE', 3),
     SPLIT,
     k('SPCE', 3), k('AB10'), k('LEFT'), k('RGHT')],
    {'split': True, 'settings': True, 'close': True}
]

# Custom 1 (idx 11): Gboard 4-row Split Tablet (Picture 1) - 5.0 left + 5.0 right
# Note: duplicates g & v on right half just like Gboard split keyboard
gboard_split = [
    # Row 0: q w e r t | y u i o p
    [k('AD01'), k('AD02'), k('AD03'), k('AD04'), k('AD05'),
     SPLIT,
     k('AD06'), k('AD07'), k('AD08'), k('AD09'), k('AD10')],
    # Row 1: a s d f g | g h j k l
    [k('AC01'), k('AC02'), k('AC03'), k('AC04'), k('AC05'),
     SPLIT,
     k('AC05'), k('AC06'), k('AC07'), k('AC08'), k('AC09')],
    # Row 2: Shift z x c v | v b n m Backspace
    [k('LFSH'), k('AB01'), k('AB02'), k('AB03'), k('AB04'),
     SPLIT,
     k('AB04'), k('AB05'), k('AB06'), k('AB07'), k('BKSP')],
    # Row 3: Ctrl , Space | Space . Enter
    [k('LCTL'), k('AB08'), k('SPCE', 3),
     SPLIT,
     k('SPCE', 3), k('AB09'), k('RTRN')],
    {'split': True, 'settings': True, 'close': True}
]

# Custom 2 (idx 12): Portrait 11-column compact tablet layout
portrait = [
    [k('AE01'), k('AE02'), k('AE03'), k('AE04'), k('AE05'),
     k('AE06'), k('AE07'), k('AE08'), k('AE09'), k('AE10'), k('AE11')],
    [k('AD01'), k('AD02'), k('AD03'), k('AD04'), k('AD05'),
     k('AD06'), k('AD07'), k('AD08'), k('AD09'), k('AD10'), k('BKSP')],
    [k('AC01'), k('AC02'), k('AC03'), k('AC04'), k('AC05'),
     k('AC06'), k('AC07'), k('AC08'), k('AC09'), k('RTRN', 2)],
    [k('LFSH'), k('AB01'), k('AB02'), k('AB03'), k('AB04'),
     k('AB05'), k('AB06'), k('AB07'), k('AB08'), k('AB09'), k('AB10')],
    [k('ESC'), k('LCTL'), k('AC10'), k('SPCE', 4), k('AC11'),
     k('LEFT'), [k('UP', 1, 0.5), k('DOWN', 1, 0.5)], k('RGHT')],
    {'split': False, 'settings': True, 'close': True}
]

def check_split(name, layout, lw, rw):
    for ri, row in enumerate(layout[:-1]):
        idx = row.index(SPLIT)
        l = sum(x.get('width', 1) for x in row[:idx])
        r = sum(x.get('width', 1) for x in row[idx+1:])
        assert abs(l - lw) < 1e-6 and abs(r - rw) < 1e-6, f'{name} row {ri}: {l}/{r} != {lw}/{rw}'

check_split('samsung_split', samsung_split, 6.0, 6.0)
check_split('gboard_split', gboard_split, 5.0, 5.0)

custom_val = json.dumps([json.dumps(samsung_split), json.dumps(gboard_split), json.dumps(portrait)])

def gset(key, val):
    subprocess.run(
        ['gsettings', '--schemadir', schemadir, 'set', 'org.gnome.shell.extensions.gjsosk', key, str(val)],
        env=env, check=True
    )

gset('custom-layout', custom_val)
if style == 'gboard':
    gset('layout-landscape', 11)
    gset('landscape-width-percent', 66)
    gset('landscape-height-percent', 42)
    gset('font-size-px', 16)
else:
    gset('layout-landscape', 10)
    gset('landscape-width-percent', 76)
    gset('landscape-height-percent', 46)
    gset('font-size-px', 15)

gset('layout-portrait', 12)
gset('portrait-width-percent', 98)
gset('portrait-height-percent', 33)
gset('outer-spacing-px', 8)
gset('snap-spacing-px', 6)
gset('border-spacing-px', 3)
gset('round-key-corners', 'true')
gset('play-sound', 'false')
gset('key-repeat-rate', 65)
gset('background-r', 226.0)
gset('background-g', 229.0)
gset('background-b', 234.0)
gset('background-a', 0.96)
gset('background-r-dark', 30.0)
gset('background-g-dark', 32.0)
gset('background-b-dark', 36.0)
gset('background-a-dark', 0.96)
print('SPLIT_TABLET_LAYOUTS_OK:', style)
PYEOF"

su - ms -c 'XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus gnome-extensions disable gjsosk@vishram1123.com' || true
sleep 1
su - ms -c 'XDG_RUNTIME_DIR=/run/user/1000 DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus gnome-extensions enable gjsosk@vishram1123.com'
