#include "board.h"
#include "hardware.h"
#include "raster.h"

/* No input is accepted until all keys have been released for 25 ms.
 * A chord or a held key requires a new release before the next press. */
struct debounce {
    ticks_t changed;
    int raw, armed;
};

static int event(struct debounce *b, int raw, ticks_t now, unsigned hz)
{
    if (raw != b->raw) {
        b->changed = now;
        b->raw = raw;
        if (raw & (raw-1)) b->armed = 0;
    } else if (now - b->changed >= hz/40) {
        if (!raw) b->armed = 1;
        else if (b->armed) {
            b->armed = 0;
            return raw;
        }
    }
    return 0;
}

/* Poll at 5 ms. A frozen timer must not trap us in a busy loop. */
static int delay_poll(unsigned hz)
{
    ticks_t start = ticks();
    for (unsigned i = 0; i < 2000000; i++)
        if (ticks()-start >= hz/200) return 1;
    return 0;
}

#ifdef DUAL_BOOT
#ifdef DT_TIMING
static void put_address(unsigned char *p, unsigned long addr);
#endif
static void menu_loop(const unsigned char *fdt, unsigned *selected)
#else
void menu(const unsigned char *fdt)
#endif
{
    struct display d;
#ifdef DUAL_BOOT
    enum message problem = UNAVAILABLE;
    if (!supported(fdt,&problem)) return;
#else
    if (!supported(fdt)) return;
#endif
    unsigned hz = frequency();
    if (hz < 1000000 || hz > 1000000000 || !display_init(&d)) return;
    struct keys keys = key_channels();
    enum message msg = buttons(keys,hz) < 0 ? OFFLINE : NORMAL;
    struct debounce b = {0, -1, 0};
    struct scene shown = {0,NORMAL,5};
    struct scene next = {0,msg,5};
    if (!begin_frame(&d,hz)) return;
#ifdef VIMIX_UI
#if defined(ICACHE_LZ4) && !defined(HOST_TEST)
    struct icache_state bg_ic = icache_enter();
#endif
    paint_bg(&d);
#if defined(ICACHE_LZ4) && !defined(HOST_TEST)
    icache_leave(bg_ic);
#endif
#else
    paint(&d,(struct patch)INITIAL0);
#endif
    render(&d,shown,next);
    shown = next;
    ticks_t start = ticks(), end = 5ul*hz;
    if (!present(&d,hz)) return;
    for (;;) {
        if (!delay_poll(hz)) return;
        ticks_t elapsed = ticks()-start;
        if (end && elapsed >= end) break;
        if (next.msg != OFFLINE) {
            int raw = buttons(keys,hz);
            int key = raw < 0 ? 0 : event(&b, raw, elapsed, hz);
            if (raw < 0) {
                /* A failed key channel makes confirmation impossible. */
                if (!end) end = elapsed + 5ul*hz;
                next.msg = OFFLINE;
                next.slot = 0;
            } else if (key) {
                if (key == POWER && next.slot == 0) break;
#ifdef RECOVERY_MENU
                if (key == POWER && next.slot == 2) {
                    int saved_sdam = 0;
                    if (recovery_mark(keys, hz, &saved_sdam)) {
                        if (begin_frame(&d, hz)) {
                            render(&d, shown, (struct scene){2, NORMAL, RECOVERY_STARTING});
                            present(&d, hz);
                        }
                        if (recovery_reboot()) return;
                        spmi_write_byte(keys.sdam_rw, 0x48, (unsigned)saved_sdam, hz);
                        write32(IMEM_RESTART_REASON, 0);
                        barrier();
                    }
                    next.msg = BAD_RECOVERY;
                    next.slot = 0;
                } else {
#endif
#ifdef DUAL_BOOT
#ifdef DT_TIMING
                ticks_t confirm = ticks();
#endif
#if defined(PACKED_BYTES) && !defined(HOST_TEST)
#ifdef PACKED_CRC
                if (key == POWER && problem == NORMAL &&
                    block_crc((const unsigned char *)(image_base()+LINUX_OFF+4096),
                              BLOCK_END-4096-SAVED_BYTES) != PACKED_CRC)
                    problem = BAD_PAYLOAD;
#else
                if (key == POWER && problem == NORMAL &&
                    !unpack_block((const unsigned char *)(image_base()+LINUX_OFF+4096),
                                  PACKED_BYTES, 0, BLOCK_END-4096))
                    problem = BAD_PAYLOAD;
#endif
#endif
                if (key == POWER && problem == NORMAL) {
#ifdef DT_TIMING
                    ticks_t checked = ticks();
#endif
                    if (!begin_frame(&d,hz)) return;
                    render(&d,shown,(struct scene){1,NORMAL,LINUX_STARTING});
                    if (present(&d,hz)) *selected = 1;
#ifdef DT_TIMING
                    if (*selected) {
                        unsigned char *t = linux_tree()+DT_TIMING;
                        ticks_t shown_at = ticks();
                        put_address(t,hz);
                        put_address(t+8,confirm);
                        put_address(t+16,checked);
                        put_address(t+24,shown_at);
                    }
#endif
                    return;
                }
#endif
                /* No usable Linux payload: show a notice and stay manual. */
                if (key == POWER) {
#ifdef DUAL_BOOT
                    next.msg = problem;
#else
                    next.msg = UNAVAILABLE;
#endif
                    next.slot = 0;
                } else {
#ifdef RECOVERY_MENU
                    next.slot = (next.slot + (key == DOWN ? 1u : 2u)) % 3u;
#else
                    next.slot ^= 1;
#endif
                    next.msg = NORMAL;
                    /* Latch manual mode until confirmation, including
                     * navigation back to Android or a Linux notice. */
                    end = 0;
                }
#ifdef RECOVERY_MENU
                }
#endif
            }
        }
        next.seconds = end ? (end - elapsed + hz - 1)/hz : MANUAL;
        if (next.seconds != shown.seconds || next.slot != shown.slot || next.msg != shown.msg) {
            if (!begin_frame(&d,hz)) return;
            render(&d,shown,next);
            shown = next;
            if (!present(&d,hz)) return;
        }
    }
    if (!begin_frame(&d,hz)) return;
    render(&d,shown,(struct scene){0,NORMAL,0});
    present(&d,hz);
}

#ifdef DUAL_BOOT
#if defined(PACKED_BYTES) && !defined(HOST_TEST)
static void copy_forward(unsigned long dest, unsigned long src, unsigned long count)
{
    /* All ranges are aligned, destination is always below source. */
#ifdef PACKED_CRC
    _Static_assert((RAW_BYTES|RD_OFF|LINUX_OFF|BLOCK_END|SAVED_BYTES)%64==0, "unaligned copy");
    for (; count; count-=64, src+=64, dest+=64)
        __asm__ volatile(
            "ldp x2,x3,[%0]\n"
            "ldp x4,x5,[%0,#16]\n"
            "ldp x6,x7,[%0,#32]\n"
            "ldp x8,x9,[%0,#48]\n"
            "stp x2,x3,[%1]\n"
            "stp x4,x5,[%1,#16]\n"
            "stp x6,x7,[%1,#32]\n"
            "stp x8,x9,[%1,#48]"
            :: "r"(src),"r"(dest) : "x2","x3","x4","x5","x6","x7","x8","x9","memory");
#else
    for (unsigned long i=0; i<count; i+=8)
        *(volatile unsigned long *)(dest+i) = *(const volatile unsigned long *)(src+i);
#endif
}
#endif

static void put_address(unsigned char *p, unsigned long addr)
{
    for (unsigned i=0; i<8; i++) p[i] = addr >> (56-8*i);
}

unsigned long menu(const unsigned char *fdt)
{
    unsigned selected = 0;
    menu_loop(fdt,&selected);
    if (!selected) return 0;
    /* The DTB lives in a writable part of the wrapper, outside the stack.
     * ABL's original FDT and Android initrd are never edited. */
    unsigned char *dt = linux_tree();
    unsigned long rd = image_base() + RD_OFF - linux_slide(image_base());
#if defined(PACKED_BYTES) && !defined(HOST_TEST)
    unsigned long src = image_base()+LINUX_OFF, dest = rd + (LINUX_OFF-RD_OFF);
#ifdef ICACHE_LZ4
    struct icache_state ic = icache_enter();
#endif
    copy_forward(rd,image_base()+RD_OFF,LINUX_OFF-RD_OFF+4096);
#ifdef PACKED_CRC
    barrier();
    put_address(dt+DT_TIMING+32,ticks());
    if (!unpack_words((const unsigned char *)(src+4096), PACKED_BYTES,
                      (unsigned char *)(dest+4096), BLOCK_END-4096)) {
#ifdef ICACHE_LZ4
        icache_leave(ic);
#endif
        for (;;) __asm__ volatile("wfe");
    }
    barrier();
    put_address(dt+DT_TIMING+40,ticks());
#else
    /* Input has been validated and is never written during decoding.
     * Once committed, never fall back into the overwritten Android copy. */
    if (!unpack_block((const unsigned char *)(src+4096), PACKED_BYTES,
                      (unsigned char *)(dest+4096), BLOCK_END-4096))
        for (;;) __asm__ volatile("wfe");
#endif
    copy_forward(dest+BLOCK_END,src+BLOCK_END-SAVED_BYTES,RAW_BYTES-BLOCK_END);
#ifdef ICACHE_LZ4
    icache_leave(ic);
    put_address(dt+DT_TIMING+64,ic.el);
    put_address(dt+DT_TIMING+72,ic.before);
    put_address(dt+DT_TIMING+80,ic.after);
#endif
#endif
    put_address(dt+DT_START,rd);
    put_address(dt+DT_END,rd+RD_BYTES);
    barrier();
    return (unsigned long)dt;
}
#endif
