"""Conservative, local menu-path preference over an existing rerank pool."""
import re

MODEL = re.compile(r"\b(?:DCP|MFC|HL)-[A-Z0-9]+\b", re.I)
BRACKET = re.compile(r"\[([^\]]+)\]")


def compact(text):
    return re.sub(r"[^가-힣a-z0-9]", "", text.casefold())


def aliases(label):
    parts = re.split(r"[()]", label)
    result = {compact(p) for p in parts if compact(p)}
    if "mptray" in result or "mp용지함" in result:
        result.add("다용도용지함")
    return result


def paths(hit):
    for line in hit.get("content", "").splitlines():
        if line.startswith("메뉴 경로:"):
            path, _, description = line.partition(" — ")
            labels = [aliases(x) for x in BRACKET.findall(path)]
            if len(labels) >= 2:
                yield labels, description


def grams(text):
    words = re.findall(r"[가-힣a-z0-9]+", MODEL.sub("", text.casefold()))
    return {w[i:i+2] for w in words for i in range(len(w)-1)}


def prefer_menu(question, selected, candidates, target_models, protected_id=None):
    """Keep the slot count; never evict unique query/model evidence or a spec row."""
    final = list(selected)
    models = set(target_models)
    if not models or not re.search(r"메뉴|경로|설정|항목", question):
        return final, []
    query = compact(MODEL.sub("", question))
    pool = [h for h in candidates if not h.get("outside_target")
            and models <= set(h.get("applicable_models") or [])]
    all_paths = [p for h in pool for p, _ in paths(h)]
    # Only labels actually named by the user constrain a path, including aliases.
    named = {tuple(sorted(label)) for p in all_paths for label in p
             if any(a in query for a in label)}
    eligible = []
    for hit in pool:
        for path, description in paths(hit):
            explicit = re.search(r"적용 모델\s*:\s*([^)]*)", description)
            if explicit and not models <= set(MODEL.findall(explicit[1].upper())):
                continue
            labels = {tuple(sorted(label)) for label in path}
            if (any(a in query for a in path[-1])
                    and any(any(a in query for a in label) for label in path[:-1])
                    and named <= labels):
                eligible.append(hit)
                break
    # Conflicting matches are left to the original reranker.
    missing = {h["chunk_id"]: h for h in eligible
               if h["chunk_id"] not in {x["chunk_id"] for x in final}}
    if len(missing) != 1:
        return final, []
    added = next(iter(missing.values()))
    query_grams = grams(question)
    def coverage(hit):
        return query_grams & grams(hit.get("content", ""))
    for i in range(len(final)-1, -1, -1):
        old = final[i]
        if (old["chunk_id"] == protected_id or old.get("row_models")
                or old.get("chunk_type") == "table_row"):
            continue
        keep = final[:i] + final[i+1:] + [added]
        covered = set().union(*(coverage(h) for h in keep))
        covered_models = set().union(*(set(h.get("applicable_models") or []) for h in keep))
        if not coverage(old) <= covered or not (models & set(old.get("applicable_models") or [])) <= covered_models:
            continue
        final[i] = added
        return final, [{"added_id": added["chunk_id"], "removed_id": old["chunk_id"]}]
    return final, []
