"""Experimental rule-based query classification.

This module does not change the existing retrieval baseline.
"""

import re

from src.model_router import extract_models


SPEC_WORDS = (
    "소비 전력", "전력", "피크", "사양", "해상도",
    "인쇄 속도", "무게", "크기", "용량", "전압",
    "최대", "최소", "몇 w", "ppm", "dpi",
)

PROCEDURE_WORDS = (
    "설정", "방법", "어떻게", "절차", "순서",
    "설치", "초기화", "연결", "메뉴", "해결",
)

COMPARISON_WORDS = (
    "비교", "차이", "어느 모델", " vs ", "대비",
)

COMPOUND_WORDS = (
    "그리고", "동시에", "하면서", "뿐만 아니라",
    "각각", "둘 다", " 및 ",
)


def classify_query(question):
    """Classify a question without changing retrieval behavior."""
    if not isinstance(question, str) or not question.strip():
        return {
            "question_type": "empty",
            "routing_status": "missing_model",
            "target_models": [],
            "has_exact_supported_model": False,
            "is_comparison": False,
            "is_compound": False,
            "suggested_mode": "vector",
        }

    routing = extract_models(question)
    models = routing.get("target_models", [])
    text = question.lower()

    is_comparison = (
        len(models) >= 2
        or any(word in text for word in COMPARISON_WORDS)
    )

    is_compound = any(
        word in text for word in COMPOUND_WORDS
    )

    has_spec = (
        any(word in text for word in SPEC_WORDS)
        or bool(re.search(
            r"\d+(?:\.\d+)?\s*(?:w|kw|ppm|dpi|mm|kg)\b",
            text,
        ))
    )

    has_procedure = any(
        word in text for word in PROCEDURE_WORDS
    )

    if is_comparison:
        question_type = "model_comparison"
    elif has_procedure:
        question_type = "procedure"
    elif has_spec:
        question_type = "spec_numeric"
    else:
        question_type = "general"

    return {
        "question_type": question_type,
        "routing_status": routing["routing_status"],
        "target_models": models,
        "has_exact_supported_model": (
            routing["routing_status"] == "resolved"
            and bool(models)
        ),
        "is_comparison": is_comparison,
        "is_compound": is_compound,
        "suggested_mode": (
            "hybrid"
            if has_spec or is_comparison or is_compound
            else "vector"
        ),
    }


if __name__ == "__main__":
    examples = [
        "MFC-L2805DW의 최대 소비 전력은?",
        "MFC-L2805DW의 Wi-Fi 설정 방법은?",
        "MFC-L2805DW와 MFC-L2885DW의 차이는?",
        "Wi-Fi를 연결하면서 양면 인쇄도 설정할 수 있나요?",
    ]

    for question in examples:
        result = classify_query(question)
        print("TYPE:", result["question_type"])
        print("MODE_HINT:", result["suggested_mode"])
        print("COMPARISON:", result["is_comparison"])
        print("COMPOUND:", result["is_compound"])
        print("---")

    print("QUERY_CLASSIFIER_OK")
