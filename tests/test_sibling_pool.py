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

    def test_default_is_3(self):
        from src.retriever import DEFAULT_SIBLING_K, sibling_k
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("RETRIEVAL_SIBLING_K", None)
            self.assertEqual(DEFAULT_SIBLING_K, "3")
            self.assertEqual(sibling_k(), 3)                 # 환경 변수 없이 띄워도 켜짐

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

    @patch.dict(os.environ, {"RETRIEVAL_SIBLING_K": "3"})
    @patch("src.retriever.hybrid_search")
    def test_sibling_error_keeps_main_results(self, mock):
        def flaky(question, target_models, top_k):
            if target_models == ["DCP-T530DW"]:
                return [dict(c) for c in OWN[:top_k]]
            raise TimeoutError("sibling search failed")
        mock.side_effect = flaky
        r = retrieve(Q, mode="hybrid", top_k=20)
        self.assertEqual(r["status"], "retrieved")                  # 본 검색 결과는 살아 있음
        self.assertEqual(len(r["candidates"]), 20)
        self.assertFalse(any(c.get("outside_target") for c in r["candidates"]))
        self.assertEqual(r["sibling_error"], "TimeoutError")

    @patch.dict(os.environ, {"RETRIEVAL_SIBLING_K": "0"})
    @patch("src.retriever.hybrid_search", side_effect=fake_hybrid)
    def test_k0_same_result_as_before(self, mock):
        r = retrieve(Q, mode="hybrid", top_k=20)
        self.assertEqual([c["chunk_id"] for c in r["candidates"]], [c["chunk_id"] for c in OWN])
        self.assertNotIn("sibling_error", r)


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


class TestRerankPrompt(unittest.TestCase):
    """K=0(보조 후보 없음)이면 리랭커 입력이 기존과 똑같은지, 보조 후보가 있을 때만 새 문장·필드가 붙는지 (#51 리뷰)."""

    def _call(self, pool, numbers=None):
        import json as _json
        from unittest.mock import MagicMock
        from src import reranker
        resp = MagicMock()
        resp.choices[0].message.content = _json.dumps({"numbers": [1, 2, 3, 4] if numbers is None else numbers})
        resp.usage.prompt_tokens, resp.usage.completion_tokens = 10, 2
        client = MagicMock()
        client.with_options.return_value.chat.completions.create.return_value = resp
        with patch("src.reranker._client", return_value=(client, None)):
            result = reranker.rerank("질문", pool)
        msgs = client.with_options.return_value.chat.completions.create.call_args.kwargs["messages"]
        return msgs[0]["content"], _json.loads(msgs[1]["content"])["candidates"], result

    def test_no_outside_keeps_original_input(self):
        from src.reranker import PROMPT
        pool = [dict(c, target_model="DCP-T530DW") for c in OWN[:6]]
        system, cands, _ = self._call(pool)
        self.assertEqual(system, PROMPT)                                  # 기존 프롬프트 그대로
        self.assertTrue(all("outside_target_model" not in c for c in cands))   # 기존 필드 그대로

    def test_outside_adds_line_and_field(self):
        from src.reranker import OUTSIDE_PROMPT, PROMPT
        pool = [dict(c, target_model="DCP-T530DW") for c in OWN[:5]] + [dict(VOLUME, target_model="DCP-T530DW", outside_target=True)]
        system, cands, _ = self._call(pool)
        self.assertEqual(system, PROMPT + "\n" + OUTSIDE_PROMPT)
        self.assertEqual([c["outside_target_model"] for c in cands], [False] * 5 + [True])

    def test_numbers_map_to_original_hits_and_deduplicate(self):
        pool = OWN[:6]
        _, cands, (selected, _, reason) = self._call(pool, [6, 2, 6, True, 0, 7, "3"])
        self.assertEqual([c["number"] for c in cands], [1, 2, 3, 4, 5, 6])
        self.assertTrue(all("chunk_id" not in c for c in cands))
        self.assertEqual(selected, [pool[5], pool[1], pool[0], pool[2]])
        self.assertIsNone(reason)

    def test_all_invalid_numbers_keep_fallback_reason_and_usage(self):
        _, _, result = self._call(OWN[:6], [True, 0, -1, 7, "1"])
        self.assertEqual(result, (None, {"input_tokens": 10, "output_tokens": 2}, "invalid_chunk_ids"))


if __name__ == "__main__":
    unittest.main()
