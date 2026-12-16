#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "compact.h"

int main(void)
{
    /* One literal, an overlapping match and five final literals. */
    const unsigned char valid[] = {0x13,'A',1,0,0x50,'1','2','3','4','5'};
    unsigned char guarded[15] = {0};
    assert(unpack_block(valid,sizeof valid,NULL,13));
    assert(unpack_block(valid,sizeof valid,guarded+1,13));
    assert(!memcmp(guarded+1,"AAAAAAAA12345",13));
    assert(!guarded[0] && !guarded[14]);
    for (unsigned n=0;n<sizeof valid;n++)
        assert(!unpack_block(valid,n,NULL,13));
    assert(!unpack_block(valid,sizeof valid,NULL,12));
    assert(!unpack_block(valid,sizeof valid,NULL,14));
    unsigned char bad[][4] = {{0,0,0,0},{0,1,0,0},{0xf0,255,255,255},{0x1f,1,1,0}};
    for (unsigned i=0;i<sizeof bad/sizeof bad[0];i++)
        assert(!unpack_block(bad[i],4,NULL,13));
    puts("PASS: LZ4 overlap, truncation, bad references, length and guards");
}
