// The cycle reference: uint64_t m6_ref_chain(uint64_t iters, void *, void *)
// Eight dependent 64-bit adds per iteration. A register-register add takes one cycle on every core this
// project targets, so the time per add is the cycle time of the core the thread is running on.
// M6_REF_OPS in core.h must match the number of adds in the loop.
	.section __TEXT,__text,regular,pure_instructions
	.globl _m6_ref_chain
	.p2align 4
_m6_ref_chain:
	mov x1, #1
	mov x2, #3
	.p2align 4
1:
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	add x1, x1, x2
	subs x0, x0, #1
	b.ne 1b
	mov x0, x1
	ret
