#include "labels.h"
#include "messages.h"

#ifdef VIMIX_UI
#define BG 0x282629u
#define WHITE 0xffffffu
#define MUTED 0xccccccu
#define BLUE 0x03cedfu
#define LINE 0x3e3c40u
#define PILL_BG 0x3e3c40u
#define ITEM_FG 0xccccccu
#define AMBER 0xffca64u
#else
#define BG 0x0a111eu
#define WHITE 0xf4f8ffu
#define MUTED 0xacbed5u
#define BLUE 0x76ccffu
#define LINE 0x26364bu
#endif

static unsigned native(const struct display *d, unsigned rgb)
{
    if (d->swap) rgb = (rgb & 0xff00) | (rgb >> 16) | ((rgb & 255) << 16);
    return rgb | 0xff000000u;
}

static void rect(struct display *d, unsigned x, unsigned y, unsigned w, unsigned h, unsigned rgb)
{
    unsigned c = native(d,rgb);
    if (x >= WIDTH || w > WIDTH-x || y >= HEIGHT || h > HEIGHT-y) return;
    for (unsigned j = 0; j < h; j++) {
        pixel *row = d->base + (y+j)*d->pitch + x;
        for (unsigned i = 0; i < w; i++) row[i] = c;
    }
}

static void panel(struct display *d, unsigned x, unsigned y, unsigned w, unsigned h,
                  unsigned r, unsigned c)
{
    rect(d, x, y+r, w, h-2*r, c);
    unsigned cut = r;
    for (unsigned i = 0; i < r; i++) {
        while (cut && (r-cut+1)*(r-cut+1) + (r-i)*(r-i) <= r*r) cut--;
        rect(d, x+cut, y+i, w-2*cut, 1, c);
        rect(d, x+cut, y+h-1-i, w-2*cut, 1, c);
    }
}

#ifndef VIMIX_UI
static void dot(struct display *d, unsigned x, unsigned y, unsigned r, unsigned color)
{
    panel(d, x-r, y-r, 2*r, 2*r, r, color);
}
#endif

/* Render pre-rasterized masks on a solid background without reading VRAM. */
static void label(struct display *d, unsigned x, unsigned cy, unsigned fg, unsigned bg,
                  const unsigned char *mask, unsigned w, unsigned h)
{
    if (x >= WIDTH || w > WIDTH-x || cy < h/2 || cy-h/2+h > HEIGHT) return;
    unsigned colors[256];
    for (unsigned a = 0; a < 256; a++) {
        unsigned c = 0;
        for (unsigned shift = 0; shift <= 16; shift += 8) {
            unsigned front = (fg >> shift) & 255, back = (bg >> shift) & 255;
            c |= ((front*a + back*(255-a) + 127)/255) << shift;
        }
        colors[a] = native(d,c);
    }
    for (unsigned j = 0; j < h; j++) {
        pixel *row = d->base + (cy-h/2+j)*d->pitch + x;
        for (unsigned i = 0; i < w; i++) row[i] = colors[*mask++];
    }
}

#ifdef VIMIX_UI
static void card(struct display *d, unsigned slot, int selected)
{
    unsigned y = 540 + slot*148;
    unsigned h = 120, cy = y + 60;
    unsigned bg = selected ? PILL_BG : BG;
    unsigned fg = selected ? WHITE : ITEM_FG;
    rect(d, 768, y, 1150, h, BG);
    if (selected)
        panel(d, 768, y, 1150, h, 14, PILL_BG);
    if (slot == 0) {
        label(d, 816, cy, fg, bg, ICON_ANDROID);
        label(d, 916, cy, fg, bg, ANDROID);
    } else if (slot == 1) {
        label(d, 816, cy, fg, bg, ICON_LINUX);
        label(d, 916, cy, fg, bg, LINUX);
    } else {
        label(d, 816, cy, fg, bg, ICON_TWRP);
        label(d, 916, cy, fg, bg, TWRP);
    }
}
#else
static void card(struct display *d, unsigned slot, int selected)
{
#ifdef RECOVERY_MENU
    unsigned y = 380 + slot*230;
    unsigned h = 200, rad = 38, irad = 32;
    unsigned cy = y + 100, ty = y + 72, sy = y + 144;
#else
    unsigned y = 478 + slot*300;
    unsigned h = 260, rad = 44, irad = 38;
    unsigned cy = y + 130, ty = y + 94, sy = y + 183;
#endif
    /* Keep the large interior static. Only the border, icons and radio
     * buttons need to change on selection, even on a slow device mapping. */
    unsigned bg = 0x131f31;
    unsigned accent = selected ? BLUE : MUTED;
    panel(d, 460, y, 1640, h, rad, selected ? BLUE : LINE);
    panel(d, 466, y+6, 1628, h-12, irad, bg);
    unsigned x = 610;
    if (slot == 1) {
        /* microSD outline and contacts */
#ifdef RECOVERY_MENU
        panel(d, x-36, cy-46, 72, 92, 9, accent);
        for (unsigned i = 0; i < 24; i++)
            rect(d,x-36,cy-46+i,24-i,1,bg);
        for (unsigned i = 0; i < 4; i++) rect(d,x-8+10*i,cy-35,5,20,bg);
#else
        panel(d, x-40, cy-52, 80, 104, 10, accent);
        for (unsigned i = 0; i < 28; i++)
            rect(d,x-40,cy-52+i,28-i,1,bg);
        for (unsigned i = 0; i < 4; i++) rect(d,x-9+11*i,cy-40,6,22,bg);
#endif
        label(d, 750, ty, WHITE, bg, LINUX);
        label(d, 752, sy, MUTED, bg, CARD);
    } else if (slot == 0) {
#ifdef RECOVERY_MENU
        for (unsigned i = 0; i < 26; i++) {
            dot(d, x-23-i/2, cy-16-i, 3, accent);
            dot(d, x+23+i/2, cy-16-i, 3, accent);
        }
        dot(d, x, cy+26, 52, accent);
        rect(d, x-52, cy+26, 104, 52, bg);
        dot(d, x-22, cy+5, 5, bg);
        dot(d, x+22, cy+5, 5, bg);
#else
        for (unsigned i = 0; i < 32; i++) {
            dot(d, x-28-i/2, cy-20-i, 4, accent);
            dot(d, x+28+i/2, cy-20-i, 4, accent);
        }
        dot(d, x, cy+31, 62, accent);
        rect(d, x-62, cy+31, 124, 62, bg);
        dot(d, x-27, cy+6, 6, bg);
        dot(d, x+27, cy+6, 6, bg);
#endif
        label(d, 750, ty, WHITE, bg, ANDROID);
        label(d, 752, sy, MUTED, bg, INTERNAL);
        label(d, 1780, cy, accent, bg, DEFAULT_OS);
    }
#ifdef RECOVERY_MENU
    else {
        /* Recovery shield/toolbox with cross */
        panel(d, x-44, cy-44, 88, 88, 18, accent);
        panel(d, x-36, cy-36, 72, 72, 12, bg);
        rect(d, x-20, cy-6, 40, 12, accent);
        rect(d, x-6, cy-20, 12, 40, accent);
        label(d, 750, ty, WHITE, bg, TWRP);
        label(d, 752, sy, MUTED, bg, RECOVERY_SUB);
    }
    dot(d,1978,cy,26,accent);
    dot(d,1978,cy,20,bg);
    if (selected) dot(d,1978,cy,13,BLUE);
#else
    dot(d,1978,cy,30,accent);
    dot(d,1978,cy,24,bg);
    if (selected) dot(d,1978,cy,15,BLUE);
#endif
}
#endif

#ifndef HOST_TEST
enum { MANUAL = 6 };
#ifdef DUAL_BOOT
enum { LINUX_STARTING = 7 };
#endif
#ifdef RECOVERY_MENU
enum { RECOVERY_STARTING = 8 };
#endif
#endif
#ifdef VIMIX_UI
static void hint(struct display *d, enum message message)
{
    rect(d, 768, 1328, 1150, 72, BG);
    if (message == UNAVAILABLE) label(d, 768, 1364, AMBER, BG, NOTICE);
    else if (message == BAD_LOAD) label(d, 768, 1364, AMBER, BG, LOAD_ERROR);
    else if (message == BAD_TREE) label(d, 768, 1364, AMBER, BG, TREE_ERROR);
    else if (message == BAD_PAYLOAD) label(d, 768, 1364, AMBER, BG, IMAGE_ERROR);
    else if (message == BAD_RECOVERY) label(d, 768, 1364, AMBER, BG, RECOVERY_ERROR);
    else if (message == OFFLINE) label(d, 768, 1364, MUTED, BG, NO_KEYS);
}

static void countdown(struct display *d, unsigned seconds)
{
    if (seconds == LINUX_STARTING) {
        label(d, 768, 1280, WHITE, BG, START_TF);
        return;
    }
    if (seconds == RECOVERY_STARTING) {
        label(d, 768, 1280, WHITE, BG, START_TWRP);
        return;
    }
    if (seconds == MANUAL) return;
    if (!seconds) {
        label(d, 768, 1280, WHITE, BG, STARTING);
        return;
    }
    switch (seconds) {
    case 5: label(d, 768, 1280, MUTED, BG, TIME5); break;
    case 4: label(d, 768, 1280, MUTED, BG, TIME4); break;
    case 3: label(d, 768, 1280, MUTED, BG, TIME3); break;
    case 2: label(d, 768, 1280, MUTED, BG, TIME2); break;
    case 1: label(d, 768, 1280, MUTED, BG, TIME1); break;
    }
}

static void background(struct display *d)
{
    static unsigned raw[WIDTH * HEIGHT];
    static int loaded;
    if (!loaded) {
        FILE *f = fopen("vimix-bg.raw", "rb");
        assert(f && fread(raw, 4, WIDTH * HEIGHT, f) == WIDTH * HEIGHT);
        fclose(f);
        loaded = 1;
    }
    for (unsigned y = 0; y < HEIGHT; y++) {
        pixel *row = d->base + y * d->pitch;
        const unsigned *src = raw + y * WIDTH;
        for (unsigned x = 0; x < WIDTH; x++)
            row[x] = native(d, src[x] & 0xffffffu);
    }
}
#else
static void hint(struct display *d, enum message message)
{
    rect(d,460,1320,1640,100,BG);
    if (message == UNAVAILABLE) label(d,460,1370,0xffcb80,BG,NOTICE);
#ifdef DUAL_BOOT
    else if (message == BAD_LOAD) label(d,460,1370,0xffcb80,BG,LOAD_ERROR);
    else if (message == BAD_TREE) label(d,460,1370,0xffcb80,BG,TREE_ERROR);
    else if (message == BAD_PAYLOAD) label(d,460,1370,0xffcb80,BG,IMAGE_ERROR);
#endif
#ifdef RECOVERY_MENU
    else if (message == BAD_RECOVERY) label(d,460,1370,0xffcb80,BG,RECOVERY_ERROR);
#endif
    else if (message == OFFLINE) label(d,460,1370,MUTED,BG,NO_KEYS);
    else label(d,460,1370,MUTED,BG,KEYS);
}

static void countdown(struct display *d, unsigned seconds)
{
#ifdef DUAL_BOOT
    if (seconds == LINUX_STARTING) {
        label(d,460,1230,BLUE,BG,START_TF);
        return;
    }
#endif
#ifdef RECOVERY_MENU
    if (seconds == RECOVERY_STARTING) {
        label(d,460,1230,BLUE,BG,START_TWRP);
        return;
    }
#endif
    if (seconds == MANUAL) {
        label(d,460,1230,BLUE,BG,WAITING);
        return;
    }
    if (!seconds) {
        label(d,460,1230,BLUE,BG,STARTING);
        return;
    }
    label(d,512,1230,BLUE,BG,AFTER);
    switch (seconds) {
    case 5: label(d,460,1230,BLUE,BG,TIME5); break;
    case 4: label(d,460,1230,BLUE,BG,TIME4); break;
    case 3: label(d,460,1230,BLUE,BG,TIME3); break;
    case 2: label(d,460,1230,BLUE,BG,TIME2); break;
    case 1: label(d,460,1230,BLUE,BG,TIME1); break;
    }
}

static void background(struct display *d)
{
    rect(d,0,0,WIDTH,HEIGHT,BG);
#ifdef RECOVERY_MENU
    label(d,460,156,BLUE,BG,DEVICE);
    label(d,454,268,WHITE,BG,TITLE);
#else
    label(d,460,196,BLUE,BG,DEVICE);
    label(d,454,328,WHITE,BG,TITLE);
#endif
}
#endif
