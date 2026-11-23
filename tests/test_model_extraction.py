"""Brother 프린터 모델명 추출 자동 테스트."""

import unittest
from src.model_router import extract_models


class TestModelExtraction(unittest.TestCase):

    def test_single_model(self):
        result = extract_models("MFC-L2805DW 소비 전력은?")
        self.assertEqual(result["routing_status"], "resolved")
        self.assertEqual(result["target_models"], ["MFC-L2805DW"])

    def test_two_models(self):
        result = extract_models("T830DW와 T835DW 차이는?")
        self.assertEqual(result["routing_status"], "resolved")
        self.assertEqual(
            result["target_models"],
            ["DCP-T830DW", "DCP-T835DW"]
        )

    def test_missing_model(self):
        result = extract_models("프린터 용지함 용량은?")
        self.assertEqual(result["routing_status"], "missing_model")

    def test_unsupported_model(self):
        result = extract_models("MFC-L9999DW 사양은?")
        self.assertEqual(result["routing_status"], "unsupported_model")

    def test_ambiguous_model(self):
        result = extract_models("DCP-T830 사양은?")
        self.assertEqual(result["routing_status"], "ambiguous_model")

    def test_case_insensitive(self):
        result = extract_models("mfc-l2805dw의 전력은?")
        self.assertEqual(result["target_models"], ["MFC-L2805DW"])

    def test_mixed_supported_and_unsupported(self):
        result = extract_models(
            "MFC-L2805DW와 MFC-L9999DW 비교해 줘"
        )
        self.assertEqual(result["routing_status"], "unsupported_model")


if __name__ == "__main__":
    unittest.main()
