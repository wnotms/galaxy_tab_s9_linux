/* Little-endian LZ4, MMU off. Source and destination are disjoint and
 * 8-byte aligned. Source must be zero padded to an 8-byte boundary.
 * The output length is an exact multiple of eight. No unaligned access. */
typedef unsigned long long lane __attribute__((may_alias));
_Static_assert(sizeof(lane)==8 && __BYTE_ORDER__==__ORDER_LITTLE_ENDIAN__, "LE64 only");

struct reader {
    const lane *next;
    lane bits;
    unsigned left;
};

/* Consume 1..8 bytes. All callers check the logical input bound first. */
static inline __attribute__((always_inline))
lane take(struct reader *r, unsigned count)
{
    lane v = r->bits;
    if (count > r->left) {
        lane next = *r->next++;
        v |= next << (8*r->left);
        unsigned used = count-r->left;
        r->bits = used == 8 ? 0 : next >> (8*used);
        r->left = 8-used;
    } else {
        r->bits >>= 8*count; /* left never exceeds seven */
        r->left -= count;
    }
    return v & (~0ULL >> (8*(8-count)));
}

/* Only completed lanes have been stored. The most recent partial lane
 * remains in a register, including during overlapping match expansion. */
static inline __attribute__((always_inline))
lane history(const lane *d, unsigned pos, lane tail, unsigned offset, unsigned count)
{
    unsigned from = pos-offset, index = from/8;
    unsigned shift = (from%8)*8;
    lane a = index == pos/8 ? tail : d[index];
    lane v = a >> shift;
    if (shift + count*8 > 64) {
        lane b = index+1 == pos/8 ? tail : d[index+1];
        v |= b << (64-shift);
    }
    return v & (~0ULL >> (8*(8-count)));
}

static int unpack_words(const unsigned char *src, unsigned n,
                        unsigned char *dst, unsigned limit)
{
    if (!src || !dst || ((unsigned long)src | (unsigned long)dst | limit) % 8)
        return 0;
    struct reader r = {(const lane *)src,0,0};
    lane *d = (lane *)dst;
    lane tail = 0;
    unsigned pos = 0;
    while (n) {
        unsigned token = take(&r,1);
        n--;
        for (unsigned match=0; match<2; match++) {
            unsigned offset = 0;
            if (match) {
                if (n<2) return 0;
                offset = take(&r,2);
                n -= 2;
                if (!offset || offset>pos) return 0;
            }
            unsigned len = match ? token&15 : token>>4;
            unsigned space = limit-pos;
            if (match) {
                if (space<4) return 0;
                space -= 4;
            }
            if (len>space) return 0;
            if (len==15) {
                unsigned add;
                do {
                    if (!n) return 0;
                    add = take(&r,1);
                    n--;
                    if (add>space-len) return 0;
                    len += add;
                } while (add==255);
            }
            if (match) len += 4;
            else {
                if (len>n) return 0;
                n -= len;
            }
            while (len) {
                unsigned count = len<8 ? len : 8;
                lane v;
                if (match) {
                    if (count>offset) count=offset;
                    v = history(d,pos,tail,offset,count);
                    /* Once a complete short pattern has been copied, the
                     * next sequence can reference twice as much history. */
                    if (offset<8) offset *= 2;
                } else {
                    v = take(&r,count);
                }
                unsigned shift = (pos%8)*8;
                tail |= v << shift;
                if (shift + count*8 >= 64) {
                    d[pos/8] = tail;
                    tail = shift ? v >> (64-shift) : 0;
                }
                pos += count;
                len -= count;
            }
            if (!match && !n) return pos==limit;
        }
    }
    return 0;
}

#ifdef __aarch64__
/* CRC over the exact block plus its page padding. This checks accidental
 * corruption before the Android RAM copy is reused, not authenticity. */
static unsigned block_crc(const unsigned char *p, unsigned n)
{
    unsigned crc = ~0u;
    for (; n; n-=64, p+=64) {
        __asm__ volatile(
            ".arch_extension crc\n"
            "ldp x2,x3,[%1]\n"
            "ldp x4,x5,[%1,#16]\n"
            "ldp x6,x7,[%1,#32]\n"
            "ldp x8,x9,[%1,#48]\n"
            "crc32x %w0,%w0,x2\n"
            "crc32x %w0,%w0,x3\n"
            "crc32x %w0,%w0,x4\n"
            "crc32x %w0,%w0,x5\n"
            "crc32x %w0,%w0,x6\n"
            "crc32x %w0,%w0,x7\n"
            "crc32x %w0,%w0,x8\n"
            "crc32x %w0,%w0,x9"
            : "+r"(crc) : "r"(p) : "x2","x3","x4","x5","x6","x7","x8","x9","memory");
    }
    return ~crc;
}
#endif
