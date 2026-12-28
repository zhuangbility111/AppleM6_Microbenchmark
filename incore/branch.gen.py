"""Branches: what a short loop costs per iteration and what a mispredicted branch costs."""
from m6gen import Emitter

e = Emitter(__file__)

# The loop of the generator itself is the test: N instructions, the last of which is the taken branch.
for n in list(range(3, 13)) + [14, 16, 20, 24, 28, 32]:
    e.kernel(
        f"loop_{n}",
        what=f"cycles per iteration of a loop of {n} instructions ({n - 2} nops, subs, b.ne)",
        explains="lower bound for loops with short bodies: a dot product with few accumulators, the inner loop "
                 "over a short row of a sparse matrix",
        unit="iter", metric="cycles_per_op", ops=1, param=n,
        body=["nop"] * (n - 2),
    )

# Two loops with the same instructions. In the first the branch follows a bit of a pseudo-random sequence
# (xorshift, period 2^64-1, so no predictor can learn it) and is mispredicted half of the time; in the
# second it follows a constant. Twice the difference is the cost of one misprediction. Both sides of the
# branch have two instructions, so the number of instructions does not depend on the outcome.
XORSHIFT = ["eor x3, x3, x3, lsl #13", "eor x3, x3, x3, lsr #7", "eor x3, x3, x3, lsl #17"]
for name, tested, what in (("random", "x3", "a random bit"), ("constant", "x4", "a constant")):
    e.kernel(
        f"follows_{name}",
        what=f"cycles per iteration of a loop with a forward branch that follows {what}",
        explains="cost of an unpredictable loop end: SpMV over short rows of irregular length mispredicts about "
                 "once per row (cost of one misprediction = 2 x (follows_random - follows_constant))",
        unit="branch", metric="cycles_per_op", ops=1,
        init=["mov x3, #0x2545", "movk x3, #0xF491, lsl #16", "movk x3, #0x4F6C, lsl #32", "movk x3, #0xDD1D, lsl #48",
              "mov x4, #0", "mov x5, #0"],
        body=XORSHIFT + [f"tbz {tested}, #0, 2f", "add x5, x5, #1", "b 3f", "2:", "add x5, x5, #2", "nop", "3:"],
        instr=8,
        fini=["mov x0, x5"],
    )

# Inner loops whose length changes from row to row, as over the rows of a sparse matrix. The sequence of lengths
# (1 to 15, random, 8 on average) repeats after N rows: as long as the branch predictor remembers it, the ends of the
# inner loops cost little. Then the same with rows of constant length: leaving a loop is free when it is short (on E it always costs
# a few cycles), costs a few cycles when it is longer, and a misprediction when it is so long that the predictor does not
# see its end coming.
for n in (16, 64, 256, 1024, 4096, 16384, 65536):
    e.kernel(
        f"rows_random_{n}",
        what=f"cycles per row of an inner loop of random length (1 to 15 passes, 8 on average); the sequence repeats after {n} rows",
        explains="SpMV with rows of irregular length: how large the matrix must be before every row costs a misprediction",
        unit="row", metric="cycles_per_op", ops=n, param=n, setup="incore_setup_row_lengths",
        # the lengths add up to exactly 8 n
        loops=[(1, ["mov x3, x1", f"movz x4, #{n & 0xffff}", f"movk x4, #{n >> 16}, lsl #16"]),
               (n, ["ldrb w5, [x3], #1", "subs x4, x4, #1", "b.ne 2b"]), (8 * n, ["add x6, x6, #1", "subs x5, x5, #1", "b.ne 3b"])],
        body=["mov x3, x1", f"movz x4, #{n & 0xffff}", f"movk x4, #{n >> 16}, lsl #16", "2:", "ldrb w5, [x3], #1", "3:",
              "add x6, x6, #1", "subs x5, x5, #1", "b.ne 3b", "subs x4, x4, #1", "b.ne 2b"],
    )
for n in (4, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 255):
    row, inner = ["ldrb w5, [x3], #1", "subs x4, x4, #1", "b.ne 2b"], ["add x6, x6, #1", "subs x5, x5, #1", "b.ne 3b"]
    e.kernel(
        f"rows_of_{n}",
        what=f"cycles per row of an inner loop of constant length ({n} passes of one cycle), 4096 rows",
        explains="SpMV with regular rows, stencils and blocked loops with short inner loops: what the end of the inner loop costs",
        unit="row", metric="cycles_per_op", ops=4096, param=-n, setup="incore_setup_row_lengths",
        loops=[(1, ["mov x3, x1", "mov x4, #4096"]), (4096, row), (n * 4096, inner)],
        body=["mov x3, x1", "mov x4, #4096", "2:", row[0], "3:"] + inner + row[1:],
    )

e.write()
