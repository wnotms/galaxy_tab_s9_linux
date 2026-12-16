/* Linux-user QEMU harness only. Never linked into boot.img.
 * Execute the actual Image prefix up to the first kernel body instruction.
 * At that boundary substitute a register check and a Linux exit syscall.
 */
    .text
    .global _start
_start:
    mov     x19, sp
    .ifdef TEST_KEYS
    // Map a shared mock observer page supplied by the host on stdin.
    // The host drives button levels without altering the boot code.
    mov     x0, #0xc440000
    mov     x1, #4096
    mov     x2, #3
    mov     x3, #0x11
    mov     x4, xzr
    mov     x5, xzr
    mov     x8, #222
    svc     #0
    mov     x9, #0xc440000
    cmp     x0, x9
    b.ne    .Lmap_fail
    b       .Lmapped
.Lmap_fail:
    mov     x0, #2
    mov     x8, #93
    svc     #0
.Lmapped:
    .endif
    .ifdef TEST_RECOVERY
    // Map synthetic SPMI RW channel 2 (0x0c502000) and IMEM (0x146aa000).
    movz    x0, #0x2000
    movk    x0, #0x0c50, lsl #16
    mov     x1, #4096
    mov     x2, #3
    mov     x3, #0x32                       // MAP_PRIVATE|MAP_ANONYMOUS|MAP_FIXED
    mov     x4, #-1
    mov     x5, xzr
    mov     x8, #222
    svc     #0
    movz    x9, #0x2000
    movk    x9, #0x0c50, lsl #16
    cmp     x0, x9
    b.ne    .Lmap_fail
    mov     w10, #1
    str     w10, [x9, #8]                   // CHNLS ch 2 STATUS = DONE
    movz    x0, #0xa000
    movk    x0, #0x146a, lsl #16
    mov     x1, #4096
    mov     x2, #3
    mov     x3, #0x32
    mov     x4, #-1
    mov     x5, xzr
    mov     x8, #222
    svc     #0
    movz    x9, #0xa000
    movk    x9, #0x146a, lsl #16
    cmp     x0, x9
    b.ne    .Lmap_fail
    .endif
    .ifdef TEST_ICACHE
    // Emulate EL1/EL2 CurrentEL, SCTLR_ELx and IC IALLU under qemu-user EL0.
    movz    x10, #0x1000
    movk    x10, #0x0c44, lsl #16
    adr     x9, .Lsigill_handler
    str     x9, [x10, #32]
    mov     x9, #4                          // SA_SIGINFO
    str     x9, [x10, #40]
    str     xzr, [x10, #48]
    str     xzr, [x10, #56]
    mov     x0, #4                          // SIGILL
    add     x1, x10, #32
    mov     x2, xzr
    mov     x3, #8
    mov     x8, #134                        // rt_sigaction
    svc     #0
    cbz     x0, .Lsig_ok
    mov     x0, #2
    mov     x8, #93
    svc     #0
.Lsigill_handler:
    ldr     x3, [x2, #440]                  // uc_mcontext.pc
    ldr     w4, [x3]
    and     w5, w4, #31
    and     w6, w4, #~31
    movz    x7, #0x1000
    movk    x7, #0x0c44, lsl #16
    // ic iallu = 0xd508751f
    movz    w9, #0x751f
    movk    w9, #0xd508, lsl #16
    cmp     w4, w9
    b.ne    1f
    ldr     x8, [x7, #16]
    add     x8, x8, #1
    str     x8, [x7, #16]
    b       .Lsig_done
1:
    // mrs xRt, CurrentEL = 0xd5384240 | Rt
    movz    w9, #0x4240
    movk    w9, #0xd538, lsl #16
    cmp     w6, w9
    b.ne    2f
    ldr     x8, [x7, #24]
    add     x8, x8, #1
    str     x8, [x7, #24]
    mov     x8, #(TEST_EL << 2)
    b       .Lsig_put
2:
    // mrs xRt, sctlr_el{1,2}
    movz    w9, #0x1000
    .if TEST_EL == 1
    movk    w9, #0xd538, lsl #16
    .else
    movk    w9, #0xd53c, lsl #16
    .endif
    cmp     w6, w9
    b.ne    3f
    ldr     x8, [x7, #0]
    b       .Lsig_put
3:
    // msr sctlr_el{1,2}, xRt
    movz    w9, #0x1000
    .if TEST_EL == 1
    movk    w9, #0xd518, lsl #16
    .else
    movk    w9, #0xd51c, lsl #16
    .endif
    cmp     w6, w9
    b.ne    5f
    mov     x8, xzr
    cmp     w5, #31
    b.eq    4f
    add     x10, x2, #184                   // uc_mcontext.regs
    ldr     x8, [x10, x5, lsl #3]
4:
    str     x8, [x7, #0]
    tst     x8, #0x1000
    b.eq    .Lsig_done
    mov     x8, #1
    str     x8, [x7, #8]
    b       .Lsig_done
5:
    .ifdef TEST_RECOVERY
    // smc #0 = 0xd4000003: verify PSCI SYSTEM_RESET + IMEM + SDAM + UI.
    movz    w9, #0x0003
    movk    w9, #0xd400, lsl #16
    cmp     w4, w9
    b.ne    .Lsig_bad
    add     x10, x2, #184
    ldr     x8, [x10, #0]
    movz    x9, #0x0009
    movk    x9, #0x8400, lsl #16
    cmp     x8, x9
    b.ne    .Lsig_bad
    ldr     x8, [x10, #8]
    ldr     x9, [x10, #16]
    orr     x8, x8, x9
    ldr     x9, [x10, #24]
    orr     x8, x8, x9
    cbnz    x8, .Lsig_bad
    // Verify IMEM restart_reason == 0x77665502
    movz    x10, #0xa65c
    movk    x10, #0x146a, lsl #16
    ldr     w8, [x10]
    movz    w9, #0x5502
    movk    w9, #0x7766, lsl #16
    cmp     w8, w9
    b.ne    .Lsig_bad
    // Verify SPMI RW channel 2 WDATA0 == 0x03 and CMD == 0x480
    movz    x10, #0x2000
    movk    x10, #0x0c50, lsl #16
    ldr     w8, [x10, #0x10]
    cmp     w8, #3
    b.ne    .Lsig_bad
    ldr     w8, [x10, #0x00]
    cmp     w8, #0x480
    b.ne    .Lsig_bad
    // Verify I-cache state matches expectation and SCTLR_ELx was restored.
    ldr     x8, [x7, #0]
    movz    x9, #(TEST_SCTLR_INIT & 65535)
    movk    x9, #((TEST_SCTLR_INIT >> 16) & 65535), lsl #16
    cmp     x8, x9
    b.ne    .Lsig_bad
    ldr     x8, [x7, #16]
    cmp     x8, #TEST_EXPECT_IC
    b.ne    .Lsig_bad
    ldr     x8, [x7, #24]
    cmp     x8, #TEST_EXPECT_EL
    b.ne    .Lsig_bad
    // Export framebuffer for host pixel comparison and exit 0.
    mov     x0, #1
    mov     x1, #0xb8000000
    mov     x2, #0xfa0000
    mov     x8, #64
    svc     #0
    cmp     x0, x2
    b.ne    .Lsig_bad
    mov     x0, #0
    mov     x8, #93
    svc     #0
    .endif
    b       .Lsig_bad
.Lsig_put:
    cmp     w5, #31
    b.eq    .Lsig_done
    add     x10, x2, #184
    str     x8, [x10, x5, lsl #3]
.Lsig_done:
    add     x3, x3, #4
    str     x3, [x2, #440]
    ret
.Lsig_bad:
    mov     x0, #3
    mov     x8, #93
    svc     #0
.Lsig_ok:
    .endif
    adr     x0, .Lfdt
    mov     x1, xzr
    mov     x2, xzr
    mov     x3, xzr
    b       .Limage
    .balign 8
.Lfdt:
    .incbin "probe.dtb"

    .org    0x200000, 0
.Limage:
    .ifdef TEST_DISPLAY
    .incbin "probe.Image", 0, 0x180000
    .section .stack, "aw"
    .incbin "probe.Image", 0x180000, 0x80000
    .section .nested, "ax"
    .incbin "probe.Image", 0x200000, STOP_OFFSET-0x200000
    .else
    .incbin "probe.Image", 0, STOP_OFFSET
    .endif
.Lkernel_body:
    cmp     sp, x19
    b.ne    .Lfail
    .ifdef TEST_TF
    // This stub moved with the kernel. The wrapper DTB did not.
    .ifdef PACKED_PROBE
    movz    x9, #(DT_ADDR & 65535)
    movk    x9, #(DT_ADDR >> 16), lsl #16
    .else
    adrp    x9, .Limage
    add     x9, x9, #(0x180 + (TEST_SLIDE >> 12)), lsl #12
    .endif
    .else
    adrp    x9, .Lfdt
    add     x9, x9, :lo12:.Lfdt
    .endif
    cmp     x0, x9
    b.ne    .Lfail
    orr     x10, x1, x2
    orr     x10, x10, x3
    cbnz    x10, .Lfail
    .ifdef TEST_ICACHE
    movz    x10, #0x1000
    movk    x10, #0x0c44, lsl #16
    ldr     x11, [x10, #0]
    movz    x12, #(TEST_SCTLR_INIT & 65535)
    movk    x12, #((TEST_SCTLR_INIT >> 16) & 65535), lsl #16
    cmp     x11, x12
    b.ne    .Lfail
    ldr     x11, [x10, #8]
    cmp     x11, #TEST_EXPECT_ON
    b.ne    .Lfail
    ldr     x11, [x10, #16]
    cmp     x11, #TEST_EXPECT_IC
    b.ne    .Lfail
    ldr     x11, [x10, #24]
    cmp     x11, #TEST_EXPECT_EL
    b.ne    .Lfail
    .endif
    .ifdef TEST_TF
    mov     x1, x0
    mov     x0, #1
    movz    x2, #(DT_SIZE & 65535)
    movk    x2, #(DT_SIZE >> 16), lsl #16
    mov     x8, #64
    svc     #0
    cmp     x0, x2
    b.ne    .Lfail
    // Export the exact relocated range, including the substituted stub.
    .ifdef PACKED_PROBE
    movz    x1, #(RD_ADDR & 65535)
    movk    x1, #(RD_ADDR >> 16), lsl #16
    .else
    adrp    x1, .Limage + RD_OFFSET
    .endif
    mov     x0, #1
    movz    x2, #(COPY_SIZE & 65535)
    movk    x2, #(COPY_SIZE >> 16), lsl #16
    mov     x8, #64
    svc     #0
    cmp     x0, x2
    b.ne    .Lfail
    .endif
    .ifdef TEST_DISPLAY
    mov     x10, #0xae10000
    add     x10, x10, #6, lsl #12
    ldr     w11, [x10, #0x1c]
    /* Mode 1 models a controller already refreshing automatically.
     * Mode 2 leaves CTL_START set to simulate stalled hardware. */
    cmp     w11, #(TEST_DISPLAY >> 1)
    b.ne    .Lfail
    .if TEST_DISPLAY
    mov     x10, #0xb8000000
    ldr     w11, [x10]
    .ifdef TEST_BG_PIXEL
    movz    w12, #(TEST_BG_PIXEL & 65535)
    movk    w12, #((TEST_BG_PIXEL >> 16) & 65535), lsl #16
    .else
    mov     w12, #0x111e
    movk    w12, #0xff0a, lsl #16
    .endif
    cmp     w11, w12
    b.ne    .Lfail
    /* Export the synthetic framebuffer for an exact host reference check.
     * This Linux syscall is only present in the QEMU harness. */
    mov     x0, #1
    mov     x1, x10
    mov     x2, #0xfa0000
    mov     x8, #64
    svc     #0
    cmp     x0, x2
    b.ne    .Lfail
    .endif
    .endif
    mov     x0, #0
    b       .Lexit
.Lfail:
    mov     x0, #1
.Lexit:
    mov     x8, #93
    svc     #0
    .ifdef FULL_PAYLOAD
    // Fixed test window. .org fails if the stub ever grows past 512 bytes.
    .org    STOP_OFFSET - 0x200000 + 512, 0
    .incbin "probe.Image", STOP_OFFSET + 512
    .endif

    .ifdef TEST_DISPLAY
    /* Synthetic MMIO only in the test process. No access to physical devices. */
    .section .mdp, "aw"
    .org 0x5000
    .long 0x06400a00
    .org 0x5014
    .long 0xb8000000
    .org 0x5024
    .long 10240
    .org 0x5030
    .long 0x600
    .org 0x16014
    .long ((TEST_DISPLAY != 0) & 0x20000)
    .org 0x160f4
    .long 2
    .org 0x362b4
    .long ((TEST_DISPLAY & 1) << 31)
    .section .arb, "aw"
    .ifdef TEST_RECOVERY
    .long 0x70000000, 3
    .org 0x2000
    .long 0x1300, 0x18d00, 0x07100
    .org 0x2d000
    .long 0, 0, 0
    .else
    .long 0x70000000, 2
    .org 0x2000
    .long 0x1300, 0x18d00
    .endif
    .org 0x40008
    .long 1
    .org 0x40028
    .long 1
    .org 0x40038
    .long 1
    .ifdef TEST_ICACHE
    .org 0x41000
    .quad TEST_SCTLR_INIT, 0, 0, 0
    .space 32
    .endif
    .section .splash, "aw", %nobits
    .space 2560*1600*4
    .endif
