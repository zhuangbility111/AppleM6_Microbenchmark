"""GEMM micro-kernels on the SME unit: C += A B on packed panels, a tile of 2 x 2 vectors held in ZA."""
from m6gen import Emitter

e = Emitter(__file__, arch="armv9.2-a+sme2+sme-f64f64")

for name, t, width, elem in (("double", "d", 8, 8), ("float", "s", 16, 4)):
    n = 2 * width  # rows and columns of the tile; 4 tiles of ZA hold it
    ld, st = f"ld1{'d' if t == 'd' else 'w'}", f"st1{'d' if t == 'd' else 'w'}"
    for size, kc, panels in (("l1", 128, 1), ("l2", 128, 64)):
        rows = n * panels
        # Columns of C are vertical slices: column j < width in tiles 0 (upper half) and 1 (lower half), the others
        # in tiles 2 and 3. x16 walks the columns, x15 = distance between them in bytes.
        def columns(op, label):
            """The code that moves the tile, and its pieces for `loops`."""
            code, pieces = ["add x17, x5, #64", "mov x16, x5"], [(panels, ["add x17, x5, #64", "mov x16, x5"])]
            for half in (0, 1):
                column = [f"{op} {{za{2 * half + low}v.{t}[w12, 0]}}, p0{'/z' if op == ld else ''}, [x{16 + low}]" for low in (0, 1)]
                column += ["add x16, x16, x15", "add x17, x17, x15", "add w12, w12, #1", f"cmp w12, #{width}",
                           f"b.ne {label + half}b"]
                code += ["mov w12, #0", f"{label + half}:"] + column
                pieces += [(panels, ["mov w12, #0"]), (panels * width, column)]
            return code, pieces
        inner = [f"{ld} {{z0.{t}-z1.{t}}}, pn8/z, [x3]", f"{ld} {{z2.{t}-z3.{t}}}, pn8/z, [x4]"]
        inner += [f"fmopa za{2 * b + a}.{t}, p0/m, p0/m, z{a}.{t}, z{2 + b}.{t}" for b in (0, 1) for a in (0, 1)]
        inner += [f"add x3, x3, #{n * elem}", f"add x4, x4, #{n * elem}", "subs x7, x7, #1", "b.ne 3b"]
        start = ["mov x3, x10", "mov x5, x13", f"mov x6, #{panels}"]
        (fetch, fetch_pieces), (store, store_pieces) = columns(ld, 4), columns(st, 6)
        tile, done = ["mov x4, x11", f"mov x7, #{kc}"], [f"add x5, x5, #{n * elem}", "subs x6, x6, #1", "b.ne 2b"]
        e.kernel(f"{name}_{n}x{n}_{size}", unit="flop", metric="ops_per_cycle", ops=2 * rows * n * kc,
                 param=n + 64 * n + 4096 * kc + 4096 ** 2 * panels, streaming=True,
                 setup=f"kernels_setup_gemm_{name}", verify=f"kernels_verify_gemm_{name}",
                 what=f"{name}-precision GEMM micro-kernel {n} x {n} with outer products, depth {kc}, "
                      + ("both panels in L1" if panels == 1 else f"{panels} panels of A in L2, B in L1"),
                 explains="dense linear algebra on the matrix unit: how much of its peak a real micro-kernel gets",
                 init=["ldp x10, x11, [x1]", "ldr x13, [x1, #16]", f"mov x15, #{elem * rows}", f"ptrue p0.{t}", f"ptrue pn8.{t}"],
                 body=start + ["2:"] + fetch + tile + ["3:"] + inner + store + done,
                 loops=[(panels * kc, inner), (panels, tile + done), (1, start)] + fetch_pieces + store_pieces,
                 data=dict(level=size, sme=True, read=elem * rows * kc, streams=1))

e.write()
