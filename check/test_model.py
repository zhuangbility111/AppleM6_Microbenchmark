"""Checks parts of the model (model/predict.py) against cases that can be worked out by hand."""
import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "model"))
from predict import Bounds, Missing, Tier, entries, of_the_data, row_time  # noqa: E402

ENOUGH = 10 ** 6


class RowTime(unittest.TestCase):
    def test_room_for_everything(self):
        """Nothing holds the core up: it takes in one nonzero per `pace`."""
        self.assertAlmostEqual(row_time([64] * 200, 3, 1.5, ENOUGH, ENOUGH, 8), 1.5, places=6)

    def test_one_at_a_time(self):
        """With a window of one, every nonzero waits until the one before it is done."""
        self.assertAlmostEqual(row_time([8] * 100, 3, 0.1, 1, ENOUGH, 5), 8.0, places=6)

    def test_window_shorter_than_a_row(self):
        """The next row starts once all but `window` nonzeros of this one are done; the row before that has ended by then."""
        self.assertAlmostEqual(row_time([200] * 40, 4, 0.01, 50, ENOUGH, 0) * 200, (200 - 50) * 4, delta=12)

    def test_scheduler(self):
        """Q FMAs may wait. With k = ceil(N / u) - 1 rows ahead, u = time per row / latency: Q = k N - u k (k + 1) / 2."""
        for n, places in ((256, 100), (128, 100), (64, 100), (96, 40)):
            shift = row_time([n] * 60, 4, 0.01, ENOUGH, places, 0) * n / 4
            k = max(1, math.ceil(n / shift) - 1)
            self.assertAlmostEqual(k * n - shift * k * (k + 1) / 2, places, delta=0.06 * places)


def known(value):
    return {"value": value, "corroborated": True, "steady": True}


class InFlight(unittest.TestCase):
    TIER = Tier({"parameters": {**{name: known(ENOUGH) for name in ("int_registers", "vector_registers", "taken_in_flight", "flag_registers")},
                                "reorder_buffer": known(70)}})

    def test_every_load_takes_an_entry(self):
        code = ["ldr d1, [x4]", "ldr d2, [x5]", "fmadd d0, d1, d2, d0", "add x4, x4, #8", "subs x7, x7, #1", "b.ne 3b"]
        self.assertEqual(self.TIER.nonzeros_in_flight(code), (35, "reorder_buffer"))

    def test_seven_other_instructions_share_one(self):
        code = ["ldr d1, [x4]"] + ["fadd d0, d1, d2"] * 18 + ["subs x7, x7, #1", "b.ne 3b"]
        self.assertEqual(self.TIER.nonzeros_in_flight(code), (70 / 3, "reorder_buffer"))


class Entries(unittest.TestCase):
    """The groupings that the measurements of 2026-12-29 showed (instructions per entry)."""
    LOAD, NOP = "ldr x1, [x4]", "nop"

    def test_groups(self):
        load, nop = [self.LOAD], [self.NOP]
        for code, count in ((nop * 7, 1), (nop * 14, 2), (load, 1), (load + nop * 3, 1), (load + nop * 6, 1), (load + nop * 7, 2),
                            (load + nop * 8, 2), (load + load + nop * 5, 2), (load + nop * 6 + load + nop * 7, 3), (load + nop * 13, 2)):
            self.assertAlmostEqual(entries(code), count, msg=str(code))


class Lines(unittest.TestCase):
    def test_doubt_about_the_planes_is_kept(self):
        """Neighbouring planes that come back from L2: what a line costs is steady here for the memory, but not for L2."""
        shaky = {"value": 2, "corroborated": False, "steady": False}
        tier = Tier({"costs": {"line_mem": known(2), "line_l2": shaky, "write_new_mem": known(0)}, "l1_bytes": 1 << 16,
                     "streams_mem": {"1": known(0)}, "streams_l2": {"2": known(0)}})
        bounds = Bounds()
        bounds.add("loads", 100.0)
        of_the_data({"data": {"level": "mem", "read": 1280, "streams": 1, "plane": 1 << 16}}, tier, bounds)
        self.assertEqual(bounds.cycles["loads and lines"], 100 + 10 * 2 + 20 * 2)
        self.assertIn("costs[line_l2]", str(bounds.doubts["loads and lines"]))

    def test_unknown_kind_of_store(self):
        with self.assertRaises(Missing):
            of_the_data({"data": {"level": "l2", "read": 128, "write_nt": 128, "streams": 1}}, Tier({}), Bounds())

    def test_lines_add_to_the_loads(self):
        """10 lines read and 5 lines written, on top of 100 cycles of loads."""
        tier = Tier({"costs": {"line_l2": known(2), "line_written_l2": known(3), "write_new_l2": known(0)}, "streams_l2": {"1": known(0)}})
        bounds = Bounds()
        bounds.add("loads", 100.0)
        of_the_data({"data": {"level": "l2", "read": 1280, "write_new": 640, "streams": 1}}, tier, bounds)
        self.assertEqual(bounds.cycles["loads and lines"], 100 + 10 * 2 + 5 * 3)


if __name__ == "__main__":
    unittest.main()
