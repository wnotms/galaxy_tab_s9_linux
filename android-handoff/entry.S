/* SM-X710, ABL raw arm64 Image entry. No EFI services, MMU, stack or C runtime.
 * Preserve ABL's x0 (FDT), x1-x3 and original SP. */
    .section .text, "ax"
    .global _start
_start:
    b       .Lhandoff
    .long   0
    .quad   0                               // text_offset, same as nested Image
    .quad   ANDROID_OFFSET + ANDROID_RUNTIME_SIZE
    .quad   ANDROID_FLAGS
    .quad   0, 0, 0
    .ascii  "ARM\x64"
    .long   0                               // raw entry, no PE header

.Lhandoff:
    .ifdef BOOT_MENU
    mov     x9, sp
    adrp    x10, android_start
    add     x10, x10, :lo12:android_start
    mov     sp, x10
    stp     x9, x30, [sp, #-16]!
    stp     x0, x1, [sp, #-16]!
    stp     x2, x3, [sp, #-16]!
    bl      menu
    .ifdef DUAL_BOOT
    cbnz    x0, .Llinux
    .endif
    ldp     x2, x3, [sp], #16
    ldp     x0, x1, [sp], #16
    ldp     x9, x30, [sp], #16
    mov     sp, x9
    b       android_start
    .ifdef DUAL_BOOT
    // x0 points to the Linux-only FDT. Cells are big endian and only
    // four-byte aligned. No stack or persistent storage is needed here.
    .macro stamp offset
    .ifdef DT_TIMING
    dsb     sy
    isb
    mrs     x16, cntvct_el0
    rev     x16, x16
    lsr     x17, x16, #32
    str     w16, [x0, #(DT_TIMING + \offset)]
    str     w17, [x0, #(DT_TIMING + \offset + 4)]
    .endif
    .endm
.Llinux:
    // x0 is the dedicated mainline FDT. Discard saved Android arguments.
    add     sp, sp, #32
    ldp     x9, x30, [sp], #16
    mov     sp, x9
    // Linux is now committed. Only this path may reuse the tail of
    // Android's RAM copy. The original boot partition is never touched.
    .ifdef PACKED_IMAGE
    // C already expanded the payload. Clean the complete output span.
    adrp    x10, final_start
    and     x10, x10, #-0x200000
    sub     x15, x10, #RD_GAP_PAGES, lsl #12
    ldr     x13, =RAW_BYTES
    add     x13, x13, x10
    .else
    adrp    x10, linux_start
    and     x11, x10, #0x1fffff
    .ifdef DT_TIMING
    cbnz    x11, .Lmove
    stamp   32
    b       .Lenter
.Lmove:
    .else
    cbz     x11, .Lenter
    .endif
    sub     x10, x10, x11
    adrp    x12, rd_start
    sub     x13, x12, x11
    adrp    x14, linux_file_end
    add     x14, x14, :lo12:linux_file_end
    mov     x15, x13
    // Destination is lower. Copy forward, including initrd and padding.
.Lcopy:
    ldp     x1, x2, [x12]
    ldp     x3, x4, [x12, #16]
    ldp     x5, x6, [x12, #32]
    ldp     x7, x8, [x12, #48]
    stp     x1, x2, [x13]
    stp     x3, x4, [x13, #16]
    stp     x5, x6, [x13, #32]
    stp     x7, x8, [x13, #48]
    add     x12, x12, #64
    add     x13, x13, #64
    cmp     x12, x14
    b.lo    .Lcopy
    .endif
    stamp   32
    // Clean the copied span to PoC, then discard stale instructions.
    mrs     x9, ctr_el0
    mov     x8, #4
    ubfx    x12, x9, #16, #4
    lsl     x12, x8, x12
.Lclean:
    dc      cvac, x15
    add     x15, x15, x12
    cmp     x15, x13
    b.lo    .Lclean
    dsb     sy
    and     x9, x9, #15
    lsl     x12, x8, x9
    mov     x15, x10
.Linvalidate:
    ic      ivau, x15
    add     x15, x15, x12
    cmp     x15, x13
    b.lo    .Linvalidate
.Lenter:
    stamp   40
    mov     x1, xzr
    mov     x2, xzr
    mov     x3, xzr
    dsb     sy
    isb
    br      x10
    .endif
    .section .android, "ax"
    .global android_start
android_start:
    .else
    // Keep this position independent. The original Image runs in place and
    // executes its own code0/code1, including its branch to primary_entry.
    b       .Landroid

    .org    ANDROID_OFFSET, 0
.Landroid:
    .endif
    .incbin "android.Image"
