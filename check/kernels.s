// Kernels with a known answer for the self-check of the framework (check/m6check.c).
// Same calling convention as the test kernels: uint64_t kernel(uint64_t iters, void *, void *).
	.section __TEXT,__text,regular,pure_instructions

// 16 dependent one-cycle operations that are not adds: 1 cycle per operation, 18 instructions.
	.globl _m6c_chain
	.p2align 4
_m6c_chain:
	mov x1, #1
	mov x2, #3
	.p2align 4
1:
	.rept 8
	eor x1, x1, x2
	sub x1, x1, x2
	.endr
	subs x0, x0, #1
	b.ne 1b
	mov x0, x1
	ret

// Eight such operations, each followed by a nop: counted as 16 operations, half a cycle each; 18 instructions.
// (Two independent chains would not do: running side by side they fall short of one cycle per link.)
	.globl _m6c_diluted_chain
	.p2align 4
_m6c_diluted_chain:
	mov x1, #1
	mov x2, #3
	.p2align 4
1:
	.rept 8
	eor x1, x1, x2
	nop
	.endr
	subs x0, x0, #1
	b.ne 1b
	mov x0, x1
	ret

// 254 nops: a rate that depends on the tier, for comparing the two timing backends; 256 instructions.
	.globl _m6c_nops
	.p2align 4
_m6c_nops:
	.p2align 4
1:
	.rept 254
	nop
	.endr
	subs x0, x0, #1
	b.ne 1b
	ret
