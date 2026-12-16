import unittest
from scripts.confirmation_windows import confirmation_windows, NANO


class ConfirmationWindowsTest(unittest.TestCase):
    def test_boundaries_partial_zeros_and_missing(self):
        rows = confirmation_windows(0, NANO + NANO // 2, 3 * NANO,
                                    {"batch": [0, NANO, NANO + NANO // 2], "stream": None})
        self.assertEqual([r["batch_count"] for r in rows], [1, 1, 1, 0])
        self.assertEqual([r["phase"] for r in rows], ["geracao", "geracao", "drenagem", "drenagem"])
        self.assertEqual([r["duration_s"] for r in rows], [1, .5, 1, .5])
        self.assertEqual(rows[1]["batch_per_s"], 2)
        self.assertTrue(all(r["stream_count"] is None for r in rows))

    def test_exclusive_end_and_invalid_markers(self):
        with self.assertRaises(ValueError):
            confirmation_windows(0, NANO, 2 * NANO, {"batch": [2 * NANO]})
        with self.assertRaises(ValueError):
            confirmation_windows(0, 0, NANO, {})


if __name__ == "__main__":
    unittest.main()
