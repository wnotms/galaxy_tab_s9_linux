ENTRY(_start)
SECTIONS {
    . = 0;
    .text : {
        *entry.o(.text)
        *(.text .text.*)
        *(.rodata .rodata.*)
        *(.masks)
    }
    .unexpected : { *(.data* .bss* .got* .plt* .rela* COMMON) }
    ASSERT(SIZEOF(.unexpected) == 0, "Menu needs runtime initialization or relocation")
    ASSERT(. <= 0x1f0000, "Menu overlaps the 64 KiB stack")
    .android 0x200000 : { *(.android) }
    /DISCARD/ : { *(.comment .note* .eh_frame*) }
}
