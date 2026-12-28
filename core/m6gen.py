"""Generator for assembly test kernels (arm64, macOS).

A file <group>/<area>.gen.py describes kernels with Emitter.kernel() and ends with Emitter.write().
The build runs it and gets build/gen/<group>/<area>.s (the kernels) and .c (their test declarations),
so a test named <group>.<area>.<name> is always found in <group>/<area>.gen.py.

Shape of every kernel, called as  uint64_t kernel(uint64_t iters, void *a, void *b):

        <init>                  runs once; x0 = iters (>= 1), x1 = a, x2 = b
    1:  <body>                  the measured operations
        subs x0, x0, #1
        b.ne 1b
        <fini>                  runs once
        ret

The framework calls a kernel through a wrapper that saves all registers of the caller, so a kernel may use
x1-x17, x19-x28 and every vector register without saving them. x0 counts the iterations: the body must not
touch it. sp, x18 (reserved by the OS), x29 and x30 are off limits. The label 1 is taken; other local labels in
init/body/fini use 2-9 and stand on a line of their own.

A kernel with streaming=True runs its init, body and fini in streaming mode with ZA enabled. Files with such
kernels pass arch= to the Emitter, and the Makefile assembles files named sme*.gen.py with a compiler that
knows SME2.

The innermost loop of a kernel starts on a 64-byte boundary; a few nops ahead of label 1 see to that. Where a short
loop lies can change its speed by more than ten per cent.

One line is one instruction. The generator counts them, and the framework compares the count with what the
hardware counters see, so a body that is not what its author meant does not go unnoticed. A body with
branches has no fixed count: its author passes the number of instructions as `instr`, or as `loops` how
often each piece of the body is executed, from which it follows. The pieces also go into a file
<out_base>.json, where the performance model finds the code of a kernel.
"""
import json
import os
import re
import sys

METRICS = ("cycles_per_op", "ops_per_cycle")
TIERS = "SPE"

# All patterns are applied to lower-case text; the assembler does not care about case.
_OFF_LIMITS = re.compile(r"\b(?:[xw](?:18|29|30)|w?sp|fp|lr)\b")
_COUNTER = re.compile(r"\b[xw]0\b")
_LABEL = re.compile(r"[2-9]:\Z")
_ANY_LABEL = re.compile(r"[\w.$]+\s*:")
_COND = "(?:eq|ne|cs|hs|cc|lo|mi|pl|vs|vc|hi|ls|ge|lt|gt|le|al|nv)"
_BRANCH = re.compile(rf"(?:b|bc?\.\w+|b{_COND}|cbn?z|tbn?z|cbb?h?{_COND})\Z")
_LEAVES = re.compile(r"(?:bl\w*|br|bra\w*|ret\w*|eret\w*|svc|hvc|smc|brk|hlt|udf)\Z")  # calls, returns, traps
_NAME = re.compile(r"[a-z][a-z0-9_]*\Z")
LOOP_INSTR = 2  # the subs and b.ne that close every loop


class GenError(Exception):
    pass


def _c_string(text):
    out = []
    for ch in text:
        if ch in '"\\':
            out.append("\\" + ch)
        elif " " <= ch <= "~":
            out.append(ch)
        else:
            raise GenError(f"only printable ASCII is allowed in test descriptions: {text!r}")
    return '"' + "".join(out) + '"'


def _statements(full, lines):
    """The lines as lower-case code without comments and labels. One line must hold one instruction."""
    out = []
    for line in lines:
        code = line.split("//")[0].strip().lower()
        if not code or _LABEL.match(code):
            continue
        if ";" in code or "%%" in code or "\n" in code or _ANY_LABEL.match(code):
            raise GenError(f"{full}: write one instruction or one label (2-9) per line: {line!r}")
        if code.startswith("."):
            raise GenError(f"{full}: assembler directives are not allowed in kernels: {line!r}")
        if _LEAVES.match(code.split()[0]):
            raise GenError(f"{full}: kernels must not call, return or trap: {line!r}")
        if _OFF_LIMITS.search(code):
            raise GenError(f"{full}: sp, x18, x29 and x30 are off limits: {line!r}")
        out.append(code)
    return out


class Emitter:
    def __init__(self, spec_file, arch=None):
        """spec_file is the *.gen.py file itself (pass __file__); it fixes the <group>.<area> prefix.
        arch is the operand of an .arch directive for instructions beyond the assembler's default."""
        self.arch = arch
        path = os.path.abspath(spec_file)
        base = os.path.basename(path)
        if not base.endswith(".gen.py"):
            raise GenError(f"{spec_file}: generator files are named <area>.gen.py")
        self.source = os.path.join(os.path.basename(os.path.dirname(path)), base)
        self.prefix = f"{os.path.basename(os.path.dirname(path))}.{base[:-len('.gen.py')]}"
        if not all(_NAME.match(part) for part in self.prefix.split(".")):
            raise GenError(f"{spec_file}: directory and file name must be lower-case identifiers")
        self.kernels = []

    def kernel(self, name, *, what, explains, unit, metric, ops, body, init=(), fini=(), param=0, setup=None,
               tiers=TIERS, instr=None, loops=None, data=None, streaming=False, verify=None):
        """Adds one kernel and its test declaration.

        what      one line: what is measured
        explains  which HPC kernel behaviour the number explains
        unit      what one operation is ("add", "load", ...)
        metric    headline number: "cycles_per_op" for a latency, "ops_per_cycle" for a rate
        ops       measured operations in one pass through `body`
        body      assembly lines of the loop body; init / fini: lines before / after the loop
        param     sweep parameter handed to the setup function and stored with the result
        setup     name of a C function of type m6_setup_fn that prepares a and b, or None
        tiers     tiers the test applies to, e.g. "SP"
        instr     instructions one iteration executes, the closing subs and b.ne included; required when
                  the body has branches, otherwise counted here
        loops     instead of instr: [(how often per iteration, lines), ...], together the whole body but for the
                  labels
        data      anything else the model needs to know about the kernel, e.g. the bytes it moves
        streaming run the kernel in streaming mode with ZA enabled (SME)
        verify    name of a C function of type m6_verify_fn that checks the result of one iteration, or None
        """
        full = f"{self.prefix}.{name}"
        if not _NAME.match(name):
            raise GenError(f"{full}: test names are lower-case identifiers")
        if any(k["name"] == name for k in self.kernels):
            raise GenError(f"{full}: defined twice")
        if metric not in METRICS:
            raise GenError(f"{full}: metric must be one of {METRICS}")
        if not (what and explains and unit):
            raise GenError(f"{full}: what, explains and unit are required")
        if not (isinstance(ops, int) and ops >= 1):
            raise GenError(f"{full}: ops must be a positive integer")
        if not body:
            raise GenError(f"{full}: empty loop body")
        if not tiers or any(t not in TIERS for t in tiers):
            raise GenError(f"{full}: tiers must be a non-empty combination of {TIERS}")
        init, body, fini = list(init), list(body), list(fini)
        _statements(full, init + fini)
        code = _statements(full, body)
        if loops is not None:
            pieces = [(int(times), _statements(full, lines)) for times, lines in loops]
            if sorted(c for _, lines in pieces for c in lines) != sorted(code):
                raise GenError(f"{full}: the pieces in loops are not the instructions of the body")
            total = sum(times * len(lines) for times, lines in pieces) + LOOP_INSTR
            if instr not in (None, total):
                raise GenError(f"{full}: instr is {instr}, but loops add up to {total}")
            instr, loops = total, pieces
        elif any(_BRANCH.match(c.split()[0]) for c in code):
            if not (isinstance(instr, int) and instr > LOOP_INSTR):
                raise GenError(f"{full}: a body with branches must declare its instructions per iteration (instr)")
        else:
            counted = len(code) + LOOP_INSTR
            if instr not in (None, counted):
                raise GenError(f"{full}: instr is {instr}, but an iteration has {counted} instructions")
            instr = counted
        if any(_COUNTER.search(c) for c in code):
            raise GenError(f"{full}: the body must not use x0, the iteration counter")
        self.kernels.append(dict(name=name, what=what, explains=explains, unit=unit, metric=metric, ops=ops,
                                 body=body, init=init, fini=fini, param=int(param), setup=setup, tiers=tiers,
                                 instr=instr, loops=loops, data=data, streaming=streaming, verify=verify))

    @staticmethod
    def _lead(kernel):
        """Number of nops ahead of label 1 that put the start of the innermost loop on a 64-byte boundary. With several
        inner loops it is the one that executes the most instructions, as far as `loops` tells."""
        code = [line.split("//")[0].strip().lower() for line in kernel["body"]]
        code = [c for c in code if c]
        starts, ahead = {}, 0  # label -> instructions ahead of it
        inner = 0
        weight = {}
        for times, lines in kernel["loops"] or []:
            for c in lines:
                weight[c] = max(weight.get(c, 0), times)
        best = -1
        for c in code:
            if _LABEL.match(c):
                if c[0] in starts:
                    raise GenError(f"{kernel['name']}: label {c[0]} is defined twice in the body")
                starts[c[0]] = ahead
                continue
            ahead += 1
            target = re.search(r"\b([2-9])b\Z", c)
            if target and target[1] in starts:
                heat = weight.get(c, 0) if kernel["loops"] else starts[target[1]]
                if heat > best:
                    best, inner = heat, starts[target[1]]
        return -inner % 16

    def symbol(self, name):
        return "m6k_" + self.prefix.replace(".", "_") + "_" + name

    def _asm(self):
        out = [f"// Generated by core/m6gen.py from {self.source}. Do not edit.",
               *([f"\t.arch {self.arch}"] if self.arch else []), "\t.section __TEXT,__text,regular,pure_instructions"]
        for k in self.kernels:
            sym = self.symbol(k["name"])
            out += ["", f"// {self.prefix}.{k['name']}: {k['what']}", f"\t.globl _{sym}", "\t.p2align 4", f"_{sym}:"]
            out += ["\tsmstart"] if k["streaming"] else []
            out += ["\t" + line for line in k["init"]]
            out += ["\t.p2align 6"] + ["\tnop"] * self._lead(k) + ["1:"]
            out += ["\t" + line for line in k["body"]]
            out += ["\tsubs x0, x0, #1", "\tb.ne 1b"]
            out += ["\t" + line for line in k["fini"]]
            out += ["\tsmstop"] if k["streaming"] else []
            out += ["\tret"]
        return "\n".join(out) + "\n"

    def _c(self):
        out = [f"// Generated by core/m6gen.py from {self.source}. Do not edit.", '#include "m6.h"', ""]
        out += [f"uint64_t {self.symbol(k['name'])}(uint64_t, void *, void *);" for k in self.kernels]
        for setup in sorted({k["setup"] for k in self.kernels if k["setup"]}):
            out.append(f"int {setup}(const struct m6_test *, struct m6_args *);")
        for verify in sorted({k["verify"] for k in self.kernels if k["verify"]}):
            out.append(f"int {verify}(const struct m6_test *, const struct m6_args *, uint64_t);")
        out += ["", "static const struct m6_test tests[] = {"]
        for k in self.kernels:
            if set(k["tiers"]) == set(TIERS):
                tiers = "M6_TIERS_ALL"
            else:
                tiers = " | ".join(f"M6_TIER_BIT(M6_TIER_{t})" for t in TIERS if t in k["tiers"])
            out += ["    {",
                    f"        .name = {_c_string(self.prefix + '.' + k['name'])},",
                    f"        .what = {_c_string(k['what'])},",
                    f"        .explains = {_c_string(k['explains'])},",
                    f"        .unit = {_c_string(k['unit'])},",
                    f"        .metric = {_c_string(k['metric'])},",
                    f"        .fn = {self.symbol(k['name'])},",
                    f"        .ops_per_iter = {k['ops']},",
                    f"        .instr_per_iter = {k['instr']},",
                    f"        .param = {k['param']},",
                    f"        .setup = {k['setup'] or 'NULL'},",
                    f"        .verify = {k['verify'] or 'NULL'},",
                    f"        .tiers = {tiers},",
                    "    },"]
        out += ["};", "",
                "static void add_tests(void) {",
                "    for (size_t i = 0; i < sizeof tests / sizeof tests[0]; i++) m6_add_test(&tests[i]);",
                "}",
                "M6_REGISTER(add_tests);"]
        return "\n".join(out) + "\n"

    def write(self, out_base=None):
        """Writes <out_base>.s and <out_base>.c; out_base defaults to the first command-line argument."""
        if out_base is None:
            if len(sys.argv) != 2:
                raise SystemExit(f"usage: {sys.argv[0]} OUT_BASE   (writes OUT_BASE.s and OUT_BASE.c)")
            out_base = sys.argv[1]
        if not self.kernels:
            raise GenError(f"{self.source}: no kernels defined")
        os.makedirs(os.path.dirname(os.path.abspath(out_base)), exist_ok=True)
        with open(out_base + ".s", "w") as f:
            f.write(self._asm())
        with open(out_base + ".c", "w") as f:
            f.write(self._c())
        modelled = {f"{self.prefix}.{k['name']}": {"ops": k["ops"], "loops": k["loops"], "data": k["data"]}
                    for k in self.kernels if k["loops"] is not None}
        if modelled:
            with open(out_base + ".json", "w") as f:
                json.dump(modelled, f, indent=1)
