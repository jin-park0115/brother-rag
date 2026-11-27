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
    return [candidates[i] for i in order[:slots]], None
