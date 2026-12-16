"""Render fixed UI strings to 8-bit alpha masks at build time (Cairo + Noto)."""
import ctypes as ct
from pathlib import Path
import subprocess

HERE = Path(__file__).resolve().parent


def preview(tmp, name):
    cairo = ct.CDLL("libcairo.so.2")
    create = cairo.cairo_image_surface_create_for_data
    create.restype = ct.c_void_p
    create.argtypes = [ct.c_void_p, ct.c_int, ct.c_int, ct.c_int, ct.c_int]
    pixels = (tmp / (name + ".raw")).read_bytes()
    if len(pixels) != 2560 * 1600 * 4:
        raise ValueError("Unexpected framebuffer length")
    img = ct.c_void_p(create(pixels, 1, 2560, 1600, 2560 * 4))
    if cairo.cairo_surface_write_to_png(img, str(tmp / (name + ".png")).encode()):
        raise ValueError("Cannot write framebuffer preview")
    cairo.cairo_surface_destroy(img)


def render(tmp, dual=False, recovery=False, vimix=False):
    family = "Noto Sans CJK SC"
    match = subprocess.check_output(["fc-match", "-f", "%{family}", family], text=True)
    if family not in match:
        raise ValueError("Install fonts-noto-cjk before building the menu")
    cairo = ct.CDLL("libcairo.so.2")
    ptr, real, integer = ct.c_void_p, ct.c_double, ct.c_int

    def bind(name, result, *args):
        fn = getattr(cairo, "cairo_" + name)
        fn.restype, fn.argtypes = result, args
        return fn

    surface = bind("image_surface_create", ptr, integer, integer, integer)
    create = bind("create", ptr, ptr)
    select = bind("select_font_face", None, ptr, ct.c_char_p, integer, integer)
    font_size = bind("set_font_size", None, ptr, real)
    extents = bind("text_extents", None, ptr, ct.c_char_p, ptr)
    move = bind("move_to", None, ptr, real, real)
    draw = bind("show_text", None, ptr, ct.c_char_p)
    flush = bind("surface_flush", None, ptr)
    status = bind("status", integer, ptr)
    data = bind("image_surface_get_data", ptr, ptr)
    destroy = bind("destroy", None, ptr)
    free = bind("surface_destroy", None, ptr)

    blob = bytearray()
    lines = ['extern const unsigned char masks[] __attribute__((visibility("hidden")));']

    def label(key, text, size, bold=False):
        w, h = 1600, 144
        img = surface(2, w, h)  # CAIRO_FORMAT_A8
        ctx = create(img)
        select(ctx, family.encode(), 0, bold)
        font_size(ctx, size)
        metrics = (real * 6)()
        extents(ctx, text.encode(), metrics)
        x, y, width, height = metrics[:4]
        width, height = int(width) + 4, int(height) + 4
        if width > w or height > h:
            raise ValueError(f"Label too large: {key}")
        move(ctx, 2 - x, 2 - y)
        draw(ctx, text.encode())
        flush(img)
        if status(ctx):
            raise ValueError(f"Cannot rasterize {key}")
        raw = ct.string_at(data(img), w*h)
        lines.append(f"#define {key} (masks + {len(blob)}), {width}, {height}")
        for row in range(height):
            blob.extend(raw[row*w:row*w+width])
        destroy(ctx)
        free(img)

    def icon(key, w, h, draw_fn):
        img = surface(2, w, h)  # CAIRO_FORMAT_A8
        ctx = create(img)
        draw_fn(ctx, w, h)
        flush(img)
        if status(ctx):
            raise ValueError(f"Cannot rasterize icon {key}")
        raw = ct.string_at(data(img), w*h)
        lines.append(f"#define {key} (masks + {len(blob)}), {w}, {h}")
        blob.extend(raw)
        destroy(ctx)
        free(img)

    if vimix:
        import math
        arc = bind("arc", None, ptr, real, real, real, real, real)
        arc_neg = bind("arc_negative", None, ptr, real, real, real, real, real)
        line_to = bind("line_to", None, ptr, real, real)
        close_path = bind("close_path", None, ptr)
        fill_path = bind("fill", None, ptr)
        stroke = bind("stroke", None, ptr)
        set_lw = bind("set_line_width", None, ptr, real)
        set_cap = bind("set_line_cap", None, ptr, integer)
        set_op = bind("set_operator", None, ptr, integer)
        set_src = bind("set_source_rgba", None, ptr, real, real, real, real)

        def draw_android(ctx, w, h):
            cx, cy = w / 2.0, h * 0.66
            r = w * 0.37
            set_src(ctx, 1, 1, 1, 1)
            set_cap(ctx, 1)  # CAIRO_LINE_CAP_ROUND
            set_lw(ctx, w * 0.068)
            for s in (-1.0, 1.0):
                move(ctx, cx + s * r * 0.42, cy - r * 0.78)
                line_to(ctx, cx + s * r * 0.72, cy - r * 1.24)
                stroke(ctx)
            arc(ctx, cx, cy, r, math.pi, 0.0)
            close_path(ctx)
            fill_path(ctx)
            # Clear eyes
            set_op(ctx, 0)  # CAIRO_OPERATOR_CLEAR
            for s in (-1.0, 1.0):
                arc(ctx, cx + s * r * 0.42, cy - r * 0.36, r * 0.115, 0.0, 2 * math.pi)
                fill_path(ctx)

        def draw_debian(ctx, w, h):
            # Official Debian open-spiral swirl orientation matching Vimix/icons/debian.png
            cx, cy = w * 0.52, h * 0.48
            set_src(ctx, 1, 1, 1, 1)
            set_cap(ctx, 1)
            steps = 90
            pts = []
            for i in range(steps + 1):
                t = i / steps
                ang = 2.65 - t * 2.55 * math.pi
                rad = w * (0.07 + 0.34 * (t ** 1.05))
                x = cx + rad * math.cos(ang)
                y = cy + rad * math.sin(ang) * (1.12 if t > 0.75 else 1.0)
                pts.append((x, y, t))
            for i in range(steps):
                x0, y0, t0 = pts[i]
                x1, y1, _ = pts[i + 1]
                thick = w * (0.045 + 0.078 * math.sin(math.pi * (t0 ** 0.85)))
                set_lw(ctx, thick)
                move(ctx, x0, y0)
                line_to(ctx, x1, y1)
                stroke(ctx)

        def draw_recovery(ctx, w, h):
            # Vimix dual circular arrows recovery icon
            cx, cy = w / 2.0, h / 2.0
            r = w * 0.31
            set_src(ctx, 1, 1, 1, 1)
            set_cap(ctx, 1)
            set_lw(ctx, w * 0.105)
            for base_ang in (-math.pi * 0.62, math.pi * 0.38):
                a0 = base_ang
                a1 = base_ang + math.pi * 0.62
                arc(ctx, cx, cy, r, a0, a1)
                stroke(ctx)
                # Arrowhead at a1 pointing tangentially
                tip_x = cx + r * math.cos(a1 + 0.16)
                tip_y = cy + r * math.sin(a1 + 0.16)
                bx = cx + r * math.cos(a1 - 0.14)
                by = cy + r * math.sin(a1 - 0.14)
                nx, ny = math.cos(a1 - 0.05), math.sin(a1 - 0.05)
                wing = w * 0.155
                move(ctx, tip_x, tip_y)
                line_to(ctx, bx + nx * wing, by + ny * wing)
                line_to(ctx, bx - nx * wing, by - ny * wing)
                close_path(ctx)
                fill_path(ctx)

        from_png = bind("image_surface_create_from_png", ptr, ct.c_char_p)
        surf_status = bind("surface_status", integer, ptr)
        bg_surf = from_png(str(HERE / "vimix-bg.png").encode())
        if surf_status(bg_surf):
            raise ValueError("Cannot load vimix-bg.png")
        flush(bg_surf)
        (tmp / "vimix-bg.raw").write_bytes(ct.string_at(data(bg_surf), 2560 * 1600 * 4))
        free(bg_surf)

        icon("ICON_ANDROID", 64, 64, draw_android)
        icon("ICON_LINUX", 64, 64, draw_debian)
        icon("ICON_TWRP", 64, 64, draw_recovery)
        label("ANDROID", "Android", 46)
        label("LINUX", "Linux", 46)
        label("TWRP", "TWRP", 46)
        label("NO_KEYS", "Keys unavailable, booting automatically", 30)
        label("NOTICE", "E1  Memory map mismatch", 30)
        label("LOAD_ERROR", "E2  Invalid load address", 30)
        label("TREE_ERROR", "E3  Invalid Linux DTB", 30)
        label("IMAGE_ERROR", "E4  Linux payload check failed", 30)
        label("RECOVERY_ERROR", "E5  Failed to set recovery flag", 30)
        label("START_TF", "Booting Linux...", 34)
        label("START_TWRP", "Rebooting into TWRP...", 34)
        label("STARTING", "Booting Android...", 34)
        for second in range(1, 6):
            label(f"TIME{second}", f"Booting in {second} seconds", 34)
    else:
        label("DEVICE", "GALAXY TAB S9", 38, True)
        label("TITLE", "选择启动系统", 82 if recovery else 86, True)
        label("ANDROID", "Android", 60 if recovery else 68, True)
        label("INTERNAL", "内部存储   /   One UI", 36 if recovery else 38)
        label("LINUX", "Linux", 60 if recovery else 68, True)
        label("CARD", "TF 卡   /   Debian" if dual else "TF 卡   /   暂未接入", 36 if recovery else 38)
        if recovery:
            label("TWRP", "TWRP", 60, True)
            label("RECOVERY_SUB", "恢复模式   /   Recovery", 36)
            label("RECOVERY_ERROR", "E5  无法写入恢复模式标记，已返回手动选择", 40)
            label("START_TWRP", "正在重启进入 TWRP", 54, True)
        label("DEFAULT_OS", "默认", 34, True)
        label("KEYS", "音量 ＋ / －  选择系统          电源键  确认", 40)
        label("NO_KEYS", "按键不可用，将自动启动", 40)
        label("NOTICE", "E1  内存表不匹配，无法启动 Linux" if dual else "此版本暂不支持从 TF 卡启动 Linux", 40)
        if dual:
            label("LOAD_ERROR", "E2  加载地址超出范围或未按页对齐", 40)
            label("TREE_ERROR", "E3  Linux 设备树异常", 40)
            label("IMAGE_ERROR", "E4  Linux 内核或启动包头部异常", 40)
            label("START_TF", "正在启动 Linux", 54, True)
        label("STARTING", "正在启动 Android", 54, True)
        label("AFTER", "秒后启动 Android", 44, True)
        label("WAITING", "已取消自动启动", 44, True)
        for second in range(1, 6):
            label(f"TIME{second}", str(second), 58, True)
    (tmp / "labels.h").write_text("\n".join(lines) + "\n")
    (tmp / "labels.bin").write_bytes(blob)
    (tmp / "labels.S").write_text(
        '.section .masks,"a"\n.global masks\nmasks:\n.incbin "labels.bin"\n')
