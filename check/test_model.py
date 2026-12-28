"""Checks the simulation of overlapping rows (model/predict.py) against cases that can be worked out by hand."""
import math
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "model"))
from predict import row_time  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
