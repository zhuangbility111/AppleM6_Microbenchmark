"""GEMM micro-kernels in NEON assembly: C += A B on packed panels, A of 8 rows, B of 4, 5 or 6 columns."""
from m6gen import Emitter

e = Emitter(__file__)

MR = 8
for nr in (4, 5, 6):
    for size, kc, panels in (("l1", 256, 1), ("l2", 256, 128)):
        rows = MR * panels
        acc = [[8 + 4 * j + i for i in range(4)] for j in range(nr)]  # 4 registers hold a column of the tile
        # x5 = tile of C; columns are `rows` doubles apart, x15 = that in bytes
        def each_column(op):
            code = ["mov x16, x5"]
            for j in range(nr):
                code += [f"{op} q{acc[j][0]}, q{acc[j][1]}, [x16]", f"{op} q{acc[j][2]}, q{acc[j][3]}, [x16, #32]"]
                code += ["add x16, x16, x15"] if j < nr - 1 else []
            return code
        inner = ["ldp q0, q1, [x3]", "ldp q2, q3, [x3, #32]", "ldp q4, q5, [x4]"]
        inner += ["ldr q6, [x4, #32]"] if nr == 6 else ["ldr d6, [x4, #32]"] if nr == 5 else []
        inner += [f"fmla v{acc[j][i]}.2d, v{i}.2d, v{4 + j // 2}.d[{j % 2}]" for j in range(nr) for i in range(4)]
        inner += [f"add x3, x3, #{8 * MR}", f"add x4, x4, #{8 * nr}", "subs x7, x7, #1", "b.ne 3b"]
        tile = each_column("ldp") + ["mov x4, x11", f"mov x7, #{kc}"]
        done = each_column("stp") + [f"add x5, x5, #{8 * MR}", "subs x6, x6, #1", "b.ne 2b"]
        start = ["mov x3, x10", "mov x5, x12", f"mov x6, #{panels}"]
        e.kernel(f"neon_8x{nr}_{size}", unit="flop", metric="ops_per_cycle", ops=2 * rows * nr * kc,
                 param=MR + 64 * nr + 4096 * kc + 4096 ** 2 * panels,
                 setup="kernels_setup_gemm_double", verify="kernels_verify_gemm_double",
                 what=f"double-precision GEMM micro-kernel 8 x {nr}, depth {kc}, "
                      + ("both panels in L1" if panels == 1 else f"{panels} panels of A in L2, B in L1"),
                 explains="dense linear algebra; the shape decides how many accumulators there are and how often each "
                          "of them is used",
                 init=["ldp x10, x11, [x1]", "ldr x12, [x1, #16]", f"mov x15, #{8 * rows}"],
                 body=start + ["2:"] + tile + ["3:"] + inner + done,
                 loops=[(panels * kc, inner), (panels, tile + done), (1, start)],
                 data=dict(level=size, read=8 * rows * kc, streams=1))

e.write()
