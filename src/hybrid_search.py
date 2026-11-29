"""Hybrid retrieval: Vector + BM25 with Reciprocal Rank Fusion."""

import logging

from src.vector_search import vector_search
from src.bm25_search import bm25_search


def hybrid_search(
    question,
    target_models=None,
    top_k=5,
    candidate_k=20,
    rrf_k=60,
):
    """Combine Vector and BM25 rankings by chunk ID."""
    if not isinstance(question, str) or not question.strip():
        return []
    if not isinstance(top_k, int) or top_k < 1:
        return []
    if target_models is not None and not target_models:
        return []

    pool_size = max(top_k, candidate_k)

    try:
        vector_results = vector_search(question, target_models=target_models, top_k=pool_size)
    except Exception as exc:
        # BM25 can still search the local Chroma collection when embedding calls fail.
        lexical = bm25_search(question, target_models=target_models, top_k=top_k)
        if not lexical:
            raise
        logging.getLogger(__name__).warning("Vector search unavailable: %s", type(exc).__name__)
        return lexical
    bm25_results = bm25_search(
        question,
        target_models=target_models,
        top_k=pool_size,
    )

    merged = {}

    for source, results in [
        ("vector", vector_results),
        ("bm25", bm25_results),
    ]:
        for position, candidate in enumerate(results, start=1):
            chunk_id = candidate["chunk_id"]

            if chunk_id not in merged:
                merged[chunk_id] = {
                    "candidate": dict(candidate),
                    "rrf_score": 0.0,
                    "source_ranks": {},
                    "source_scores": {},
                }

            item = merged[chunk_id]
            item["rrf_score"] += 1.0 / (rrf_k + position)
            item["source_ranks"][source] = position
            item["source_scores"][source] = candidate["score"]

    ordered = sorted(
        merged.values(),
        key=lambda item: (
            -item["rrf_score"],
            item["candidate"]["chunk_id"],
        ),
    )

    final = []

    for item in ordered[:top_k]:
        candidate = dict(item["candidate"])

        candidate.update({
            "rank": len(final) + 1,
            "score": item["rrf_score"],
            "score_type": "rrf_score",
            "retrieval_stage": "hybrid",
            "source_ranks": item["source_ranks"],
            "source_scores": item["source_scores"],
            "rrf_k": rrf_k,
            "candidate_k": pool_size,
        })

        final.append(candidate)

    return final
