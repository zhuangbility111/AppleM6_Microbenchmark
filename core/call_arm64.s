// uint64_t m6_call(m6_kernel_fn fn, uint64_t iters, void *a, void *b)
// Runs fn(iters, a, b) and restores every register that belongs to the caller, so that a kernel may use them
// all. A kernel only has to leave sp, x18 and x30 alone.
	.section __TEXT,__text,regular,pure_instructions
	.globl _m6_call
	.p2align 4
_m6_call:
	stp x29, x30, [sp, #-160]!
	mov x29, sp
	stp x19, x20, [sp, #16]
	stp x21, x22, [sp, #32]
	stp x23, x24, [sp, #48]
	stp x25, x26, [sp, #64]
	stp x27, x28, [sp, #80]
	stp d8, d9, [sp, #96]
	stp d10, d11, [sp, #112]
	stp d12, d13, [sp, #128]
	stp d14, d15, [sp, #144]
	mov x9, x0
	mov x0, x1
	mov x1, x2
	mov x2, x3
	blr x9
	ldp x19, x20, [sp, #16]
	ldp x21, x22, [sp, #32]
	ldp x23, x24, [sp, #48]
	ldp x25, x26, [sp, #64]
	ldp x27, x28, [sp, #80]
	ldp d8, d9, [sp, #96]
	ldp d10, d11, [sp, #112]
	ldp d12, d13, [sp, #128]
	ldp d14, d15, [sp, #144]
	ldp x29, x30, [sp], #160
	ret
