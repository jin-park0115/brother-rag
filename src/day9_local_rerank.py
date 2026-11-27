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
        path = Path(os.environ["RETRIEVAL_LOCAL_RERANK_MODEL"])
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
