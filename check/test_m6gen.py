"""The rules of the assembly generator: what it refuses, what it counts and what it writes."""
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))
from m6gen import Emitter, GenError  # noqa: E402

GOOD = dict(what="w", explains="e", unit="add", metric="cycles_per_op", ops=2, body=["add x1, x1, x2", "add x1, x1, x2"])


def emitter():
    return Emitter("/somewhere/incore/area.gen.py")


class Rules(unittest.TestCase):
    def refuses(self, name="t", **change):
        with self.assertRaises(GenError):
            emitter().kernel(name, **{**GOOD, **change})

    def accepts(self, **change):
        e = emitter()
        e.kernel("t", **{**GOOD, **change})
        return e.kernels[0]

    def test_registers_off_limits(self):
        for line in ("mov x18, x1", "mov w18, w1", "mov X18, x1", "mov x29, x1", "MOV X30, X1", "mov x1, lr", "mov x1, fp",
                     "add x1, sp, #16", "str x1, [SP, #-16]!"):
            for part in ("body", "init", "fini"):
                with self.subTest(line=line, part=part):
                    self.refuses(**{part: [line]})

    def test_free_registers(self):
        self.accepts(body=["add x1, x17, x2", "fmla v7.2d, v16.2d, v31.2d", "ldr q0, [x2, #128]", "mov x3, #18",
                           "mov x19, x28", "fmov d8, d15", "fmla z0.d, p0/m, z9.d, z1.d"])

    def test_iteration_counter(self):
        self.refuses(body=["add x0, x0, #1"])
        self.refuses(body=["cmp w0, #3"])
        self.refuses(body=["ADD X0, X0, #1"])
        self.accepts(init=["mov x9, x0"], fini=["mov x0, x1"])

    def test_one_instruction_per_line(self):
        self.refuses(body=["nop; nop"])
        self.refuses(body=["nop %% nop"])
        self.refuses(body=["2: nop"])
        self.refuses(body=["loop:"])
        self.accepts(body=["mova {z0.d-z3.d}, za0h.d[w12, 0:3]"])
        self.refuses(body=[".rept 4", "nop", ".endr"])
        self.refuses(body=[".p2align 4"])
        self.refuses(body=["bl _printf"])
        self.refuses(body=["blr x3"])
        self.refuses(body=["BL _foo"])
        self.refuses(body=["ret"])
        self.refuses(body=["svc #0x80"])
        self.refuses(body=[".inst 0xd503201f"])
        self.accepts(body=["bic x1, x1, x2", "bsl v0.16b, v1.16b, v2.16b", "bfi x1, x2, #3, #4"])

    def test_declaration(self):
        self.refuses(name="Bad")
        self.refuses(metric="seconds")
        self.refuses(what="")
        self.refuses(explains="")
        self.refuses(ops=0)
        self.refuses(ops=1.5)
        self.refuses(body=[])
        self.refuses(tiers="X")
        e = emitter()
        e.kernel("t", **GOOD)
        with self.assertRaises(GenError):
            e.kernel("t", **GOOD)

    def test_instruction_count(self):
        self.assertEqual(self.accepts()["instr"], 4)
        self.assertEqual(self.accepts(body=["nop", "// a comment", "", "nop // trailing", "NOP"])["instr"], 5)
        self.assertEqual(self.accepts(instr=4)["instr"], 4)
        self.refuses(instr=5)
        loop = ["mov x3, #4", "2:", "subs x3, x3, #1", "b.ne 2b"]
        self.refuses(body=loop)
        for branch in ("bne 2b", "B.NE 2b", "b 2b", "cbz x3, 2b", "CBNZ x3, 2b", "tbz x3, #1, 2b", "tbnz x3, #1, 2b", "bc.lt 2b", "b.first 2b"):
            self.refuses(body=["2:", branch])
        self.assertEqual(self.accepts(body=loop, instr=11)["instr"], 11)


class Output(unittest.TestCase):
    def test_assembly_and_declaration(self):
        e = emitter()
        e.kernel("t", **{**GOOD, "init": ["mov x2, #1"], "fini": ["mov x0, x1"], "param": 7, "setup": "s", "tiers": "SP"})
        with tempfile.TemporaryDirectory() as tmp:
            base = os.path.join(tmp, "area")
            e.write(base)
            with open(base + ".s") as f:
                asm = f.read()
            with open(base + ".c") as f:
                decl = f.read()
            subprocess.check_call(["clang", "-c", "-o", base + ".o", base + ".s"])
        body = [line.strip() for line in asm.splitlines()]
        start = body.index("_m6k_incore_area_t:")
        self.assertEqual(body[start:], ["_m6k_incore_area_t:", "mov x2, #1", ".p2align 6", "1:", "add x1, x1, x2",
                                        "add x1, x1, x2", "subs x0, x0, #1", "b.ne 1b", "mov x0, x1", "ret"])
        for text in ('.name = "incore.area.t"', ".ops_per_iter = 2,", ".instr_per_iter = 4,", ".param = 7,", ".setup = s,",
                     ".tiers = M6_TIER_BIT(M6_TIER_S) | M6_TIER_BIT(M6_TIER_P),"):
            self.assertIn(text, decl)

    def test_streaming_kernels(self):
        e = Emitter("/somewhere/incore/sme.gen.py", arch="armv9-a+sme")
        e.kernel("t", **{**GOOD, "streaming": True, "init": ["zero {za}"], "body": ["fmla z0.d, p0/m, z9.d, z1.d"],
                         "fini": ["fmov x0, d0"], "ops": 1})
        lines = [line.strip() for line in e._asm().splitlines()]
        self.assertIn(".arch armv9-a+sme", lines)
        self.assertEqual(lines[lines.index("_m6k_incore_sme_t:") + 1:],
                         ["smstart", "zero {za}", ".p2align 6", "1:", "fmla z0.d, p0/m, z9.d, z1.d", "subs x0, x0, #1",
                          "b.ne 1b", "fmov x0, d0", "smstop", "ret"])

    def test_the_innermost_loop_is_aligned(self):
        def lead(body, loops):
            e = emitter()
            e.kernel("t", **{**GOOD, "body": body, "loops": loops})
            lines = [line.strip() for line in e._asm().splitlines()]
            start = lines.index(".p2align 6", lines.index("_m6k_incore_area_t:"))
            return lines.index("1:") - start - 1
        inner = ["add x1, x1, x2", "subs x3, x3, #1", "b.ne 3b"]
        outer = ["subs x4, x4, #1", "b.ne 2b"]
        body = ["mov x4, #9", "2:", "mov x3, #9", "nop", "3:"] + inner + outer
        pieces = [(81, inner), (9, ["mov x3, #9", "nop"] + outer), (1, ["mov x4, #9"])]
        self.assertEqual(lead(body, pieces), 13)  # 3 instructions ahead of label 3
        self.assertEqual(lead(["nop"] * 16 + ["2:", "subs x3, x3, #1", "b.ne 2b"], [(1, ["nop"] * 16), (5, ["subs x3, x3, #1", "b.ne 2b"])]), 0)

    def test_labels_are_defined_once(self):
        e = emitter()
        e.kernel("t", **{**GOOD, "body": ["2:", "nop", "b.ne 2b", "2:", "nop", "b.ne 2b"], "instr": 6})
        with self.assertRaises(GenError):
            e._asm()

    def test_descriptions_become_valid_c_strings(self):
        e = emitter()
        e.kernel("t", **{**GOOD, "what": 'a "quoted" back\\slash'})
        self.assertIn('.what = "a \\"quoted\\" back\\\\slash"', e._c())
        e = emitter()
        e.kernel("t", **{**GOOD, "what": "caf\u00e9"})
        with self.assertRaises(GenError):
            e._c()


if __name__ == "__main__":
    unittest.main()
