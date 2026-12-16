/* Temporary stage-1 I-cache enable without enabling the MMU or D-cache.
 * Under ARMv8-A with SCTLR_ELx.M == 0, setting SCTLR_ELx.I (bit 12) enables
 * instruction caching while data accesses remain Device-nGnRnE. Always
 * invalidate I-cache before enabling and restore SCTLR_ELx verbatim. */
struct icache_state {
    unsigned long el;
    unsigned long before;
    unsigned long after;
    int changed;
};

static struct icache_state icache_enter(void)
{
    struct icache_state s = {0, 0, 0, 0};
    unsigned long el;
    __asm__ volatile("mrs %0, CurrentEL" : "=r"(el));
    s.el = el;
    unsigned level = (unsigned)((el >> 2) & 3u);
    if (level != 1 && level != 2)
        return s;

    unsigned long before = 0;
    if (level == 1)
        __asm__ volatile("mrs %0, sctlr_el1" : "=r"(before));
    else
        __asm__ volatile("mrs %0, sctlr_el2" : "=r"(before));
    s.before = before;

    if (before & (1ul << 12)) {
        s.after = before;
        return s;
    }

    unsigned long target = before | (1ul << 12);
    __asm__ volatile("dsb sy\n"
                     "ic iallu\n"
                     "dsb nsh\n"
                     "isb" ::: "memory");
    if (level == 1)
        __asm__ volatile("msr sctlr_el1, %0\nisb" :: "r"(target) : "memory");
    else
        __asm__ volatile("msr sctlr_el2, %0\nisb" :: "r"(target) : "memory");

    unsigned long after = 0;
    if (level == 1)
        __asm__ volatile("mrs %0, sctlr_el1" : "=r"(after));
    else
        __asm__ volatile("mrs %0, sctlr_el2" : "=r"(after));
    s.after = after;
    s.changed = 1;
    return s;
}

static void icache_leave(struct icache_state s)
{
    if (!s.changed)
        return;
    unsigned level = (unsigned)((s.el >> 2) & 3u);
    if (level == 1)
        __asm__ volatile("msr sctlr_el1, %0\nisb" :: "r"(s.before) : "memory");
    else if (level == 2)
        __asm__ volatile("msr sctlr_el2, %0\nisb" :: "r"(s.before) : "memory");
    __asm__ volatile("ic iallu\n"
                     "dsb nsh\n"
                     "isb" ::: "memory");
}
