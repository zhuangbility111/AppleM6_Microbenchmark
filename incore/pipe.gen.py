"""Pipeline width: how many instructions per cycle a core sustains."""
from m6gen import Emitter

e = Emitter(__file__)

# 1022 nops and the loop's own subs and b.ne: 1024 instructions per iteration. The loop tests
# (incore.branch.loop_N) show that subs and b.ne pass through the pipeline as one operation, so the result is
# the width times 1024/1023.
e.kernel(
    "nop",
    what="sustained instructions per cycle on a stream of nops (no execution unit, no dependency)",
    explains="upper bound for every loop: a body of N instructions, a fused compare and branch counting as one, "
             "needs at least N/width cycles per iteration, "
             "which binds short L1-resident loops such as dot or axpy with many accumulators",
    unit="instr", metric="ops_per_cycle", ops=1024,
    body=["nop"] * 1022,
)

# How many places in the pipeline an instruction takes: one of them in a stream of nops, whose time is that of
# all places divided by the width. Places = cycles per group * width - NOPS. This is the best case: on P an instruction
# of two places can cost three, depending on where it stands among the seven of a cycle.
NOPS = 19
FORMS = {
    "add": ("add x3, x4, x5", "a register add"), "fmadd": ("fmadd d0, d1, d2, d3", "a scalar fused multiply-add"),
    "ldr_q": ("ldr q0, [x1]", "a 128-bit load"), "ldr_q_post": ("ldr q0, [x1], #0", "a 128-bit load with post-increment"),
    "ldrsw_post": ("ldrsw x3, [x1], #0", "a sign-extending load with post-increment"),
    "ldr_d_post": ("ldr d0, [x1], #0", "a double load with post-increment"),
    "ldp_q": ("ldp q0, q1, [x1]", "a pair load of 128-bit vectors"), "ldp_d": ("ldp d0, d1, [x1]", "a pair load of doubles"),
    "str_q": ("str q3, [x1, #512]", "a 128-bit store"), "stp_q": ("stp q3, q3, [x1, #512]", "a pair store of 128-bit vectors"),
    "madd": ("madd x3, x4, x5, x6", "an integer multiply-add"), "add_lsl": ("add x3, x4, x5, lsl #3", "an add with a scaled operand"),
}
for name, (code, what) in FORMS.items():
    e.kernel(
        f"slots_{name}",
        what=f"cycles for {what} together with {NOPS} nops: tells how many places in the pipeline it takes",
        explains="loops limited by the pipeline width: how many instructions of such a loop count twice",
        unit="group", metric="cycles_per_op", ops=24, param=NOPS, setup="m6_setup_small_buffer",
        body=([code] + ["nop"] * NOPS) * 24,
    )

e.write()
