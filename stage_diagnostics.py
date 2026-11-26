from contextvars import ContextVar
trace=ContextVar("candidate_trace", default=None)
def ids(hits):
    return [h["chunk_id"] for h in hits if h.get("chunk_id")]
def usage(meta):
    return {k:meta.get(k) for k in ("input_tokens","output_tokens")}

def instrument(pipeline, generation, encoder):
    retrieve, rerank, generate = pipeline.retrieve, pipeline.rerank, pipeline.generate
    answer, context = pipeline.answer_question, generation._context

    def measured_retrieve(*args, **kwargs):
        result = retrieve(*args, **kwargs)
        if (entry := trace.get()) is not None:
            entry["search_candidate_ids"] = ids(result["candidates"])
        return result

    def measured_rerank(question, hits):
        result = rerank(question, hits)
        if (entry := trace.get()) is not None:
            chosen, meta, reason = result
            entry["rerank"] = {
                "input_ids": ids(hits), "selected_ids": ids(chosen or []),
                "usage": usage(meta or {}), "fallback_reason": reason,
            }
        return result

    def measured_context(hits):
        rendered = context(hits)
        if (entry := trace.get()) is not None:
            entry["generation_context"] = {
                "ids": ids(hits), "chunk_count": len(hits),
                "characters": len(rendered),
                "estimated_tokens_o200k": len(encoder.encode_ordinary(rendered)) if encoder else None,
            }
        return rendered

    def measured_generate(*args, **kwargs):
        result = generate(*args, **kwargs)
        if (entry := trace.get()) is not None:
            entry["generation_usage"] = usage(result.get("meta") or {})
        return result

    def measured_answer(*args, **kwargs):
        entry = {}
        token = trace.set(entry)
        try:
            result = answer(*args, **kwargs)
            result.setdefault("debug", {})["baseline_measurement"] = entry
            return result
        finally:
            trace.reset(token)

    pipeline.retrieve = measured_retrieve
    pipeline.rerank = measured_rerank
    pipeline.generate = measured_generate
    pipeline.answer_question = measured_answer
    generation._context = measured_context
