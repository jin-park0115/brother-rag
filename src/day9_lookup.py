"""Opt-in exact lookup from the verified brochure records and evidence rows."""

import json
import logging
import os
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

LOGGER = logging.getLogger(__name__)


def normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def file_signature(path):
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_size


def read_jsonl(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source if line.strip()]


@lru_cache(maxsize=4)
def load_records(records_file, rows_file):
    rows = read_jsonl(rows_file[0])
    by_id = {row["chunk_id"]: row for row in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate brochure chunk IDs")

    result = []
    for record in read_jsonl(records_file[0]):
        row = by_id[record["chunk_id"]]
        if (row["document_type"] != "brochure" or row["chunk_type"] != "spec_row"
                or record["model"] not in row["applicable_models"]
                or any(record[k] != row[k]
                       for k in ("document_id", "source_pdf_page", "data_version"))):
            raise ValueError("Brochure lookup record and evidence row disagree")

        condition = normalize(record["condition"] or "")
        item = normalize(record["item"])
        # Expand the item alias only when its trailing parenthesis lists this exact condition.
        suffix = re.search(r"\(([^()]*)\)$", item)
        items = [item]
        if suffix and "/" in suffix[1] and condition in [part.strip() for part in suffix[1].split("/")]:
            items.append(item[:suffix.start()].rstrip())
        specs = [item for item in items if not condition]
        if condition:
            specs = [variant for item in items for variant in (f"{condition} {item}", f"{item} {condition}")]
        model = re.escape(normalize(record["model"]))
        alternatives = "|".join(map(re.escape, specs))
        stem = rf"{model}(?:의|에서)? (?:{alternatives})(?:은|는|이|가)?"
        source = r"브로슈어(?:를)? 기준(?:으로)?"
        pattern = re.compile(
            rf"(?:{source} {stem}|{stem} {source})"
            r"(?: 얼마(?:나)?(?:인가요|예요|에요|입니까)?| 알려\s?주세요)?"
        )
        result.append((pattern, record, row))
    return result


def lookup(question):
    if os.getenv("RETRIEVAL_SPEC_LOOKUP", "1") != "1":
        return None

    records_path = Path(os.getenv("RETRIEVAL_SPEC_LOOKUP_JSONL", "data/processed/brochure_records_c.jsonl"))
    rows_path = Path(os.getenv("RETRIEVAL_SPEC_LOOKUP_ROWS_JSONL", str(records_path.with_name("brochure_rows_c.jsonl"))))
    try:
        records = load_records(file_signature(records_path), file_signature(rows_path))
    except (OSError, ValueError, TypeError, KeyError):
        LOGGER.warning("Brochure lookup unavailable; using normal search")
        return None

    # Full match leaves comparisons, extra requests and unspecified sources on the normal path.
    query = normalize(question).rstrip("?. ")
    matched = [(record, row) for pattern, record, row in records if pattern.fullmatch(query)]
    if len(matched) != 1 or matched[0][0]["available"] is not True:
        return None

    record, row = matched[0]
    condition = f" ({record['condition']})" if record["condition"] else ""
    fact = f"{record['model']} | {record['item']}{condition}: {record['value']}"
    notes = "\n".join(note["text"] for note in record["footnotes"] if note["text"])
    context = "\n".join(part for part in (fact, notes, row["content"]) if part)
    answer = f"{record['model']} · {record['item']}{condition} — {record['value']}"
    if notes:
        answer += "\n" + notes
    return {**row, "verified_answer": answer, "content": context, "target_model": record["model"], "rank": 1}
