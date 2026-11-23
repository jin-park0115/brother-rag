"""B 담당 retrieve() 통합 라우팅 테스트."""

import unittest
from unittest.mock import patch

from src.retriever import retrieve


class TestRetrieval(unittest.TestCase):

    @patch("src.retriever.vector_search")
    def test_single_model(self, mock_search):
        mock_search.return_value = [
            {"chunk_id": "sample-06", "rank": 1}
        ]

        result = retrieve(
            "MFC-L2805DW의 피크 소비 전력은?",
            top_k=3,
        )

        self.assertEqual(result["status"], "retrieved")
        self.assertEqual(
            result["target_models"], ["MFC-L2805DW"]
        )
        self.assertEqual(len(result["candidates"]), 1)

        mock_search.assert_called_once()

    @patch("src.retriever.vector_search")
    def test_two_models_independent_search(self, mock_search):
        mock_search.side_effect = [
            [{"chunk_id": "chunk-T830", "rank": 1}],
            [{"chunk_id": "chunk-T835", "rank": 1}],
        ]

        result = retrieve(
            "T830DW와 T835DW의 용지함 용량을 비교해 줘",
            top_k=3,
        )

        self.assertEqual(result["status"], "retrieved")
        self.assertEqual(mock_search.call_count, 2)

        searched_models = [
            call.kwargs["target_models"]
            for call in mock_search.call_args_list
        ]

        self.assertEqual(
            searched_models,
            [["DCP-T830DW"], ["DCP-T835DW"]],
        )

        self.assertEqual(
            [c["target_model"] for c in result["candidates"]],
            ["DCP-T830DW", "DCP-T835DW"],
        )

    @patch("src.retriever.vector_search")
    def test_unsupported_model(self, mock_search):
        result = retrieve("MFC-L9999DW 사양은?")

        self.assertEqual(
            result["status"], "unsupported_model"
        )
        mock_search.assert_not_called()

    @patch("src.retriever.vector_search")
    def test_missing_model(self, mock_search):
        mock_search.return_value = [{"chunk_id": "common-01", "rank": 1}]
        result = retrieve("피크 소비 전력은?")

        # 모델명 없음 → 거부하지 않고 모델 필터 없이 검색
        self.assertEqual(result["status"], "retrieved")
        self.assertEqual(result["reason"], "missing_model")
        self.assertIsNone(mock_search.call_args.kwargs["target_models"])

    @patch("src.retriever.vector_search")
    def test_partial_unsupported(self, mock_search):
        # 대상 모델 + 대상 외 모델 → 대상 모델만 검색, 대상 외 코드는 넘김 (#29 리뷰)
        mock_search.return_value = [{"chunk_id": "c", "rank": 1}]
        result = retrieve("MFC-L2805DW와 MFC-L2880DW 차이는?")

        self.assertEqual(result["status"], "retrieved")
        self.assertEqual(result["reason"], "partial_unsupported")
        self.assertEqual(result["target_models"], ["MFC-L2805DW"])
        self.assertEqual(result["unsupported_codes"], ["MFC-L2880DW"])

    @patch("src.retriever.vector_search")
    def test_ambiguous_searches_unfiltered(self, mock_search):
        mock_search.return_value = [{"chunk_id": "c", "rank": 1}]
        result = retrieve("DCP-T830 사양은?")

        self.assertEqual(result["status"], "retrieved")
        self.assertEqual(result["reason"], "ambiguous_model")
        self.assertIsNone(mock_search.call_args.kwargs["target_models"])

    @patch("src.retriever.vector_search")
    def test_model_mismatch(self, mock_search):
        result = retrieve(
            "MFC-L2805DW 소비 전력은?",
            target_models=["MFC-L2885DW"],
        )

        self.assertEqual(
            result["reason"], "model_mismatch"
        )
        mock_search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
