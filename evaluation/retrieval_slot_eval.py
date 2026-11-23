"""Compare retrieval evidence slots on an isolated v1.7 worktree.

Runs Hybrid baseline, Hybrid 4 + table_row 1, and Hybrid 3 + table_row 2.
Scores the actual five evidence slots AFTER src.pipeline.interleave().
No repository code, Chroma collection, or index is modified.

Run from repo root:
  python evaluation/retrieval_slot_eval.py --tag v17_slots

The table-row ranking is a *vector-only* restricted search using the same
precomputed Chroma document embeddings. Question embeddings incur API cost.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

import chromadb
import numpy as np
from openai import OpenAI

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from evaluation.retrieval_eval import DEFAULT_Q, is_hit, load_jsonl  # noqa: E402
from src.pipeline import interleave  # noqa: E402
from src.retriever import retrieve  # noqa: E402

METHODS = {
    "hybrid5": 0,
    "hybrid4_table1": 1,
    "hybrid3_table2": 2,
}


def norm(x):
    a = np.asarray(x, dtype=np.float32)
    z = float(np.linalg.norm(a))
    return a / z if z else a


def load_table_vectors(collection, chunks):
    """Read *existing* Chroma vectors by known JSONL IDs; never re-embed docs."""
    rows = {c["chunk_id"]: c for c in chunks if c.get("chunk_type") == "table_row"}
    ids = list(rows)
    if not ids:
        raise RuntimeError("No chunk_type=table_row rows in chunks.jsonl")
    stored = {}
    for offset in range(0, len(ids), 100):
        batch = ids[offset:offset + 100]
        result = collection.get(ids=batch, include=["embeddings"])
        emb = result.get("embeddings")
        if emb is None:
            raise RuntimeError("Chroma did not return embeddings")
        for cid, vec in zip(result["ids"], emb):
            stored[cid] = norm(vec)
    missing = [cid for cid in ids if cid not in stored]
    if missing:
        raise RuntimeError(f"Missing {len(missing)} table rows in Chroma, e.g. {missing[:3]}")
    return rows, stored


def table_candidates(question_vec, models, rows, vectors, per_model_k=5):
    """For every model, pick top table rows by cosine then interleave.

    Filter by applicable_models (the *searchable evidence scope*), NOT
    row_models (the feature's actual supported models). This preserves
    negative-evidence rows such as HL-L2464DW not supporting wired LAN.
    """
    model_groups = models if models else [None]
    output = []
    for model in model_groups:
        scored = []
        for cid, c in rows.items():
            applicable = c.get("applicable_models") or []
            if model is not None and model not in applicable:
                continue
            scored.append((float(np.dot(question_vec, vectors[cid])), cid))
        scored.sort(key=lambda x: (-x[0], x[1]))
        for sim, cid in scored[:per_model_k]:
            row = dict(rows[cid])
            row["target_model"] = model
            row["score"] = sim
            row["retrieval_stage"] = "table_row_vector_only"
            output.append(row)
    return interleave(output)


def combine_slots(hybrid_hits, table_hits, reserved):
    """Post-interleave 5 slots, retaining original rank when row already present.

    Prefer the first N table-only search candidates. Replace the lowest-ranked
    non-guaranteed Hybrid slots with rows that are not already in Hybrid Top 5.
    If there are no table candidates, leave Hybrid unchanged.
    """
    base = hybrid_hits[:5]
    if reserved == 0:
        return base
    seen = set()
    selected = []
    for item in table_hits:
        cid = item.get("chunk_id")
        if cid and cid not in seen:
            seen.add(cid)
            selected.append(item)
        if len(selected) == reserved:
            break
    present = {h.get("chunk_id") for h in base}
    additions = [r for r in selected if r.get("chunk_id") not in present]
    if not additions:
        return base
    # Remove as many non-guaranteed, lowest-ranked original results as needed.
    selected_ids = {r.get("chunk_id") for r in selected}
    kept = list(base)
    for _ in additions:
        remove_at = next((i for i in range(len(kept) - 1, -1, -1)
                          if kept[i].get("chunk_id") not in selected_ids), None)
        if remove_at is not None:
            kept.pop(remove_at)
    return (kept + additions)[:5]


def quality_category(q):
    category = str(q.get("category") or "")
    if any(word in category for word in ("절차", "설정", "오류", "문제 해결")):
        return "procedure_or_troubleshooting"
    if any(word in category for word in ("사양", "지원 여부", "유사 모델", "복합", "예외")):
        return "spec_or_model"
    return "other"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="v17_slots")
    ap.add_argument("--questions", nargs="+", default=DEFAULT_Q)
    ap.add_argument("--chunks", default="data/processed/chunks.jsonl")
    ap.add_argument("--chroma-dir", default=os.getenv("CHROMA_INDEX_DIR", "data/indexes/chroma_v17"))
    ap.add_argument("--collection", default=os.getenv("CHROMA_COLLECTION", "brother_v17"))
    ap.add_argument("--embedding-model", default=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small"))
    args = ap.parse_args()

    qs = [q for filename in args.questions for q in load_jsonl(filename)
          if q.get("source_pdf_pages") and q.get("answerable", True) is not False]
    if not qs:
        raise SystemExit("No answerable evaluation questions with gold pages")
    chunks = load_jsonl(args.chunks)
    if len(chunks) != 1731:
        raise SystemExit(f"Expected v1.7 1731 chunks; found {len(chunks)}. Stopping.")

    store_path = Path(args.chroma_dir)
    if not store_path.is_absolute():
        store_path = ROOT / store_path
    if not store_path.is_dir():
        raise SystemExit(f"Chroma directory missing: {store_path}")
    collection = chromadb.PersistentClient(path=str(store_path)).get_collection(args.collection)
    data_version = (collection.metadata or {}).get("data_version")
    if data_version != "a_chunk800_v1.7":
        raise SystemExit(f"Expected v1.7 collection; found data_version={data_version!r}")
    if collection.count() != len(chunks):
        raise SystemExit(f"Chroma count {collection.count()} differs from JSONL count {len(chunks)}")
    rows, vectors = load_table_vectors(collection, chunks)
    print(f"Questions: {len(qs)} | chunks: {len(chunks)} | table rows: {len(rows)}")
    print(f"Collection: {args.collection} | directory: {store_path}")
    print("Methods: Hybrid5, Hybrid4+table1, Hybrid3+table2")
    print("Scoring: only first 5 AFTER interleave; one correct source chunk suffices.")
    print("Question embedding API call: one batch (may incur cost).")

    # Same embedding model as Chroma; query embedding only. Existing docs reused.
    inputs = [q["question"] for q in qs]
    response = OpenAI().embeddings.create(model=args.embedding_model, input=inputs)
    response_vectors = [None] * len(qs)
    for value in response.data:
        response_vectors[value.index] = norm(value.embedding)

    records = []
    for idx, (q, qvec) in enumerate(zip(qs, response_vectors), start=1):
        result = retrieve(q["question"], mode="hybrid", top_k=5)
        status = result.get("status")
        if status == "retrieval_error":
            raise RuntimeError(f"Retrieval failed for {q.get('question_id')}: {result.get('reason')}")
        models = result.get("target_models") or []
        hybrid_full = interleave(result.get("candidates") or [])
        table_full = table_candidates(qvec, models, rows, vectors, per_model_k=5)

        for method, reserved in METHODS.items():
            candidates = combine_slots(hybrid_full, table_full, reserved)
            hit_rank = next((j for j, c in enumerate(candidates, start=1) if is_hit(c, q)), None)
            records.append({
                "question_id": q.get("question_id", ""),
                "category": q.get("category", ""),
                "group": quality_category(q),
                "models": " ".join(models),
                "question": q["question"],
                "gold_pages": " ".join(str(p) for p in q.get("source_pdf_pages", [])),
                "method": method,
                "hit_at_5": int(hit_rank is not None),
                "rank_in_actual_5": hit_rank or "",
                "final_5_ids": " | ".join(str(c.get("chunk_id", "")) for c in candidates),
                "final_5_types": " | ".join(str(c.get("chunk_type", "")) for c in candidates),
                "table_top_2_ids": " | ".join(str(c.get("chunk_id", "")) for c in table_full[:2]),
            })
        print(f"[{idx}/{len(qs)}] {q.get('question_id')} " + " / ".join(
            f"{m}:{next(x['hit_at_5'] for x in records[-3:] if x['method']==m)}"
            for m in METHODS))

    report_dir = ROOT / "reports"
    report_dir.mkdir(parents=True, exist_ok=True)
    detail_path = report_dir / f"retrieval_slots_{args.tag}.csv"
    fields = list(records[0])
    with detail_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

    # Aggregates by method/group. Compared by question ID, not a global score only.
    grouped = defaultdict(list)
    for item in records:
        grouped[(item["method"], "ALL")].append(item)
        grouped[(item["method"], item["group"])].append(item)
    summary = []
    for (method, group), entries in sorted(grouped.items()):
        found = sum(r["hit_at_5"] for r in entries)
        summary.append({"method": method, "group": group, "hit": found,
                        "total": len(entries), "rate_pct": round(100 * found / len(entries), 1)})
    summary_path = report_dir / f"retrieval_slots_{args.tag}_summary.csv"
    with summary_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary[0]))
        writer.writeheader()
        writer.writerows(summary)

    by_method = {m: {r["question_id"]: r for r in records if r["method"] == m} for m in METHODS}
    print("\n=== FINAL 5 HIT@5 ===")
    for row in summary:
        print(f"{row['method']:20s} {row['group']:28s} {row['hit']:2d}/{row['total']} ({row['rate_pct']}%)")
    baseline = by_method["hybrid5"]
    for method in ("hybrid4_table1", "hybrid3_table2"):
        gained = [qid for qid, r in by_method[method].items()
                  if r["hit_at_5"] and not baseline[qid]["hit_at_5"]]
        lost = [qid for qid, r in by_method[method].items()
                if not r["hit_at_5"] and baseline[qid]["hit_at_5"]]
        lost_procedure = [qid for qid in lost if baseline[qid]["group"] == "procedure_or_troubleshooting"]
        print(f"\n{method}: gained={gained} | lost={lost} | procedure_lost={lost_procedure}")
    print(f"\nDETAIL: {detail_path}")
    print(f"SUMMARY: {summary_path}")
    print("NOTE: This is retrieval/evidence coverage only, not LLM Answer or Abstention accuracy.")
    print("NOTE: The method reserves slots *after* interleave, not via deployed production code.")
    print("NOTE: Production latency/P95 must be tested separately; query embeddings were batched here.")


if __name__ == "__main__":
    main()
