/* Minimal, bounded FDT v17 walker. Only the X710 board and its reserved
 * continuous splash carveout authorize access to the fixed MMIO addresses. */
#define SPLASH 0xb8000000u
#define SPLASH_SIZE 0x02b00000u

#ifdef DUAL_BOOT
#include "layout.h"
#include "messages.h"
#if defined(PACKED_BYTES) && !defined(HOST_TEST)
#ifdef PACKED_CRC
#include "lz4-word.h"
#ifdef ICACHE_LZ4
#include "icache.h"
#endif
#else
#include "compact.h"
#endif
#endif
/* The Image has text_offset=0. Slide its initrd down by the same amount.
 * The entire destination stays in the loaded wrapper, well above the menu. */
static unsigned long linux_slide(unsigned long base)
{
    return EXTRA_SLIDE + ((base + LINUX_OFF) & 0x1ffffful);
}

static int layout_ok(unsigned long base)
{
    if ((base & 4095) || base < MIN_BASE || base > MAX_END-LINUX_EXTENT)
        return 0;
    unsigned long slide = linux_slide(base);
    return RD_OFF >= 0x200000 + slide && RD_OFF + RD_BYTES <= LINUX_OFF &&
           !((base + LINUX_OFF - slide) & 0x1fffff);
}

#ifdef HOST_TEST
static unsigned char mock_dt[0x70000];
static unsigned char *linux_tree(void) { return mock_dt; }
static unsigned long image_base(void) { return MIN_BASE; }
#else
extern unsigned char _start[] __attribute__((visibility("hidden")));
static unsigned long image_base(void) { return (unsigned long)_start; }
static unsigned char *linux_tree(void)
{
    return (unsigned char *)(image_base() + DT_OFF);
}
#endif
#endif

static unsigned be32(const unsigned char *p)
{
    return (unsigned)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3];
}

static int name_is(const unsigned char *p, unsigned len, const char *name)
{
    for (unsigned i = 0; i < len; i++) {
        if (p[i] != name[i]) return 0;
        if (!name[i]) return 1;
    }
    return 0;
}

static int supported(const unsigned char *f
#ifdef DUAL_BOOT
                     , enum message *problem
#endif
                     )
{
    if (!f || be32(f) != 0xd00dfeed) return 0;
    unsigned total = be32(f+4), pos = be32(f+8), str = be32(f+12);
    unsigned ns = be32(f+32), size = be32(f+36);
    if (total > 0x200000 || total < 40 || be32(f+20) != 17 ||
        pos < 40 || pos > total || size > total-pos || str > total ||
        ns > total-str || (pos & 3)) return 0;
    unsigned end = pos + size, depth = 0;
    int board = 0, reserved = 0, splash = 0, region = 0;
#ifdef DUAL_BOOT
    int memory = 0, matched = 0;
#endif
    while (pos + 4 <= end) {
        unsigned tag = be32(f+pos);
        pos += 4;
        if (tag == 1) {
            unsigned start = pos;
            while (pos < end && f[pos]) pos++;
            if (pos == end) return 0;
            unsigned len = pos - start + 1;
            pos = (pos + 4) & ~3u;
            depth++;
            if (depth == 2) reserved = name_is(f+start, len, "reserved-memory");
#ifdef DUAL_BOOT
            if (depth == 2) memory = name_is(f+start, len, "memory");
#endif
            if (depth == 3) splash = reserved && name_is(f+start, len, "splash_region");
        } else if (tag == 2) {
            if (!depth) return 0;
            depth--;
        } else if (tag == 3) {
            if (pos + 8 > end) return 0;
            unsigned len = be32(f+pos), off = be32(f+pos+4);
            pos += 8;
            if (off >= ns || len > end-pos) return 0;
            if (depth == 1 && name_is(f+str+off, ns-off, "model"))
                board = name_is(f+pos, len, "Samsung GTS9WIFI PROJECT (board-id,04)");
#ifdef DUAL_BOOT
            if (depth == 2 && memory && name_is(f+str+off, ns-off, "reg")) {
                matched = len == REG_LEN;
                for (unsigned i = 0; matched && i < REG_LEN; i++)
                    matched = f[pos+i] == linux_tree()[DT_MEM+i];
            }
#endif
            if (depth == 3 && splash && name_is(f+str+off, ns-off, "reg"))
                region = len == 16 && !be32(f+pos) && be32(f+pos+4) == SPLASH &&
                         !be32(f+pos+8) && be32(f+pos+12) == SPLASH_SIZE;
            pos += (len + 3) & ~3u;
        } else if (tag == 9) {
#ifdef DUAL_BOOT
            unsigned long base = image_base();
            const unsigned char *dt = linux_tree();
            if (!layout_ok(base)) *problem = BAD_LOAD;
            else if (be32(dt) != 0xd00dfeed || be32(dt+DT_START) || be32(dt+DT_END) ||
                     be32(dt+DT_START+4) != 0xf00d1234 ||
                     be32(dt+DT_END+4) != 0xf00d5678) *problem = BAD_TREE;
            else *problem = matched ? NORMAL : UNAVAILABLE;
#ifndef HOST_TEST
            if (*problem == NORMAL) {
                const unsigned char *image = (const unsigned char *)(base + LINUX_OFF);
                const unsigned char *rd = (const unsigned char *)(base + RD_OFF);
                if (be32(image+56) != 0x41524d64 || rd[0] != 0x1f || rd[1] != 0x8b)
                    *problem = BAD_PAYLOAD;
            }
#endif
#endif
            return !depth && board && region;
        } else if (tag != 4) return 0;
    }
    return 0;
}
