"""Expand evidence from explicit references and adjacent chunks in the same section."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path
import re


MODEL = re.compile(r"\b(?:DCP|MFC|HL)-[A-Z0-9]+\b", re.I)
SPACE = re.compile(r"\s+")
WORD = re.compile(r"[가-힣A-Za-z0-9]+")
CHUNK_ORDER = re.compile(r"#(\d+)$")


def body(hit):
    text = hit.get("content") or ""
    if text.startswith("[") and "]" in text.split("\n", 1)[0]:
        text = text.partition("\n")[2]
    return re.split(r"uu\s*관련\s*정보\s*:", text, maxsplit=1)[0]


def compact(hit):
    return SPACE.sub("", body(hit)).casefold()


def grams(text):
    return {word[i:i + 2] for word in WORD.findall(MODEL.sub("", text).casefold())
            for i in range(len(word) - 1)}


def scope(hit):
    return set(hit.get("applicable_models") or [])


def section_key(hit):
    return hit.get("document_id"), hit.get("section"), tuple(sorted(scope(hit)))


def rows(path):
    with Path(path).open(encoding="utf-8-sig") as file:
        for line in file:
            if line.strip():
                yield json.loads(line)


@lru_cache(maxsize=4)
def load_index(chunks, links):
    by_id = {hit["chunk_id"]: hit for hit in rows(chunks)}
    refs, groups, neighbors = defaultdict(list), defaultdict(list), {}
    for ref in rows(links):
        if ref.get("match", "").startswith("해당 절"):
            refs[ref["from_chunk_id"]].extend(ref["to_chunk_ids"])
    for hit in by_id.values():
        match = CHUNK_ORDER.search(hit["chunk_id"])
        if match and hit.get("section") and isinstance(hit.get("source_pdf_page"), int):
            groups[section_key(hit)].append((hit["source_pdf_page"], int(match[1]), hit["chunk_id"]))
    for group in groups.values():
        group.sort()
        for i, (page, order, cid) in enumerate(group):
            neighbors[cid] = [neighbor for p, n, neighbor in group[max(0, i-1):i+2]
                              if neighbor != cid and (abs(page-p) == 1 or
                                                      (page == p and abs(order-n) == 1))]
    return by_id, refs, neighbors


def expand(question, hits, target_models, limit, index, protected_id=None):
    """Choose at most one linked hit. Replace only text already fully covered."""
    by_id, refs, neighbors = index
    final = list(hits[:limit])
    occupied = {h["chunk_id"] for h in final}
    models = set(target_models)
    if not models or not final or not limit:
        return final, None

    canonical = [by_id.get(hit["chunk_id"], hit) for hit in final]
    replace = None
    if len(final) == limit:
        for i in range(len(final) - 1, -1, -1):
            hit = canonical[i]
            text = compact(hit)
            if (hit["chunk_id"] == protected_id or not text or final[i].get("outside_target")
                    or hit.get("row_models") or not scope(hit)):
                continue
            if any(j != i and section_key(keep) == section_key(hit)
                   and not final[j].get("outside_target") and text in compact(keep)
                   for j, keep in enumerate(canonical)):
                replace = i
                break
        if replace is None:
            return final, None

    query = grams(question)
    eligible = []
    for source in final:
        if source.get("outside_target"):
            continue
        sid = source["chunk_id"]
        anchor = by_id.get(sid)
        if not anchor:
            continue
        anchor_scope = models & scope(anchor)
        for kind, links in (("reference", refs), ("continuation", neighbors)):
            for cid in links.get(sid, ()):
                if cid in occupied or cid not in by_id:
                    continue
                target = by_id[cid]
                applicable = models & scope(target)
                if not applicable or applicable != anchor_scope:
                    continue
                text = compact(target)
                if not text or any(section_key(keep) == section_key(target) and text in compact(keep)
                                   for keep in canonical):
                    continue
                overlap = len(query & grams(body(target)))
                if overlap:
                    eligible.append((overlap, kind == "reference", sid, cid, kind))
    if not eligible:
        return final, None

    _, _, source, selected, kind = max(eligible)
    removed = final[replace]["chunk_id"] if replace is not None else None
    if replace is None:
        final.append(by_id[selected])
    else:
        final[replace] = by_id[selected]
    return final, {"source_id": source, "added_id": selected, "removed_id": removed, "kind": kind}
