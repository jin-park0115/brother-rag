"""Unit tests for optional post-interleave table evidence slots (no API calls)."""
import unittest

import numpy as np

from src.table_row_slots import _table_candidates, combine_slots


def hit(chunk_id):
    return {"chunk_id": chunk_id}


class TableRowSlotsTest(unittest.TestCase):
    def test_three_plus_two_replaces_lowest_hybrid(self):
        result = combine_slots([hit(f"h{x}") for x in range(1, 6)],
                               [hit("t1"), hit("t2")], reserved=2)
        self.assertEqual([h["chunk_id"] for h in result],
                         ["h1", "h2", "h3", "t1", "t2"])

    def test_four_plus_one(self):
        result = combine_slots([hit(f"h{x}") for x in range(1, 6)],
                               [hit("t1"), hit("t2")], reserved=1)
        self.assertEqual([h["chunk_id"] for h in result],
                         ["h1", "h2", "h3", "h4", "t1"])

    def test_no_table_hit_is_original(self):
        base = [hit(f"h{x}") for x in range(1, 6)]
        self.assertEqual(combine_slots(base, [], reserved=2), base)

    def test_existing_table_hit_not_duplicated(self):
        base = [hit("h1"), hit("t1"), hit("h3"), hit("h4"), hit("h5")]
        result = combine_slots(base, [hit("t1"), hit("t2")], reserved=2)
        self.assertEqual([h["chunk_id"] for h in result],
                         ["h1", "t1", "h3", "h4", "t2"])

    def test_filter_uses_applicable_models_not_row_models(self):
        rows = {
            "negative": {"chunk_id": "negative", "applicable_models": ["HL-L2464DW"],
                         "row_models": ["DCP-L2605DW"]},
            "other": {"chunk_id": "other", "applicable_models": ["DCP-L2605DW"]},
        }
        vectors = {"negative": np.array([1.0, 0.0]), "other": np.array([0.0, 1.0])}
        result = _table_candidates([1.0, 0.0], ["HL-L2464DW"], rows, vectors)
        self.assertEqual([x["chunk_id"] for x in result], ["negative"])

    def test_duplicate_candidates_have_unique_ids(self):
        base = [hit("a"), hit("b"), hit("c"), hit("d"), hit("e")]
        output = combine_slots(base, [hit("t"), hit("t"), hit("b")], reserved=2)
        self.assertEqual(len(output), 5)
        self.assertEqual(len({x["chunk_id"] for x in output}), 5)


if __name__ == "__main__":
    unittest.main()
