import unittest
from unittest.mock import patch

import server
from src import pipeline
from src.table_row_slots import complete_comparison_rows


class FinalContractTests(unittest.TestCase):
    def test_bounds_before_limit(self):
        pages = [0, -1, 9, True, 8, "8", 2]
        out = server.sanitize({"answer": "ok", "evidence": [
            {"document_id": "BRO-INKJET-T830", "pdf_page": p} for p in pages]})
        self.assertEqual([e["pdf_page"] for e in out["evidence"]], [8, 2])
        self.assertTrue(server.sanitize({"answer": " "})["abstained"])

    def test_independent_generation(self):
        hit = {"chunk_id": "x", "rank": 1, "content": "본문", "score": 1}
        with patch.object(pipeline, "retrieve", return_value={"status": "retrieved", "candidates": [hit]}), patch.object(
                pipeline, "generate", side_effect=[
                    {"answer": value, "abstained": False, "meta": {"input_tokens": 3, "output_tokens": 1}}
                    for value in ("first", "second")]) as generator:
            self.assertEqual([pipeline.answer_question("반복", mode="vector")["answer"] for _ in range(2)],
                             ["first", "second"])
            self.assertEqual(generator.call_count, 2)

    def test_comparison_rows_stay_in_same_source_and_section(self):
        anchor = {"document_id": "d", "section": "x", "chunk_id": "a", "row_models": ["A"]}
        needed = {**anchor, "chunk_id": "b", "row_models": ["B"]}
        other = {**needed, "document_id": "e", "chunk_id": "c"}
        with patch("src.table_row_slots._table_data", return_value=({v["chunk_id"]: v for v in (anchor, other, needed)}, {})):
            self.assertEqual(complete_comparison_rows([anchor], ["A", "B"]), [anchor, needed])
            self.assertEqual(complete_comparison_rows([anchor, needed], ["A", "B"]), [anchor, needed])

