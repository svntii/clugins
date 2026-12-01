import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tracker_api as T


class TestAPI(unittest.TestCase):
    def setUp(self):
        self.S = T.load_schema()

    def test_ids(self):
        self.assertEqual(T.next_id(["D-0104", "D-0007", "", "junk"], "D-", 4), "D-0105")
        self.assertEqual(T.next_id([], "S-", 4), "S-0001")

    def test_cols(self):
        for c in ["A", "Z", "AA", "AH", "BZ"]:
            self.assertEqual(T.idx_to_col(T.col_to_idx(c)), c)

    def test_round(self):
        self.assertEqual(T.sheets_round(2.5), 3)
        self.assertEqual(T.sheets_round(-2.5), -3)

    def test_num(self):
        self.assertEqual(T.num("$1,234"), 1234)
        self.assertAlmostEqual(T.num("12%"), 0.12)
        self.assertIsNone(T.num(""))

    def test_run_log(self):
        rows = T.run_log_rows("R-1", "Lead", "s", "multifamily", "Deals",
                              [{"record_id": "D-0001", "field": "deal_notes", "before": "a", "after": "b"}], "src", "why")
        self.assertEqual(len(rows[0]), 15)
        self.assertIn("back to 'a'", rows[0][-1])

    def test_join(self):
        self.assertEqual(T.check_join(["D-0001"], ["A"], ["D-0001"], ["A"]), [])
        self.assertTrue(T.check_join(["D-0001", "D-0002"], ["A", "B"], ["D-0002", "D-0001"], ["B", "A"]))

    def test_new_row_sourcer(self):
        errs = T.validate_changes(self.S, "Sourcer", "deal",
                                  [{"record_id": "D-0105", "field": "deal_address", "before": "", "after": "1 Main St"}], new_row=True)
        self.assertEqual(errs, [])

    def test_schema_named_ranges_unique(self):
        names = [f["named_range"] for r in self.S["records"].values() for f in r["fields"] if f["named_range"]]
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
