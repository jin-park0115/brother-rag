"""Score candidates with an explicitly configured, already downloaded model."""

import math
import os
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def load_model(path):
    from sentence_transformers import CrossEncoder
    return CrossEncoder(path, local_files_only=True)


def rerank_local(question, candidates, slots):
    try:
        # 9차 제출 설정: 이 노트북에 받아 둔 BGE가 기본 (다른 위치면 환경 변수로)
        path = Path(os.getenv("RETRIEVAL_LOCAL_RERANK_MODEL", r"C:\Dev\models\bge-reranker-v2-m3"))
        if not path.is_dir():
            return None, "local_model_unavailable"
        model = load_model(str(path.resolve()))
        pairs = [(question, hit.get("content") or "") for hit in candidates]
        scores = [float(score) for score in model.predict(pairs, show_progress_bar=False)]
        if len(scores) != len(candidates) or not all(math.isfinite(score) for score in scores):
            return None, "invalid_local_scores"
    except Exception as exc:
        return None, type(exc).__name__
    order = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)
    if os.getenv("RETRIEVAL_LOCAL_FUSION") == "1":  # BGE 순위와 Hybrid 순위(후보 순서)를 RRF로 합침 — BGE 단독이 조건을 놓치는 것 보완
        bge_rank = {i: r for r, i in enumerate(order)}
        order = sorted(range(len(scores)), key=lambda i: -(1 / (60 + bge_rank[i]) + 1 / (60 + i)))
    # 9차 공식 로그: BGE가 hybrid 상위 1·2위를 버려 답을 놓침 → 그 둘은 항상 남기고 나머지 칸만 BGE 순서로 채움
    # (생성 단계가 근거를 5개로 자르므로 칸 수는 그대로)
    keep = set(range(min(int(os.getenv("RETRIEVAL_LOCAL_KEEP_HYBRID_TOP", "2")), slots, len(candidates))))
    picks = [i for i in order if i in keep]
    picks += [i for i in order if i not in keep][:slots - len(picks)]
    picks.sort(key=order.index)
    return [candidates[i] for i in picks], None
