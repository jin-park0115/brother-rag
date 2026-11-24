"""같은 제품군 보조 후보 (RETRIEVAL_SIBLING_K) — 모의 검색으로 API 호출 없이 확인.

PA10 유형: DCP-T530DW 질문에 '관련 모델: MFC-T930DW/MFC-T935DW'인 절이 모델 필터에 걸려
후보에 못 들어오던 문제. 리랭킹 후보를 모을 때(top_k > 5)만 보조 후보를 붙인다.
"""
import os
import unittest
from unittest.mock import patch

from src.retriever import retrieve, sibling_models

OWN = [{"chunk_id": f"own-{i}", "rank": i, "applicable_models": ["DCP-T530DW", "MFC-T930DW"]} for i in range(1, 21)]
VOLUME = {"chunk_id": "MAN-INKJET-CVT830#p415#01", "rank": 1, "applicable_models": ["MFC-T930DW"]}


def fake_hybrid(question, target_models, top_k):
    if target_models == ["DCP-T530DW"]:
        return [dict(c) for c in OWN[:top_k]]
    # 같은 제품군 다른 모델 필터: 질문 모델에도 적용되는 청크(own-1)는 빠져야 하고, 볼륨 절은 들어와야 함
    return [dict(OWN[0]), dict(VOLUME), {"chunk_id": "mfc-only-2", "rank": 3, "applicable_models": ["MFC-T930DW"]}]


Q = "DCP-T530DW에서 버튼을 누를 때 나는 소리 크기를 조절할 수 있나요?"


class TestSiblingPool(unittest.TestCase):

    def test_family(self):
        self.assertEqual(sibling_models("DCP-T530DW"), ["DCP-T730DW", "DCP-T830DW", "DCP-T835DW", "MFC-T930DW"])
        self.assertEqual(sibling_models("MFC-L2885DW"), ["HL-L2464DW", "DCP-L2605DW", "DCP-L2640DW", "MFC-L2805DW"])

    @patch.dict(os.environ, {"RETRIEVAL_SIBLING_K": "0"})
    @patch("src.retriever.hybrid_search", side_effect=fake_hybrid)
    def test_off_by_default(self, mock):
        r = retrieve(Q, mode="hybrid", top_k=20)
        self.assertEqual(mock.call_count, 1)
        self.assertFalse(any(c.get("outside_target") for c in r["candidates"]))

    @patch.dict(os.environ, {"RETRIEVAL_SIBLING_K": "3"})
    @patch("src.retriever.hybrid_search", side_effect=fake_hybrid)
    def test_not_in_plain_top5(self, mock):
        r = retrieve(Q, mode="hybrid", top_k=5)   # 리랭킹 OFF(4+1 기준판) 경로는 그대로
        self.assertEqual(mock.call_count, 1)
        self.assertFalse(any(c.get("outside_target") for c in r["candidates"]))

    @patch.dict(os.environ, {"RETRIEVAL_SIBLING_K": "3"})
    @patch("src.retriever.hybrid_search", side_effect=fake_hybrid)
    def test_added_for_rerank_pool(self, mock):
        r = retrieve(Q, mode="hybrid", top_k=20)
        outside = [c for c in r["candidates"] if c.get("outside_target")]
        self.assertEqual([c["chunk_id"] for c in outside], ["MAN-INKJET-CVT830#p415#01", "mfc-only-2"])
        for c in outside:
            self.assertEqual(c["target_model"], "DCP-T530DW")
            self.assertGreater(c["rank"], 20)              # 4+1 복귀 경로(rank <= 5)에 절대 안 들어감
            self.assertNotIn("DCP-T530DW", c["applicable_models"])
        ids = [c["chunk_id"] for c in r["candidates"]]
        self.assertEqual(len(ids), len(set(ids)))           # 중복 없음


class TestRerankPool(unittest.TestCase):

    def test_outside_not_truncated(self):
        from src.pipeline import POOL_SIZE, rerank_pool
        own = [dict(c, target_model="DCP-T530DW") for c in OWN]
        outside = [dict(VOLUME, target_model="DCP-T530DW", outside_target=True, rank=21)]
        pool = rerank_pool(own + outside, row={"chunk_id": "own-2"})
        ids = [h["chunk_id"] for h in pool]
        self.assertIn("MAN-INKJET-CVT830#p415#01", ids)    # 20칸이 꽉 차도 보조 후보는 남음
        self.assertNotIn("own-2", ids)                      # 사양표 행은 따로 1칸
        self.assertLessEqual(len(ids), POOL_SIZE)

    def test_same_as_before_without_outside(self):
        from src.pipeline import POOL_SIZE, interleave, rerank_pool
        own = [dict(c, target_model="DCP-T530DW") for c in OWN]
        self.assertEqual(rerank_pool(own), interleave(own)[:POOL_SIZE])   # 스위치 OFF면 기존과 같음


if __name__ == "__main__":
    unittest.main()
