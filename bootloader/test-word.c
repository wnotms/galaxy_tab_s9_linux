/* Host-only differential tests. No target hardware or device I/O. */
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "lz4-word.h"
#include "compact.h"

extern int LZ4_compress_default(const char *, char *, int, int);
enum { MAX = 131072 };
static _Alignas(8) unsigned char plain[MAX], packed[2*MAX], decoded[MAX+16];
static unsigned state = 712;

static unsigned rnd(void)
{
    state = state*1664525u + 1013904223u;
    return state>>8;
}

int main(void)
{
    for (unsigned test=0; test<1024; test++) {
        unsigned size = test<256 ? 8*(test+1) : 8*(1+rnd()%(MAX/8));
        unsigned period = 1+rnd()%129;
        for (unsigned i=0; i<size; i++) {
            unsigned b = rnd();
            switch (test%4) {
                case 0: plain[i]=i%period; break;
                case 1: plain[i]=b; break;
                case 2: plain[i]=i<period || b%31==0 ? b : plain[i-period]; break;
                default: plain[i]=b%5; break;
            }
        }
        int n = LZ4_compress_default((char *)plain,(char *)packed,size,sizeof packed);
        assert(n>0);
        memset(decoded,0xa5,size+16);
        assert(unpack_words(packed,n,decoded+8,size));
        assert(!memcmp(plain,decoded+8,size));
        assert(!unpack_words(packed,n-1,decoded+8,size));
        assert(!unpack_words(packed,n,decoded+8,size-8));
        for (unsigned i=0; i<8; i++)
            assert(decoded[i]==0xa5 && decoded[size+8+i]==0xa5);
    }
    /* Cross-check malformed streams against the original structural walker. */
    for (unsigned test=0;test<10000;test++) {
        unsigned n = 1+rnd()%96;
        for (unsigned i=0;i<n;i++) packed[i] = rnd();
        assert(unpack_words(packed,n,decoded,64)==unpack_block(packed,n,NULL,64));
    }
    assert(!unpack_words(packed+1,4,decoded,8));
    assert(!unpack_words(packed,4,decoded+1,8));
    assert(!unpack_words(packed,4,decoded,7));
    puts("PASS: word LZ4 1024 reference blocks, 10000 parser comparisons, truncation and guards");
}
