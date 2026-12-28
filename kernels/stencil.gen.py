"""Jacobi sweeps in NEON assembly, 2 vectors (4 points) per pass of the inner loop. One iteration is one sweep."""
from m6gen import Emitter

e = Emitter(__file__)


def pitch(nx):
    """Distance of two rows in points: rows are padded to whole lines (kernels/setup.c does the same)."""
    return (nx + 15) // 16 * 16


def sweep(name, size, nx, ny, nz, inner, neighbours, verify, what):
    """inner: the inner loop; x3 = centre, x4 = output, x5.. = the neighbours whose distance in points is given."""
    assert (nx - 2) % 4 == 0 and nx < 4096 and ny < 4096
    passes, rows, planes = (nx - 2) // 4, ny - 2, max(nz - 2, 1)
    skip = 8 * (pitch(nx) - (nx - 2))  # bytes from the end of the inner points of a row to those of the next
    first = pitch(nx) + 1 + (pitch(nx) * ny if nz > 1 else 0)  # the first inner point
    pointers = [3, 4] + [5 + k for k in range(len(neighbours))]

    def move(reg, src, points):  # reg = src + 8 * points
        d = 8 * abs(points)
        return [f"movz x15, #{d & 0xffff}", f"movk x15, #{d >> 16}, lsl #16", f"{'add' if points >= 0 else 'sub'} x{reg}, x{src}, x15"]

    init = ["ldp x1, x2, [x1]"] + move(10, 1, first) + move(11, 2, first)
    for k, distance in enumerate(neighbours):
        init += move(20 + k, 10, distance)
    start = ["mov x3, x10", "mov x4, x11"] + [f"mov x{5 + k}, x{20 + k}" for k in range(len(neighbours))]
    row_start = [f"mov x13, #{passes}"]
    inner = inner + [f"add x{p}, x{p}, #32" for p in pointers] + ["subs x13, x13, #1", "b.ne 4b"]
    row_end = [f"add x{p}, x{p}, #{skip}" for p in pointers] + ["subs x14, x14, #1", "b.ne 3b"]
    row = row_start + ["4:"] + inner + row_end
    loops = [(planes * rows * passes, inner), (planes * rows, row_start + row_end)]
    if nz > 1:
        plane_end = [f"add x{p}, x{p}, #{16 * pitch(nx)}" for p in pointers] + ["subs x12, x12, #1", "b.ne 2b"]
        body = start + [f"mov x12, #{planes}", "2:", f"mov x14, #{rows}", "3:"] + row + plane_end
        loops += [(planes, [f"mov x14, #{rows}"] + plane_end), (1, start + [f"mov x12, #{planes}"])]
    else:
        body = start + [f"mov x14, #{rows}", "3:"] + row
        loops += [(1, start + [f"mov x14, #{rows}"])]
    points = passes * 4 * rows * planes
    # How many of the rows that are read side by side lie alike relative to the 256 bytes in which L1 is divided
    places = [8 * d % 256 for d in [0] + neighbours]
    alike = max(places.count(p) for p in places)
    e.kernel(f"{name}_{size}", unit="point", metric="ops_per_cycle", ops=points,
             param=nx + 4096 * ny + 4096 ** 2 * nz, setup="kernels_setup_grid", verify=verify,
             init=init + ["fmov v30.2d, #0.25" if nz == 1 else "fmov v30.2d, #0.125", "fmov v31.2d, #0.5"],
             body=body, loops=loops, what=what,
             data=dict(level=size, read=8 * points, write_new=8 * points, streams=1, alike=alike,
                       plane=8 * pitch(nx) * (ny if nz > 1 else 1)),
             explains="explicit time steps and smoothers on regular grids")


FIVE = [  # v0, v4: sums of the two vectors
    "ldur q0, [x3, #-8]", "ldur q1, [x3, #8]", "ldur q5, [x3, #24]",  # v1 is right of the first and left of the second
    "ldp q2, q6, [x5]", "ldp q3, q7, [x6]",
    "fadd v0.2d, v0.2d, v1.2d", "fadd v4.2d, v1.2d, v5.2d", "fadd v2.2d, v2.2d, v3.2d", "fadd v6.2d, v6.2d, v7.2d",
    "fadd v0.2d, v0.2d, v2.2d", "fadd v4.2d, v4.2d, v6.2d", "fmul v0.2d, v0.2d, v30.2d", "fmul v4.2d, v4.2d, v30.2d",
    "stp q0, q4, [x4]",
]
SEVEN = [
    "ldur q0, [x3, #-8]", "ldur q1, [x3, #8]", "ldur q17, [x3, #24]", "ldp q6, q22, [x3]",
    "ldp q2, q18, [x5]", "ldp q3, q19, [x6]", "ldp q4, q20, [x7]", "ldp q5, q21, [x8]",
    *(line for b in (0, 16) for line in (
        f"fadd v{b}.2d, v{b // 16}.2d, v{b + 1}.2d", f"fadd v{b + 2}.2d, v{b + 2}.2d, v{b + 3}.2d",
        f"fadd v{b + 4}.2d, v{b + 4}.2d, v{b + 5}.2d", f"fadd v{b}.2d, v{b}.2d, v{b + 2}.2d",
        f"fadd v{b}.2d, v{b}.2d, v{b + 4}.2d", f"fmul v{b}.2d, v{b}.2d, v30.2d", f"fmla v{b}.2d, v{b + 6}.2d, v31.2d")),
    "stp q0, q16, [x4]",
]
# The rows are an odd number of lines long: grids whose rows are a power of two of bytes apart run several per cent slower.
for size, nx, ny in (("l1", 78, 18), ("l2", 494, 514), ("mem", 1006, 4095)):
    sweep("jacobi2d", size, nx, ny, 1, FIVE, [-pitch(nx), pitch(nx)], "kernels_verify_jacobi2d",
          f"5-point Jacobi sweep over {nx} x {ny} points, grids in {size.upper()}, three rows in L1")
for size, nx, ny, nz in (("l1", 46, 9, 6), ("l2", 46, 33, 162), ("mem", 142, 129, 450)):
    sweep("jacobi3d", size, nx, ny, nz, SEVEN, [-pitch(nx), pitch(nx), -pitch(nx) * ny, pitch(nx) * ny], "kernels_verify_jacobi3d",
          f"7-point Jacobi sweep over {nx} x {ny} x {nz} points, grids in {size.upper()}, "
          + ("three planes do not fit into L1" if size == "mem" else "three planes in L1"))

e.write()
