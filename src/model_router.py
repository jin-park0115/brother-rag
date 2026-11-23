"""Brother 프린터 모델 코드 추출 및 검증."""

import json
import re
from pathlib import Path

CATALOG_PATH = (
    Path(__file__).resolve().parent.parent
    / "config"
    / "model_catalog.json"
)

MODEL_PATTERN = re.compile(
    r"(?<![A-Z0-9])(?:(?:DCP|MFC|HL)-)?[TL]\d{3,4}[A-Z]{0,3}(?![A-Z0-9])",
    re.IGNORECASE,
)


def load_models():
    """지원하는 10개 모델 목록을 불러온다."""
    with open(CATALOG_PATH, encoding="utf-8") as f:
        return json.load(f)


def extract_models(question):
    """질문에 등장하는 모델을 찾아 검색 대상을 결정한다."""
    supported_models = load_models()
    found_models = []
    unsupported_codes = []
    ambiguous_codes = []

    tokens = MODEL_PATTERN.findall(question)

    for raw_token in tokens:
        token = raw_token.upper()

        matches = [
            model
            for model in supported_models
            if model == token or model.split("-", 1)[1] == token
        ]

        if len(matches) == 1:
            if matches[0] not in found_models:
                found_models.append(matches[0])
        elif len(matches) > 1:
            ambiguous_codes.append(token)
        else:
            partial_matches = [
                model
                for model in supported_models
                if model.startswith(token)
                or model.split("-", 1)[1].startswith(token)
            ]

            if partial_matches:
                ambiguous_codes.append(token)
            else:
                unsupported_codes.append(token)

    if unsupported_codes:
        status = "unsupported_model"
    elif ambiguous_codes:
        status = "ambiguous_model"
    elif not found_models:
        status = "missing_model"
    else:
        status = "resolved"

    return {
        "routing_status": status,
        "target_models": found_models,
        "unsupported_codes": unsupported_codes,
        "ambiguous_codes": ambiguous_codes,
    }
