"""Optional rule-based retrieval routing.

The original retrieve() baseline is unchanged.
"""

from src.query_classifier import classify_query
from src.retriever import retrieve


def retrieve_routed(query, target_models=None, top_k=5):
    """Select a retrieval mode based on the question type."""
    classification = classify_query(query)
    selected_mode = classification["suggested_mode"]

    result = retrieve(
        query,
        target_models=target_models,
        mode=selected_mode,
        top_k=top_k,
    )

    return {
        **result,
        "query_classification": classification,
        "routing_policy": "rule_v1",
    }
