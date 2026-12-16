/* Build host only. Encode final pixels as horizontal runs. The boot CPU
 * never rasterizes a glyph, reads back VRAM or clears an old selection. */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#define WIDTH 2560u
#define HEIGHT 1600u
typedef unsigned pixel;
struct display { pixel *base; unsigned pitch, swap; };
#include "ui.h"

static pixel image[WIDTH*HEIGHT], original[WIDTH*HEIGHT];
static unsigned char changed[WIDTH*HEIGHT];
static struct display screen = { image, WIDTH, 0 };
static FILE *data, *header;
static unsigned count;

/* Exactly the union of changing pixels for a group of mutually exclusive
 * states. Updating any member works regardless of the preceding member. */
static void compare(void)
{
    for (unsigned i = 0; i < WIDTH*HEIGHT; i++)
        changed[i] |= image[i] != original[i];
}

static void emit(const char *key, unsigned index)
{
    unsigned begin = count;
    for (unsigned y = 0; y < HEIGHT; y++) {
        for (unsigned x = 0; x < WIDTH;) {
            unsigned i = y*WIDTH + x;
            if (!changed[i]) { x++; continue; }
            unsigned n = 1;
            while (x+n < WIDTH && n < 512 && changed[i+n] && image[i+n] == image[i])
                n++;
            unsigned run[] = { (y << 21) | (x << 9) | (n-1), image[i] };
            assert(fwrite(run, sizeof(run), 1, data) == 1);
            x += n;
            count++;
        }
    }
    fprintf(header, "#define %s%u {%u,%u}\n", key, index, begin, count);
    memcpy(image, original, sizeof(image));
}

static void select_slot(unsigned slot)
{
    card(&screen, 0, slot == 0);
    card(&screen, 1, slot == 1);
#ifdef RECOVERY_MENU
    card(&screen, 2, slot == 2);
#endif
}

#ifdef VIMIX_UI
static void emit_bg(void)
{
    FILE *bg = fopen("bg.bin", "wb");
    assert(bg);
    unsigned bytes = 0;
    for (unsigned y = 0; y < HEIGHT; y++) {
        const pixel *row = image + y * WIDTH;
        unsigned x = 0;
        while (x < WIDTH) {
            unsigned c = row[x] & 0xffffffu;
            unsigned j = x + 1;
            while (j < WIDTH && (row[j] & 0xffffffu) == c) j++;
            unsigned run = j - x;
            if (run >= 3) {
                if (run <= 127) {
                    unsigned char h[4] = { run - 1, c & 255, (c >> 8) & 255, (c >> 16) & 255 };
                    assert(fwrite(h, 1, 4, bg) == 4);
                    bytes += 4;
                } else {
                    unsigned char h[6] = { 127, run & 255, run >> 8,
                                           c & 255, (c >> 8) & 255, (c >> 16) & 255 };
                    assert(fwrite(h, 1, 6, bg) == 6);
                    bytes += 6;
                }
                x = j;
            } else {
                unsigned start = x++;
                while (x < WIDTH && x - start < 128) {
                    unsigned p0 = row[x] & 0xffffffu;
                    if (x + 2 < WIDTH &&
                        (row[x + 1] & 0xffffffu) == p0 &&
                        (row[x + 2] & 0xffffffu) == p0)
                        break;
                    x++;
                }
                unsigned n = x - start;
                unsigned char tag = 127 + n;
                assert(fwrite(&tag, 1, 1, bg) == 1);
                bytes++;
                for (unsigned k = start; k < x; k++) {
                    unsigned p = row[k] & 0xffffffu;
                    unsigned char rgb[3] = { p & 255, (p >> 8) & 255, (p >> 16) & 255 };
                    assert(fwrite(rgb, 1, 3, bg) == 3);
                    bytes += 3;
                }
            }
        }
    }
    unsigned pad = (8u - (bytes & 7u)) & 7u;
    if (pad) {
        unsigned char zeros[8] = {0};
        assert(fwrite(zeros, 1, pad, bg) == pad);
    }
    assert(!fclose(bg));
    fprintf(header, "#define BG_STREAM_BYTES %uu\n", bytes);
}
#endif

int main(void)
{
    unsigned little = 1;
    assert(sizeof(unsigned) == 4 && *(unsigned char *)&little == 1);
    data = fopen("runs.bin","wb");
    header = fopen("runs.h","w");
    assert(data && header);
    background(&screen);
    select_slot(0);
    hint(&screen,NORMAL);
#ifndef VIMIX_UI
    rect(&screen,460,1150,1640,10,BLUE);
#endif
    countdown(&screen,5);
    memcpy(original,image,sizeof(image));
#ifdef VIMIX_UI
    emit_bg();
#else
    memset(changed,1,sizeof(changed));
    emit("INITIAL",0);
#endif

    memset(changed,0,sizeof(changed));
    select_slot(1);
    compare();
#ifdef RECOVERY_MENU
    select_slot(2);
    compare();
    select_slot(2);
    emit("SLOT",2);
    select_slot(1);
    emit("SLOT",1);
    emit("SLOT",0);
#else
    emit("SLOT",1);
    emit("SLOT",0);
#endif

    memset(changed,0,sizeof(changed));
    for (unsigned i = 0; i < MESSAGE_COUNT; i++) {
        hint(&screen,i);
        compare();
    }
    for (unsigned i = 0; i < MESSAGE_COUNT; i++) {
        hint(&screen,i);
        emit("HINT",i);
    }

    /* Keep the changing digit separate from the wider final message. */
    memset(changed,0,sizeof(changed));
#ifdef VIMIX_UI
    unsigned tx = 768, ty = 1244, tw = 1150, th = 72;
#else
    unsigned tx = 460, ty = 1190, tw = 1000, th = 80;
#endif
    for (unsigned i = 1; i <= 5; i++) {
        rect(&screen,tx,ty,tw,th,BG);
        countdown(&screen,i);
        compare();
    }
    for (unsigned i = 1; i <= 5; i++) {
        rect(&screen,tx,ty,tw,th,BG);
        countdown(&screen,i);
        emit("TIME_RUN",i);
    }
    /* Transitions into or out of manual mode replace the entire changing
     * part of the status text, including the old countdown suffix. */
    static const unsigned states[] = {0,MANUAL,
#ifdef DUAL_BOOT
                                      LINUX_STARTING,
#endif
#ifdef RECOVERY_MENU
                                      RECOVERY_STARTING,
#endif
    };
    for (unsigned i = 0; i < sizeof(states)/sizeof(*states); i++) {
        rect(&screen,tx,ty,tw,th,BG);
        countdown(&screen,states[i]);
        compare();
    }
    for (unsigned i = 0; i < sizeof(states)/sizeof(*states); i++) {
        rect(&screen,tx,ty,tw,th,BG);
        countdown(&screen,states[i]);
        emit("TIME_RUN",states[i]);
    }
    emit("RESUME",5);
    assert(!fclose(data));
    assert(!fclose(header));
}
