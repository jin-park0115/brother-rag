import unittest
from unittest.mock import patch

import numpy as np

from evaluation.score_expanded import grade, includes
from src.expanded_retrieval import requested_documents, supplement


class FakeBM25:
    def __init__(self, scores):
        self.scores = np.asarray(scores)

    def get_scores(self, terms):
        return self.scores


class ExpandedAccuracyTests(unittest.TestCase):
    def test_fact_scoring_handles_numeric_formats_and_boundaries(self):
        self.assertTrue(includes("3,000페이지, 8.50초, TN2560XL, A4", "3000"))
        self.assertTrue(includes("3,000페이지, 8.50초, TN2560XL, A4", "8.5"))
        self.assertFalse(includes("DCP-L2605DW, A4, 34ppm", "4"))
        self.assertFalse(includes("25.6초", "6"))
        self.assertFalse(includes("메뉴를 누릅니다.", "▲"))
        self.assertTrue(includes("[▲]를 누릅니다.", "▲"))

    def test_answer_and_evidence_are_scored_separately(self):
        case = {"facts":[["80"]], "category":"spec", "evidence":[["BRO-INKJET-T830",7]], "unanswerable":False}
        row = {"id":"X","run":1,"latency_s":1,"response":{"answer":"80매","abstained":False,"usage":{},"evidence":[]}}
        result = grade(case,row)
        self.assertTrue(result["answer"])
        self.assertFalse(result["evidence"])

    def test_named_source_applies_only_when_unambiguous(self):
        self.assertEqual(requested_documents("브로슈어 기준 속도"), {"brochure"})
        self.assertEqual(requested_documents("브로슈어와 설명서 비교"), set())

    def test_heading_excludes_other_models_and_unrequested_document(self):
        example = {"source_pdf_page":5,"applicable_models":["A"]}
        rows = [
            dict(example,chunk_id="wrong_model",document_id="BRO-INKJET-T830",applicable_models=["B"]),
            dict(example,chunk_id="manual",document_id="MAN-INKJET-CVT830"),
            dict(example,chunk_id="brochure",document_id="BRO-INKJET-T830"),
        ]
        with patch("src.expanded_retrieval.index",return_value=(rows,None,FakeBM25([3,2,1]),FakeBM25([2,2,1]))), patch(
                "src.expanded_retrieval._tokenize",return_value=["속도"]):
            hits=supplement("브로슈어에서 속도",[],["A"],"heading")
        self.assertEqual([h["chunk_id"] for h in hits],["brochure"])

    def test_exact_procedure_title_includes_separate_model_directions(self):
        page = {"document_id":"MAN-LASER-CVL2508", "source_pdf_page":50}
        rows = [
            dict(page, chunk_id="intro", title="용지 확인 설정 변경", applicable_models=["A","B"]),
            dict(page, chunk_id="model-a", title="A", applicable_models=["A"]),
            dict(page, chunk_id="model-b", title="B", applicable_models=["B"]),
            dict(page, chunk_id="other", title="C", applicable_models=["C"]),
        ]
        with patch("src.expanded_retrieval.index", return_value=(
            rows,None,FakeBM25([1,0,0,0]),FakeBM25([1,0,0,0])
        )), patch("src.expanded_retrieval._tokenize", return_value=["용지","확인"]):
            hits = supplement("용지 확인을 끄는 방법", [], ["A","B"], "procedure")
        self.assertEqual([h["chunk_id"] for h in hits], ["intro","model-a","model-b"])
