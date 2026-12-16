ENTRY(_start)
PHDRS {
    mdp PT_LOAD FLAGS(6);
    arb PT_LOAD FLAGS(6);
    ram PT_LOAD FLAGS(5);
    stack PT_LOAD FLAGS(6);
    /* Only a relocating Linux test needs writable simulated kernel RAM. */
    kernel PT_LOAD FLAGS(DEFINED(RELOCATING) ? 7 : 5);
    splash PT_LOAD FLAGS(6);
}
SECTIONS {
    .mdp 0xae00000 : { *(.mdp) } :mdp
    .arb 0xc400000 : { *(.arb) } :arb
    .splash 0xb8000000 (NOLOAD) : { *(.splash) } :splash
    .text BASE : { *(.text) } :ram
    .stack (BASE + 0x380000) : { *(.stack) } :stack
    .nested (BASE + 0x400000) : { *(.nested) } :kernel
}
