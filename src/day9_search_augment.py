"""Opt-in, bounded lexical supplements for known retrieval vocabulary gaps."""

import json
import logging
import os
import re
from collections import defaultdict
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

LOGGER = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[1]
TERM_GROUPS = (
    ("기지국 ID", "스테이션 ID"),
    ("다목적 용지함", "다용도 용지함", "MP Tray"),
    ("수동 급지대", "수동 급지 슬롯", "수동 공급 슬롯"),
    ("저소음 모드", "정숙 모드"),
    ("더 인쇄", "계속 인쇄"),
    ("일반 설정", "General Setup"),
    ("용지함 설정", "Tray Setting"),
    ("용지 확인", "Check Paper"),
)
DIMENSION = re.compile(r"높이|너비|깊이|가로|세로|(?:제품|본체|기기)\s*(?:크기|치수)")
NON_DEVICE_DIMENSION = re.compile(r"ADF|용지|문서|스캐너|디스플레이|LCD|출력\s*영역", re.IGNORECASE)
DEVICE_DIMENSION_SECTION = re.compile(r"제품\s*크기|본체\s*크기|제품\s*치수|일반\s*사양\s*>\s*크기")
DEVICE_DIMENSION_BODY = re.compile(r"(?:^|\n)\s*(?:제품\s*)?크기\s*(?:\n|\(|:)")
PROCEDURE_QUERY = re.compile(r"경로|메뉴|어떻게|어디서|방법|단계|절차|설정")
NUMBERED_STEPS = re.compile(r"^\s*\d+\.\s*", re.MULTILINE)
FEED = re.compile(r"한\s*장씩")
THOUSANDS = re.compile(r"(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)")
KBPS = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*kbps(?![A-Za-z])", re.IGNORECASE)
BPS = re.compile(r"(?<![\d.,])((?:\d{1,3}(?:,\d{3})+|\d+))\s*bps(?![A-Za-z])", re.IGNORECASE)


def enabled():
    return os.getenv("RETRIEVAL_SEARCH_AUGMENT", "1") == "1"   # 9차 제출 설정: 기본 켜짐


def expand_model_aliases(query, supported_models):
    aliases = {}
    ambiguous = set()
    for model in supported_models:
        short = model.rsplit("-", 1)[-1].upper()
        for alias in (short, re.sub(r"[A-Z]+$", "", short)):
            if alias in aliases and aliases[alias] != model:
                ambiguous.add(alias)
            aliases[alias] = model
    for alias in ambiguous:
        aliases.pop(alias)
    if not aliases:
        return query
    pattern = "|".join(map(re.escape, sorted(aliases, key=len, reverse=True)))
    return re.sub(rf"(?<![A-Z0-9-])(?:{pattern})(?![A-Z0-9-])",
                  lambda m: aliases[m[0].upper()], query, flags=re.IGNORECASE)


def lexical_query(query):
    terms = []
    folded = query.casefold()
    for group in TERM_GROUPS:
        if any(term.casefold() in folded for term in group):
            terms.extend(term for term in group if term.casefold() not in folded)
    if FEED.search(query):
        terms.extend(("수동 급지 슬롯", "수동 공급 슬롯"))
    terms.extend(m[0].replace(",", "") for m in THOUSANDS.finditer(query))
    for match in KBPS.finditer(query):
        bps = Decimal(match[1]) * 1000
        if bps == bps.to_integral_value():
            terms.append(f"{int(bps)} bps")
    for match in BPS.finditer(query):
        value = int(match[1].replace(",", ""))
        terms.append(f"{Decimal(value) / 1000:f} kbps")
    return f"{query} {' '.join(dict.fromkeys(terms))}" if terms else None


def explicit_source(query):
    brochure = bool(re.search(r"브로슈어(?:를)?\s*기준", query))
    manual = bool(re.search(r"(?:사용자\s*)?설명서(?:를)?\s*기준", query))
    if brochure == manual:
        return None
    return "BRO-" if brochure else "MAN-"


def applies(hit, model, source):
    scope = hit.get("row_models") or hit.get("applicable_models") or ()
    return model in scope and (not source or hit["document_id"].startswith(source))


def chunks_path():
    return Path(os.getenv("RETRIEVAL_SEARCH_CHUNKS_JSONL", str(ROOT / "data/processed/chunks.jsonl")))


@lru_cache(maxsize=4)
def dimension_rows(path, modified_ns, size):
    with path.open(encoding="utf-8-sig") as stream:
        rows = (json.loads(line) for line in stream if line.strip())
        return [
            row for row in rows
            if (row.get("chunk_type") in {"figure", "section", "spec_row", "table_row"}
                and (DEVICE_DIMENSION_SECTION.search(row.get("section") or "")
                     or DEVICE_DIMENSION_BODY.search(row.get("content") or ""))
                and re.search(r"(?:\d\s*mm|단위\s*:\s*mm)\b",
                              row.get("content") or "", re.IGNORECASE))
        ]


def dimension_hit(query, model, source):
    axis = DIMENSION.search(query)
    if not axis or NON_DEVICE_DIMENSION.search(query):
        return None
    path = chunks_path()
    try:
        stat = path.stat()
        rows = dimension_rows(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError):
        LOGGER.warning("Dimension supplement unavailable; keeping normal results")
        return None

    matches = []
    axis_word = axis[0]
    for row in rows:
        if not applies(row, model, source):
            continue
        text = row["content"]
        # A labelled dimension figure is stronger than a section that only contains symbols.
        quality = (axis_word in text, row["chunk_type"] == "figure", model in text)
        matches.append((quality, row))
    return max(matches, key=lambda pair: pair[0])[1] if matches else None


def section_parts(section):
    return tuple(part.strip() for part in section.split(">") if part.strip())


@lru_cache(maxsize=4)
def procedure_index(path, modified_ns, size):
    anchors = {}
    children = defaultdict(list)
    with path.open(encoding="utf-8-sig") as stream:
        for line in stream:
            if not line.strip():
                continue
            row = json.loads(line)
            if row.get("chunk_type") != "section":
                continue
            parts = section_parts(row.get("section") or "")
            if not parts:
                continue
            page_key = (row["document_id"], row["source_pdf_page"])
            anchors[row["chunk_id"]] = (row, page_key + (parts,))
            text = row.get("content") or ""
            if len(parts) > 1 and len(NUMBERED_STEPS.findall(text)) >= 2 and "[" in text:
                children[page_key + (parts[:-1],)].append(row)
    return anchors, children


# Ignore words common to most menu titles when comparing their subject matter.
PROCEDURE_GENERIC_TERMS = {"변경", "설정", "제품", "방법", "메뉴", "경로", "절차", "단계", "용지"}


def procedure_terms(text):
    text = text.casefold().replace("종류", "유형")
    text = re.sub(r"수신(?:한|된)", "수신", text)
    return set(re.findall(r"[가-힣a-z]{2,}", text)) - PROCEDURE_GENERIC_TERMS


def procedure_hit(query, candidates, model, source, seen):
    if os.getenv("RETRIEVAL_PROCEDURE_CHILDREN", "1") != "1" or not PROCEDURE_QUERY.search(query):  # 9차 제출 설정: 기본 켜짐
        return None
    path = chunks_path()
    try:
        stat = path.stat()
        anchors, children = procedure_index(path, stat.st_mtime_ns, stat.st_size)
    except (OSError, ValueError, KeyError, TypeError):
        LOGGER.warning("Procedure supplement unavailable; keeping normal results")
        return None
    query_terms = procedure_terms(query)
    ranked = {}
    for hit in candidates[:20]:
        if hit.get("outside_target") or hit["chunk_id"] not in anchors:
            continue
        anchor, key = anchors[hit["chunk_id"]]
        if not applies(anchor, model, source):
            continue
        matches = [row for row in children.get(key, ()) if applies(row, model, source)]
        if len(matches) != 1:
            continue
        # Match title terms inside query words as Korean particles may be attached.
        score = sum(any(term in word for word in query_terms)
                    for term in procedure_terms(key[-1][-1]))
        child = matches[0]
        ranked[child["chunk_id"]] = (score, child)

    ordered = sorted(ranked.values(), key=lambda pair: pair[0], reverse=True)
    if not ordered or not ordered[0][0]:
        return None
    if len(ordered) > 1 and ordered[0][0] == ordered[1][0]:
        return None
    child = ordered[0][1]
    return child if child["chunk_id"] not in seen else None


def augment(query, candidates, model, top_k, search_lexical):
    """Keep normal results and reserve up to two positions for new evidence."""
    source = explicit_source(query)
    seen = {hit["chunk_id"] for hit in candidates}
    added = []
    dimension = dimension_hit(query, model, source)
    if dimension is not None and dimension["chunk_id"] not in seen:
        added.append({**dimension, "search_augment": "dimensions", "score": 0.0})
        seen.add(dimension["chunk_id"])

    procedure = procedure_hit(query, candidates, model, source, seen)
    if procedure is not None:
        added.append({**procedure, "search_augment": "procedure_child", "score": 0.0})
        seen.add(procedure["chunk_id"])

    expanded = lexical_query(query) if len(added) < 2 else None
    if expanded:
        try:
            hits = search_lexical(question=expanded, target_models=[model], top_k=8)
        except Exception:
            LOGGER.warning("Lexical supplement unavailable; keeping normal results", exc_info=True)
        else:
            for hit in hits:
                if hit["chunk_id"] not in seen and applies(hit, model, source):
                    added.append({**hit, "search_augment": "lexical"})
                    break

    # Supplemental hit ranks stay outside the original top-five fallback.
    for offset, hit in enumerate(added, start=1):
        hit.update(rank=top_k + offset)
    return candidates[:5] + added + candidates[5:]
