/* Host-only hardware model. Run exactly the menu.c input and raster code. */
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define HOST_TEST
static unsigned long us, writes, last_write, sent, switch_pixels, tick_pixels;
static int mode, starts, saw_linux, saw_notice;
#ifdef RECOVERY_MENU
static unsigned sdam_reg, sdam_wdata, imem_reason;
static int saw_twrp_slot, saw_twrp_reset;
static int psci_reset(void);
#endif
static unsigned surface[1600][2564];
static unsigned long ticks(void) { assert(us < 60000000); return us += 100; }
static unsigned frequency(void) { return 1000000; }
static void barrier(void) {}
static unsigned read32(unsigned addr);
static void write32(unsigned addr, unsigned val);
static volatile unsigned *pixels(unsigned addr);
#include "menu.c"
#define native host_color
#include "ui.h"
#undef native

enum { IDLE, CONFIRM, HELD, SELECT, BOTH_WAYS, REJECT, CHORD, FAILED, TIMEOUT,
       SPAM, BAD_STRIDE, BAD_ADDR, BAD_FORMAT, NO_DSI, NO_MAP, BOUNCE,
       BUSY, STUCK, STALL_AFTER, LATE_FRAME, UNDERRUN, AUTO, LOST_KEYS, UP_FIRST,
       BOOT_TF
#ifdef RECOVERY_MENU
       , BOOT_TWRP, BAD_TWRP
#endif
     };

#ifdef RECOVERY_MENU
static int psci_reset(void)
{
    assert(imem_reason == IMEM_RECOVERY_MAGIC);
    assert(sdam_reg == 3u);
    saw_twrp_reset++;
    return 1;
}
#endif

static volatile unsigned *pixels(unsigned addr)
{
    assert(addr == SPLASH);
    return surface[0];
}

static unsigned read32(unsigned addr)
{
    unsigned ms = us/1000;
    switch (addr) {
    case CTL0+0xf4: return mode == NO_DSI ? 1 : mode == LATE_FRAME ? 6 : 2;
    case CTL0+0x14: return 1 << 17;
    case CTL_START:
        if (mode == BUSY && ms < 15) { assert(!writes); return 1; }
        if (mode == STUCK || (mode == STALL_AFTER && starts)) return 1;
        return starts && us-sent < 1500;
    case INTF1 + TEAR_AUTO: return mode == AUTO ? 0x80000001u : 0;
    case INTF1 + TEAR_LINE: return starts && us-sent < 17000 ? 1000 : 0;
    case INTF2 + TEAR_LINE:
        if (starts && us-sent < 38000) { assert(last_write == writes); return 125; }
        return 0;
    case DPU_INTR_STATUS: return mode == UNDERRUN && starts ? 1u << 26 : 0;
    case MDP+0x5000: return (HEIGHT << 16) | WIDTH;
    case MDP+0x5014: return mode == BAD_ADDR ? SPLASH+SPLASH_SIZE-4 : SPLASH;
    case MDP+0x5024: return mode == BAD_STRIDE ? 5000 : sizeof(surface[0]);
    case MDP+0x5030: return mode == BAD_FORMAT ? 0x40000600 : 0x600;
    case ARB: return 0x70000000;
#ifdef RECOVERY_MENU
    case ARB+4: return mode == NO_MAP ? 0 : 3;
    case ARB+0x2000: return 0x1300;
    case ARB+0x2004: return 0x18d00;
    case ARB+0x2008: return 0x07100;
    case CNFG+8: return mode == BAD_TWRP ? 1 : 0;
    case OBS+72: return 1;
    case OBS+88: return sdam_reg;
    case CHNLS+0x2008: return 1;
#else
    case ARB+4: return mode == NO_MAP ? 0 : 2;
    case ARB+0x2000: return 0x1300;
    case ARB+0x2004: return 0x18d00;
#endif
    case OBS+8: case OBS+40:
        if (mode == LOST_KEYS && ms >= 6500) return 5;
        return mode == FAILED ? 5 : mode == TIMEOUT ? 0 : 1;
    case OBS+24:
        if (mode == HELD || (mode == CONFIRM && ms >= 150) ||
            ((mode == REJECT || mode == BOOT_TF) && ms >= 450 && ms < 600) ||
            (mode == REJECT && ms >= 10000) ||
#ifdef RECOVERY_MENU
            ((mode == BOOT_TWRP || mode == BAD_TWRP) && ms >= 750 && ms < 900) ||
            (mode == BAD_TWRP && ms >= 10000) ||
#endif
            (mode == SELECT && ms >= 42000) ||
            (mode == BOTH_WAYS && ms >= 35000) ||
            (mode == UP_FIRST && ms >= 12000) ||
            (mode == SPAM && ms >= 32600) ||
            (mode == BOUNCE && ms >= 100 && ms < 110)) return 128;
        if (mode == CHORD && ms >= 100) return 192;
#ifdef RECOVERY_MENU
        if (mode == SPAM && ms < 31800 && ms%200 > 100) return 64;
        if ((mode == BOOT_TWRP || mode == BAD_TWRP) &&
            ((ms >= 150 && ms < 300) || (ms >= 450 && ms < 600))) return 64;
#else
        if (mode == SPAM && ms < 32000 && ms%200 > 100) return 64;
#endif
        if (mode == UP_FIRST && ms >= 11000 && ms < 11200) return 64;
        if ((mode == SELECT || mode == BOTH_WAYS || mode == REJECT ||
             mode == BOOT_TF || mode == LOST_KEYS)
             && ms >= 150 && ms < 300) return 64;
        return 0;
    case OBS+56: return !((mode == BOTH_WAYS && ms >= 450 && ms < 550) ||
                           (mode == SELECT && ms >= 41000 && ms < 41200) ||
                           (mode == UP_FIRST && ms >= 4800 && ms < 4950));
    default: assert(addr >= MDP && addr < MDP+0x30000); return 0;
    }
}

static void snapshot(const char *path)
{
    FILE *f = fopen(path,"wb");
    assert(f);
    for (unsigned y = 0; y < HEIGHT; y++)
        assert(fwrite(surface[y],4,WIDTH,f) == WIDTH);
    assert(!fclose(f));
}

static void write32(unsigned addr, unsigned val)
{
    if (addr == OBS || addr == OBS+32) {
        assert(val == 0x08000100);
        return;
    }
#ifdef RECOVERY_MENU
    if (addr == OBS+64) {
        assert(val == 0x08000480);
        return;
    }
    if (addr == CHNLS+0x2010) {
        sdam_wdata = val;
        return;
    }
    if (addr == CHNLS+0x2000) {
        assert(val == 0x00000480);
        sdam_reg = sdam_wdata;
        return;
    }
    if (addr == IMEM_RESTART_REASON) {
        imem_reason = val;
        return;
    }
#endif
    assert(addr == CTL0+0x1c && val == 1);
    assert(!starts || us-sent >= 25000);
    if (mode == SELECT && starts == 2) switch_pixels = writes-last_write;
    if (mode == IDLE && starts == 1) tick_pixels = writes-last_write;
    if (!starts && mode != NO_MAP && mode != FAILED && mode != TIMEOUT)
        assert(writes == WIDTH*HEIGHT);
    sent = us;
    last_write = writes;
    starts++;
    if (mode == IDLE && starts == 1) snapshot("menu.raw");
    if (mode == IDLE && starts == 6) snapshot("starting.raw");
    if (mode == BOOT_TF && starts == 3) snapshot("debian.raw");
#ifdef VIMIX_UI
    if (mode == BOOT_TWRP && starts == 4) snapshot("twrp.raw");
    unsigned dot_x = 1880, slot1_y = 748, slot2_y = 896;
    if (surface[slot2_y][dot_x] == (0xff000000u | PILL_BG)) {
        if (mode != BOOT_TWRP || starts < 4)
            assert(surface[1280][772] == (0xff000000u | BG));
        saw_twrp_slot++;
    }
    if (surface[slot1_y][dot_x] == (0xff000000u | PILL_BG)) {
        if (mode != BOOT_TF || starts < 3)
            assert(surface[1280][772] == (0xff000000u | BG));
        if (!saw_linux && mode == SELECT) snapshot("linux.raw");
        saw_linux++;
    }
    if ((mode == REJECT && starts == 3) || (mode == BAD_TWRP && starts == 4)) {
        assert(surface[1280][772] == (0xff000000u | BG));
        for (int y = 1328; y < 1400; y++)
            for (int x = 768; x < 1918; x++)
                if (surface[y][x] == (0xff000000u | AMBER)) saw_notice++;
    }
#else
#ifdef RECOVERY_MENU
    if (mode == BOOT_TWRP && starts == 4) snapshot("twrp.raw");
    unsigned slot1_y = 710;
    if (surface[940][1978] == (0xff000000u | BLUE)) {
        assert(surface[1150][460] == (0xff000000u | BG));
        saw_twrp_slot++;
    }
#else
    unsigned slot1_y = 908;
#endif
    if (surface[slot1_y][1978] == (0xff000000u | BLUE)) {
        assert(surface[1150][460] == (0xff000000u | BG));
        if (!saw_linux && mode == SELECT) snapshot("linux.raw");
        saw_linux++;
    }
    if ((mode == REJECT && starts == 3)
#ifdef RECOVERY_MENU
        || (mode == BAD_TWRP && starts == 4)
#endif
        ) {
        assert(surface[1150][460] == (0xff000000u | BG));
        for (int y = 1320; y < 1420; y++)
            for (int x = 460; x < 2100; x++)
                if (surface[y][x] == 0xffffcb80) saw_notice++;
    }
#endif
}

static unsigned char fdt[2097152];
static void check(int scenario, int earliest, int latest, int frames)
{
    mode = scenario;
    starts = saw_linux = saw_notice = 0;
#ifdef RECOVERY_MENU
    sdam_reg = 1u;
    sdam_wdata = 0;
    imem_reason = 0;
    saw_twrp_slot = saw_twrp_reset = 0;
#endif
    us = sent = writes = last_write = 0;
#ifdef DUAL_BOOT
    if (mode == REJECT) mock_dt[DT_MEM] ^= 1;
    unsigned long addr = menu(fdt);
    if (mode == REJECT) mock_dt[DT_MEM] ^= 1;
    if (mode == BOOT_TF) {
        assert(addr == (unsigned long)mock_dt);
        assert(be32(mock_dt+DT_START+4)==MIN_BASE+RD_OFF-EXTRA_SLIDE);
        assert(be32(mock_dt+DT_END+4)==MIN_BASE+RD_OFF-EXTRA_SLIDE+RD_BYTES);
    } else assert(!addr);
#else
    menu(fdt);
#endif
    int ms = us/1000;
    if (ms < earliest || ms > latest || (frames >= 0 && starts != frames)) {
        fprintf(stderr,"case %d: %d ms, %d frames\n",scenario,ms,starts);
        abort();
    }
#ifdef VIMIX_UI
    if (starts) {
        unsigned y = mode == BOOT_TF ? 748 : mode == BOOT_TWRP ? 896 : 600;
        assert(surface[y][1880] == (0xff000000u | PILL_BG));
    }
#elif defined(RECOVERY_MENU)
    if (starts) {
        unsigned y = mode == BOOT_TF ? 710 : mode == BOOT_TWRP ? 940 : 480;
        assert(surface[y][1978] == (0xff000000u | BLUE));
    }
#else
    if (starts) assert(surface[mode == BOOT_TF ? 908 : 608][1978] == (0xff000000u | BLUE));
#endif
    if (starts) assert(us-sent >= (mode == LATE_FRAME ? 38000 : 25000));
    if (!frames && mode != AUTO) assert(!writes);
    for (unsigned y = 0; y < HEIGHT; y++)
        for (unsigned x = WIDTH; x < 2564; x++) assert(!surface[y][x]);
}

/* Compare the sparse path with the independent full redraw for every
 * countdown transition, both pixel orders and a padded row stride. */
static unsigned expected[HEIGHT][WIDTH];
static void compare_pixels(void)
{
    for (unsigned swap = 0; swap <= 1; swap++) {
        struct display d = { .base=surface[0], .pitch=2564, .swap=swap };
        struct display ref = { .base=expected[0], .pitch=WIDTH, .swap=swap };
        struct scene old = {0,NORMAL,5};
#ifdef VIMIX_UI
        paint_bg(&d);
#else
        paint(&d,(struct patch)INITIAL0);
#endif
        static const unsigned states[] = {5,4,3,2,1,MANUAL,MANUAL,5,MANUAL,0
#ifdef RECOVERY_MENU
                                          ,MANUAL,RECOVERY_STARTING
#endif
        };
        for (unsigned i = 0; i < sizeof(states)/sizeof(*states); i++) {
#ifdef RECOVERY_MENU
            struct scene next = {i%3, i%MESSAGE_COUNT, states[i]};
#else
            struct scene next = {i%2, i%MESSAGE_COUNT, states[i]};
#endif
            render(&d,old,next);
            old = next;
            background(&ref);
            card(&ref,0,next.slot == 0);
            card(&ref,1,next.slot == 1);
#ifdef RECOVERY_MENU
            card(&ref,2,next.slot == 2);
#endif
            hint(&ref,next.msg);
#ifndef VIMIX_UI
            if (next.seconds != MANUAL
#ifdef RECOVERY_MENU
                && next.seconds != RECOVERY_STARTING
#endif
                ) {
                rect(&ref,460,1150,1640,10,LINE);
                rect(&ref,460,1150,next.seconds*328,10,BLUE);
            }
#endif
            countdown(&ref,next.seconds);
            for (unsigned y = 0; y < HEIGHT; y++)
                assert(!memcmp(surface[y],expected[y],sizeof(expected[y])));
        }
    }
}

int main(void)
{
    FILE *f = fopen("probe.dtb","rb");
    assert(f && fread(fdt,1,sizeof(fdt),f) > 40);
    fclose(f);
#ifdef DUAL_BOOT
    f = fopen("linux.dtb","rb");
    assert(f && fread(mock_dt,1,sizeof(mock_dt),f)>DT_MEM+REG_LEN);
    fclose(f);
    enum message problem = UNAVAILABLE;
    assert(supported(fdt,&problem) && problem == NORMAL);
    mock_dt[DT_START] ^= 1;
    assert(supported(fdt,&problem) && problem == BAD_TREE);
    mock_dt[DT_START] ^= 1;
    for (unsigned long off=0; off<0x200000; off+=4096) {
        assert(layout_ok(MIN_BASE+off));
        assert(linux_slide(MIN_BASE+off)==off+EXTRA_SLIDE);
    }
    assert(!layout_ok(MIN_BASE-4096) && !layout_ok(MIN_BASE+1));
    assert(layout_ok(MAX_END-LINUX_EXTENT));
    assert(!layout_ok(MAX_END-LINUX_EXTENT+4096) && !layout_ok(~0ul));
    puts("PASS: all 512 page offsets, RAM limits and invalid alignment");
#else
    assert(supported(fdt));
#endif
    compare_pixels();
    check(IDLE,5025,5036,6);
    check(CONFIRM,200,216,2);
    check(HELD,5025,5036,6);
    check(SELECT,42050,42075,4);
    assert(saw_linux == 1);
    check(BOTH_WAYS,35050,35075,4);
    assert(saw_linux == 1);
    check(REJECT,10050,10075,4);
    assert(saw_linux == 1 && saw_notice);
    check(UP_FIRST,12050,12075,8);
#ifdef RECOVERY_MENU
    assert(saw_twrp_slot == 1);
#else
    assert(saw_linux == 1);
#endif
    check(LOST_KEYS,11525,11550,8);
    check(CHORD,5025,5036,6);
    check(BOUNCE,5025,5036,6);
#ifdef RECOVERY_MENU
    check(SPAM,32650,32675,161);
#else
    check(SPAM,32650,32675,162);
#endif
    check(FAILED,5025,5036,6);
    check(TIMEOUT,5025,5036,6);
    check(NO_MAP,5025,5036,6);
    check(BUSY,5040,5055,6);
    check(STUCK,83,85,0);
    check(STALL_AFTER,83,86,1);
    check(LATE_FRAME,5038,5050,6);
    check(UNDERRUN,25,27,1);
    check(AUTO,5025,5036,0);
    assert(writes > WIDTH*HEIGHT);
    check(BAD_STRIDE,0,0,0);
    check(BAD_ADDR,0,0,0);
    check(BAD_FORMAT,0,0,0);
    check(NO_DSI,0,0,0);
#ifdef DUAL_BOOT
    check(BOOT_TF,500,525,3);
    assert(saw_linux == 2);
    puts("PASS: Linux volume + power, memory mismatch refusal, initrd addresses");
#endif
#ifdef RECOVERY_MENU
    check(BOOT_TWRP,800,835,4);
    assert(saw_linux == 1 && saw_twrp_slot == 2 && saw_twrp_reset == 1);
    check(BAD_TWRP,10050,10075,5);
    assert(saw_twrp_slot == 1 && saw_notice && !saw_twrp_reset && !imem_reason);
    puts("PASS: TWRP recovery SDAM/IMEM/PSCI path and EE ownership refusal");
#endif
    fdt[0] = 0;
    check(IDLE,0,0,0);
#ifdef VIMIX_UI
    assert(switch_pixels < 460000 && tick_pixels < 6000);
#elif defined(RECOVERY_MENU)
    assert(switch_pixels < 120000 && tick_pixels < 6000);
#else
    assert(switch_pixels < 80000 && tick_pixels < 6000);
#endif
    printf("PASS: full vs sparse pixel equality, padded stride, two colour orders, "
           "busy/stuck/late controller, autorefresh, underrun\n"
           "Pixels written: selection %lu, 5->4 tick %lu\n",switch_pixels,tick_pixels);
    puts("PASS: countdown, volume +/-, power, held/chord/bounce, Linux notice, "
         "manual selection beyond 30s, PMIC failure fallback, framebuffer guards, invalid DTB");
}
