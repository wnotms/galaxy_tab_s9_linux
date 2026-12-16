#include "runs.h"

struct span { unsigned xylen, argb; };
struct patch { unsigned begin, end; };
extern const struct span spans[] __attribute__((visibility("hidden")));
#include "messages.h"
enum { MANUAL = 6 };
#ifdef DUAL_BOOT
enum { LINUX_STARTING = 7 };
#endif
#ifdef RECOVERY_MENU
enum { RECOVERY_STARTING = 8 };
#endif

static unsigned native(const struct display *d, unsigned c)
{
    if (!d->swap) return c;
    return (c & 0xff00ff00) | ((c >> 16) & 255) | ((c & 255) << 16);
}

static void fill(pixel *p, unsigned n, unsigned c)
{
#ifdef HOST_TEST
    writes += n;
#elif defined(__aarch64__)
    /* ABL enters with translation off. Only use naturally aligned stores.
     * Avoid single-word transactions for long runs of the same colour. */
    if (((unsigned long)p & 7) && n) {
        *p++ = c;
        n--;
    }
    unsigned long pair = c | ((unsigned long)c << 32);
    while (n >= 16) {
        __asm__ volatile("stp %1, %1, [%0]\n"
                         "stp %1, %1, [%0, #16]\n"
                         "stp %1, %1, [%0, #32]\n"
                         "stp %1, %1, [%0, #48]"
                         :: "r"(p), "r"(pair) : "memory");
        p += 16;
        n -= 16;
    }
#endif
    while (n--) *p++ = c;
}

static void paint(struct display *d, struct patch patch)
{
    for (unsigned i = patch.begin; i < patch.end; i++) {
        unsigned cmd = spans[i].xylen;
        unsigned x = (cmd >> 9) & 4095, y = cmd >> 21, n = (cmd & 511) + 1;
        if (x+n <= WIDTH && y < HEIGHT)
            fill(d->base + y*d->pitch + x, n, native(d,spans[i].argb));
    }
}

#ifdef VIMIX_UI
extern const unsigned char bg_stream[] __attribute__((visibility("hidden")));

struct bg_reader {
    const unsigned long long *next;
    unsigned long long bits;
    unsigned left;
};

static inline __attribute__((always_inline))
unsigned bg_take(struct bg_reader *r, unsigned count)
{
    unsigned long long v = r->bits;
    if (count > r->left) {
        unsigned long long next = *r->next++;
        v |= next << (8 * r->left);
        unsigned used = count - r->left;
        r->bits = used == 8 ? 0 : next >> (8 * used);
        r->left = 8 - used;
    } else {
        r->bits >>= 8 * count;
        r->left -= count;
    }
    return (unsigned)(v & ((1ull << (8 * count)) - 1ull));
}

static void paint_bg(struct display *d)
{
    struct bg_reader r = { (const unsigned long long *)bg_stream, 0, 0 };
    unsigned rem = BG_STREAM_BYTES;
    for (unsigned y = 0; y < HEIGHT; y++) {
        pixel *row = d->base + y * d->pitch;
        unsigned x = 0;
        while (x < WIDTH && rem) {
            unsigned tag = bg_take(&r, 1);
            rem--;
            if (tag <= 127) {
                unsigned n = tag + 1;
                if (tag == 127) {
                    if (rem < 2) return;
                    n = bg_take(&r, 2);
                    rem -= 2;
                }
                if (rem < 3 || n > WIDTH - x) return;
                unsigned rgb = bg_take(&r, 3);
                rem -= 3;
                fill(row + x, n, native(d, rgb | 0xff000000u));
                x += n;
            } else {
                unsigned n = tag - 127;
                if (rem < 3 * n || n > WIDTH - x) return;
                rem -= 3 * n;
                pixel *dst = row + x;
                unsigned k = 0;
                if (((unsigned long)dst & 7) && k < n) {
                    unsigned c = native(d, bg_take(&r, 3) | 0xff000000u);
#ifdef HOST_TEST
                    writes++;
#endif
                    dst[k++] = c;
                }
                while (k + 1 < n) {
                    unsigned c0 = native(d, bg_take(&r, 3) | 0xff000000u);
                    unsigned c1 = native(d, bg_take(&r, 3) | 0xff000000u);
#ifdef HOST_TEST
                    writes += 2;
                    dst[k] = c0;
                    dst[k + 1] = c1;
#else
                    *(volatile unsigned long long *)(dst + k) =
                        (unsigned long long)c0 | ((unsigned long long)c1 << 32);
#endif
                    k += 2;
                }
                if (k < n) {
                    unsigned c = native(d, bg_take(&r, 3) | 0xff000000u);
#ifdef HOST_TEST
                    writes++;
#endif
                    dst[k] = c;
                }
                x += n;
            }
        }
    }
}
#endif

struct scene { unsigned slot, msg, seconds; };

static void render(struct display *d, struct scene old, struct scene next)
{
    static const struct patch slots[] = { SLOT0, SLOT1,
#ifdef RECOVERY_MENU
                                          SLOT2,
#endif
    };
    static const struct patch hints[] = { HINT0, HINT1, HINT2,
#ifdef DUAL_BOOT
                                          HINT3, HINT4, HINT5,
#endif
#ifdef RECOVERY_MENU
                                          HINT6,
#endif
    };
    _Static_assert(sizeof(hints)/sizeof(*hints) == MESSAGE_COUNT, "missing hint");
    static const struct patch time[] = { TIME_RUN0, TIME_RUN1, TIME_RUN2,
                                         TIME_RUN3, TIME_RUN4, TIME_RUN5, TIME_RUN6,
#ifdef DUAL_BOOT
                                         TIME_RUN7,
#endif
#ifdef RECOVERY_MENU
                                         TIME_RUN8,
#endif
    };
    if (old.slot != next.slot) paint(d,slots[next.slot]);
    if (old.msg != next.msg) paint(d,hints[next.msg]);
    if (old.seconds == next.seconds) return;
#ifdef DUAL_BOOT
    if (next.seconds == LINUX_STARTING
#ifdef RECOVERY_MENU
        || next.seconds == RECOVERY_STARTING
#endif
        ) {
        paint(d,time[next.seconds]);
        return; /* Linux/TWRP can only be confirmed from manual mode. */
    }
#endif
    if (old.seconds == MANUAL && next.seconds != 0)
        paint(d,(struct patch)RESUME5);
    paint(d,time[next.seconds]);
#ifdef VIMIX_UI
    return;
#else
    if (next.seconds == MANUAL || old.seconds == MANUAL) {
        for (unsigned y = 1150; y < 1160; y++) {
            pixel *p = d->base + y*d->pitch + 460;
            if (next.seconds == MANUAL) {
                fill(p,1640,native(d,0xff0a111eu));
            } else {
                unsigned w = next.seconds*328;
                fill(p,w,native(d,0xff76ccffu));
                fill(p+w,1640-w,native(d,0xff26364bu));
            }
        }
        return;
    }
    unsigned a = old.seconds*328, b = next.seconds*328;
    unsigned lo = a < b ? a : b, n = a < b ? b-a : a-b;
    unsigned c = native(d,a < b ? 0xff76ccffu : 0xff26364bu);
    for (unsigned y = 1150; y < 1160; y++)
        fill(d->base + y*d->pitch + 460+lo, n, c);
#endif
}
