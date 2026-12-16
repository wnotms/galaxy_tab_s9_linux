/* Single raw LZ4 block. Validate with a null destination before committing
 * any writes. The block and its output are disjoint even at maximum slide. */
static int unpack_block(const unsigned char *src, unsigned n,
                        unsigned char *dst, unsigned limit)
{
    unsigned i = 0, out = 0;
    while (i < n) {
        unsigned token = src[i++];
        for (unsigned match = 0; match < 2; match++) {
            unsigned offset = 0;
            if (match) {
                if (n-i < 2) return 0;
                offset = src[i] | (unsigned)src[i+1] << 8;
                i += 2;
                if (!offset || offset > out) return 0;
            }
            unsigned len = match ? token & 15 : token >> 4;
            if (len == 15) {
                unsigned add;
                do {
                    if (i == n || len > limit) return 0;
                    add = src[i++];
                    len += add;
                } while (add == 255);
            }
            if (match) len += 4;
            if (len > limit-out) return 0;
            if (!match && len > n-i) return 0;
            if (dst) {
                const unsigned char *p = match ? dst+out-offset : src+i;
                /* Forward copy also expands matches shorter than len. */
                for (unsigned k=0; k<len; k++) dst[out+k] = p[k];
            }
            out += len;
            if (!match) {
                i += len;
                if (i == n) return out == limit;
            }
        }
    }
    return 0;
}
