"""How results are combined over the invocations, and what the summary shows."""
import json
import os
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "analysis"))
import results  # noqa: E402
import summarize  # noqa: E402


def record(median=0.25, status="ok", quartiles=None, **change):
    stats = None if median is None else {"median": median, "q1": median, "q3": median}
    if status == "unsteady":
        stats.update(quartiles or {})
    return {**{"type": "result", "test": "incore.a.b", "tier": "S", "status": status, "metric": "cycles_per_op",
               "unit": "op", "cycles_per_op": stats}, **change}


def team(median, status="ok"):
    return {"type": "team", "test": "incore.a.b", "tier": "A", "threads": 4, "status": status, "metric": "ops_per_cycle",
            "unit": "op", "ops_per_ns": {"median": median, "q1": median, "q3": median}}


class Combining(unittest.TestCase):
    def check(self, records, status, value, limit=0.02):
        c = results.Combined(records, limit)
        self.assertEqual(c.status, status)
        if value is None:
            self.assertIsNone(c.value)
        else:
            self.assertAlmostEqual(c.value, value)

    def test_agreeing_invocations(self):
        self.check([record(1.0), record(1.01), record(1.005)], "ok", 1.005)
        self.check([record(1.0), record(1.0), record(1.0), record(9.0, "slowed"), record(None, "failed")], "ok", 1.0)

    def test_too_few_good_invocations(self):
        self.check([record(1.0)], "few", 1.0)
        self.check([record(1.0), record(1.0), record(7.0, "mismatch")], "few", 1.0)

    def test_disagreeing_invocations(self):
        self.check([record(1.0), record(1.0), record(1.03)], "varies", 1.0)
        self.check([record(1.0), record(2.0)], "varies", 1.5)

    def test_unsteady_invocations_that_show_another_value(self):
        good = [record(1.0)] * 3
        self.check(good + [record(1.5, "unsteady")] * 7, "varies", 1.0)
        self.check(good + [record(1.0, "unsteady", {"q3": 3.0})], "varies", 1.0)
        self.check(good + [record(1.01, "unsteady", {"q1": 0.985, "q3": 1.015})], "ok", 1.0)

    def test_different_settings_are_refused(self):
        def load(*changes):
            """One result under the usual settings and one for every given change of them."""
            lines = []
            for change in ({}, *changes):
                lines += [{"type": "run", "tier": "E", "e_mode": "fill", "max_spread": 0.02, "warm_ms_per_mib": 6, "warm_ms_max": 300, **change},
                          record(tier="E")]
            with tempfile.TemporaryDirectory() as tmp:
                path = pathlib.Path(tmp)
                (path / "results.jsonl").write_text("\n".join(json.dumps(x) for x in lines))
                return results.load([path])
        self.assertEqual(load({}, {})[1][("incore.a.b", "E")].status, "ok")
        for change in ({"e_mode": "background"}, {"max_spread": 0.05}, {"warm_ms_per_mib": 3}, {"warm_ms_max": None}):
            with self.assertRaisesRegex(ValueError, "different settings"):
                load(change)

    def test_energy_only_for_tests_that_are_ok(self):
        def joule(median, status="ok"):
            power = {} if status == "unsteady" else dict(energy_pj_per_op=5.0, power_w=2.0, energy_ghz=4.0)
            return record(median, status, **power)
        self.assertEqual(results.Combined([joule(1.0)] * 3, 0.02).energy, 5.0)
        self.assertIsNone(results.Combined([joule(1.0)] * 2, 0.02).energy)
        self.assertIsNone(results.Combined([joule(1.0)] * 3 + [joule(3.0, "unsteady")], 0.02).energy)

    def test_no_good_invocation(self):
        self.check([record(1.0, "unsteady"), record(1.2, "unsteady"), record(5.0, "partial")], "partial", 1.1)
        self.check([record(1.0, "unsteady")], "unsteady", 1.0)
        self.check([record(1.0, "slowed"), record(1.0, "mismatch")], "slowed", None)
        self.check([record(None, "failed")], "failed", None)

    def test_the_limit_is_that_of_the_run(self):
        self.check([team(100), team(104), team(102)], "ok", 102, limit=0.05)
        self.check([team(100), team(106), team(102)], "varies", 102, limit=0.05)
        self.check([record(1.0), record(1.04), record(1.02)], "ok", 1.02, limit=0.05)
        self.check([record(1.0), record(1.04), record(1.02)], "varies", 1.02)

    def test_every_status_has_an_order_a_note_and_a_mark(self):
        self.assertEqual(set(results.NOTES), set(results.SEVERITY) - {"ok"})
        self.assertEqual(set(summarize.MARKS), set(results.NOTES))
        self.assertEqual(len(set(summarize.MARKS.values())), len(summarize.MARKS))

    def test_loading(self):
        lines = [{"type": "run", "tier": "S", "max_spread": 0.02}, record(), record(tier="P"), team(3), record()]
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp)
            (path / "results.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n\n")
            runs, single, teams = results.load([path, path])
        self.assertEqual(len(runs), 2)
        self.assertEqual({k: len(c.records) for k, c in single.items()}, {("incore.a.b", "S"): 4, ("incore.a.b", "P"): 2})
        self.assertEqual({k: len(c.records) for k, c in teams.items()}, {("incore.a.b", "A", 4): 2})

    def test_missing_tiers_are_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp)
            (path / "env.json").write_text(json.dumps({"runs": [
                {"tier": "S", "exit_status": 0}, {"tier": "P", "exit_status": 2, "invocation": 3}, {"tier": "E", "exit_status": 1}]}))
            lines = results.missing_tiers(path)
            self.assertEqual(results.missing_tiers(path / "nowhere"), [])
        self.assertEqual(len(lines), 1)
        self.assertIn("tier P, invocation 3", lines[0])


class Display(unittest.TestCase):
    def cell(self, *records, full=False):
        return summarize.cell(results.Combined(list(records), 0.02), full)

    def test_latency_and_rate(self):
        self.assertEqual(self.cell(record(), record(), record()), "0.250")
        self.assertEqual(self.cell(*[record(metric="ops_per_cycle")] * 3), "4.000")
        self.assertEqual(self.cell(*[team(7.0)] * 3), "7.000")

    def test_marks(self):
        self.assertEqual(self.cell(record()), "0.250'")
        self.assertEqual(self.cell(record(1.0), record(1.0), record(2.0)), "1.000?")
        self.assertEqual(self.cell(record(0.25, "slowed")), "-%")

    def test_range(self):
        self.assertEqual(self.cell(record(1.0, cpus={"6": 3}), record(1.0, cpus={"7": 1}), record(1.01), full=True),
                         "1.000 [1.000,1.010] 3/3 cpu 6-7")
        rates = [record(v, metric="ops_per_cycle") for v in (0.5, 0.5, 0.505)]
        self.assertEqual(self.cell(*rates, full=True), "2.000 [1.980,2.000] 3/3")

    def test_ranges_of_cpus(self):
        self.assertEqual(summarize.ranges([6, 7, 8, 10]), "6-8,10")
        self.assertEqual(summarize.ranges([3]), "3")
        self.assertEqual(summarize.ranges([]), "")

    def test_natural_order(self):
        self.assertEqual(sorted(["loop_12", "loop_4", "loop_3"], key=summarize.natural), ["loop_3", "loop_4", "loop_12"])


if __name__ == "__main__":
    unittest.main()
