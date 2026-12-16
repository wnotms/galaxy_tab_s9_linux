/* SM-X710 only. Offsets relative to mdp_phys from the Android DT, including
 * the 0x1000 displacement to the mainline DPU base. */
#define MDP  0x0ae00000u
#define CTL0 (MDP + 0x16000)
#define CTL_START (CTL0 + 0x1c)
#define INTF1 (MDP + 0x36000)
#define INTF2 (MDP + 0x37000)
#define TEAR_LINE 0x2b0
#define TEAR_AUTO 0x2b4
#define DPU_INTR_STATUS (MDP + 0x1014)
#define ARB  0x0c400000u
#define OBS  0x0c440000u
#ifdef RECOVERY_MENU
#define CNFG  0x0c42d000u
#define CHNLS 0x0c500000u
#define IMEM_RESTART_REASON 0x146aa65cu
#define IMEM_RECOVERY_MAGIC 0x77665502u
#endif
#define WIDTH 2560u
#define HEIGHT 1600u
typedef unsigned long ticks_t;
typedef volatile unsigned pixel;

#ifndef HOST_TEST
static inline ticks_t ticks(void)
{
    ticks_t t;
    __asm__ volatile("isb; mrs %0, cntvct_el0" : "=r"(t) :: "memory");
    return t;
}
static inline unsigned frequency(void)
{
    ticks_t f;
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(f));
    return f;
}
static inline void barrier(void) { __asm__ volatile("dsb sy" ::: "memory"); }
static inline unsigned read32(unsigned addr) { return *(pixel *)(unsigned long)addr; }
static inline void write32(unsigned addr, unsigned val) { *(pixel *)(unsigned long)addr = val; }
static inline pixel *pixels(unsigned addr) { return (pixel *)(unsigned long)addr; }
#endif

struct display {
    pixel *base;
    unsigned pitch, swap, active, automatic, underrun;
};

static int display_init(struct display *d)
{
    /* Require the primary CTL to already own a command-mode DSI interface.
     * Never program clocks, panel timings, routing, stride or buffer addresses. */
    unsigned active = read32(CTL0 + 0xf4);
    if (!(active & 6) || (active & ~6u) || !(read32(CTL0 + 0x14) & (1u << 17)))
        return 0;
    d->active = active;
    d->automatic = read32(((active & 2) ? INTF1 : INTF2) + TEAR_AUTO) >> 31;
    d->underrun = ((active & 2) ? (1u << 26) : 0) | ((active & 4) ? (1u << 28) : 0);
    /* Ignore any stale event from firmware. Do not acknowledge IRQ bits
     * owned by the bootloader or touch the panel/PHY registers. */
    d->underrun &= ~read32(DPU_INTR_STATUS);
    static const unsigned pipes[] = {0x5000, 0x7000, 0x9000, 0xb000,
                                     0x25000, 0x27000, 0x29000, 0x2b000, 0x2d000, 0x2f000};
    for (unsigned i = 0; i < sizeof(pipes)/sizeof(*pipes); i++) {
        unsigned p = MDP + pipes[i];
        unsigned addr = read32(p+0x14), stride = read32(p+0x24) & 0xffff;
        unsigned size = read32(p), format = read32(p+0x30);
        /* Accept a full plane or the left half of a split plane on a
         * full-width surface. A right half alone isn't a safe origin. */
        if (size != ((HEIGHT << 16) | WIDTH) &&
            size != ((HEIGHT << 16) | (WIDTH/2))) continue;
        if (read32(p+8) || read32(p+0x10) || (format >> 30) ||
            ((format >> 9) & 3) != 3 || (addr & 3) || (stride & 3) ||
            stride < WIDTH*4 || stride > SPLASH_SIZE/HEIGHT ||
            addr < SPLASH || addr > SPLASH + SPLASH_SIZE - stride*HEIGHT) continue;
        d->base = pixels(addr);
        d->pitch = stride/4;
        /* Qualcomm component indices C0=G, C1=B, C2=R. */
        d->swap = (read32(p+0x34) & 0xff) == 2;
        return 1;
    }
    return 0;
}

/* The command acceptance bit alone does not tell us whether the DPU is
 * still reading pixels. Check the write pointer of every active interface. */
static int in_frame(unsigned intf)
{
    unsigned line = read32(intf + TEAR_LINE) & 0xffff;
    return line > 0 && line < HEIGHT;
}

static int wait_idle(const struct display *d, unsigned hz, int submitted)
{
    ticks_t begin = ticks();
    /* Leave time for a delayed TE even when START clears immediately.
     * Stop issuing frames if a controller stalls. The iteration limit also
     * bounds a frozen generic timer. */
    ticks_t guard = submitted ? hz/40 : 0;
    for (unsigned n = 0; n < 8000000; n++) {
        ticks_t t = ticks()-begin;
        if (t >= hz/12) break;
        if (t < guard || (read32(CTL_START) & 1)) continue;
        if ((d->active & 2) && in_frame(INTF1)) continue;
        if ((d->active & 4) && in_frame(INTF2)) continue;
        barrier();
        return !(read32(DPU_INTR_STATUS) & d->underrun);
    }
    return 0;
}

static int present(const struct display *d, unsigned hz)
{
    barrier();
    if (!d->automatic) {
        if (!wait_idle(d,hz,0)) return 0;
        write32(CTL_START, 1);
        barrier();
    }
    /* Includes the final Android handoff, not just interactive changes. */
    return wait_idle(d,hz,1);
}

static int begin_frame(const struct display *d, unsigned hz)
{
    if (!wait_idle(d,hz,0)) return 0;
    barrier();
    return 1;
}

struct keys {
    unsigned pon, gpio;
#ifdef RECOVERY_MENU
    unsigned sdam_obs, sdam_rw;
#endif
};
static struct keys key_channels(void)
{
    struct keys k = {0};
    if ((read32(ARB) >> 28) != 7) return k;
    unsigned count = read32(ARB+4) & 0x7ff;
    if (count > 1024) return k;
    for (unsigned i = 0; i < count; i++) {
        unsigned id = (read32(ARB + 0x2000 + i*4) >> 8) & 0xfff;
        if (id == 0x013 && !k.pon) k.pon = OBS + i*32;
        if (id == 0x18d && !k.gpio) k.gpio = OBS + i*32;
#ifdef RECOVERY_MENU
        if (id == 0x071 && !k.sdam_obs) {
            k.sdam_obs = OBS + i*32;
            if ((read32(CNFG + i*4) & 7u) == 0)
                k.sdam_rw = CHNLS + i*0x1000u;
        }
#endif
    }
    return k;
}

/* Arbiter v7, bus 0, EE0 observer. Issue EXT_READL for one byte. */
#ifdef RECOVERY_MENU
static int spmi_read_byte(unsigned channel, unsigned reg, unsigned hz)
{
    if (!channel) return -1;
    ticks_t start = ticks();
    write32(channel, (1u << 27) | ((reg & 0xffu) << 4));
    barrier();
    for (unsigned n = 0; n < 4096; n++) {
        unsigned s = read32(channel+8);
        if (s & 1) {
            if (s & 14) return -1;
            return read32(channel+0x18) & 255;
        }
        if (ticks()-start > hz/1000) break;
    }
    return -1;
}

static int status_byte(unsigned channel, unsigned hz)
{
    return spmi_read_byte(channel, 0x10, hz);
}
#else
static int status_byte(unsigned channel, unsigned hz)
{
    if (!channel) return -1;
    ticks_t start = ticks();
    write32(channel, (1u << 27) | (0x10 << 4));
    barrier();
    for (unsigned n = 0; n < 4096; n++) {
        unsigned s = read32(channel+8);
        if (s & 1) {
            if (s & 14) return -1;
            return read32(channel+0x18) & 255;
        }
        if (ticks()-start > hz/1000) break;
    }
    return -1;
}
#endif

#ifdef RECOVERY_MENU
/* Arbiter v7, bus 0, EE0 RW channel. Issue EXT_WRITEL for one byte. */
static int spmi_write_byte(unsigned channel, unsigned reg, unsigned val, unsigned hz)
{
    if (!channel) return -1;
    write32(channel+0x10, val & 255u);
    barrier();
    ticks_t start = ticks();
    write32(channel, (0u << 27) | ((reg & 0xffu) << 4));
    barrier();
    for (unsigned n = 0; n < 4096; n++) {
        unsigned s = read32(channel+8);
        if (s & 1) return (s & 14) ? -1 : 0;
        if (ticks()-start > hz/1000) break;
    }
    return -1;
}

/* Write Qualcomm PON recovery reason (1) into PMK8550 SDAM 0x7100 offset 0x48
 * bits [7:1], preserving bit 0, and verify by reading back via observer. */
static int recovery_mark(struct keys k, unsigned hz, int *saved)
{
    int old = spmi_read_byte(k.sdam_obs, 0x48, hz);
    if (old < 0 || !k.sdam_rw) return 0;
    *saved = old;
    unsigned val = ((unsigned)old & 1u) | 2u;
    if (spmi_write_byte(k.sdam_rw, 0x48, val, hz) < 0) return 0;
    int got = spmi_read_byte(k.sdam_obs, 0x48, hz);
    return got >= 0 && ((unsigned)got & 0xfeu) == 2u;
}

static int recovery_reboot(void)
{
    write32(IMEM_RESTART_REASON, IMEM_RECOVERY_MAGIC);
    barrier();
#ifdef HOST_TEST
    return psci_reset();
#else
    register unsigned long x0 __asm__("x0") = 0x84000009ul;
    register unsigned long x1 __asm__("x1") = 0;
    register unsigned long x2 __asm__("x2") = 0;
    register unsigned long x3 __asm__("x3") = 0;
    __asm__ volatile("smc #0"
                     : "+r"(x0), "+r"(x1), "+r"(x2), "+r"(x3)
                     :: "memory");
    return 0;
#endif
}
#endif

enum { UP=1, DOWN=2, POWER=4 };
static int buttons(struct keys k, unsigned hz)
{
    int pon = status_byte(k.pon, hz);
    int gpio = status_byte(k.gpio, hz);
    if (pon < 0 || gpio < 0) return -1;
    return ((pon & 128) ? POWER : 0) | ((pon & 64) ? DOWN : 0) |
           ((gpio & 1) ? 0 : UP);
}
