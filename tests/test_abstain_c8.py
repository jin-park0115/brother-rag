"""8차 C안 / 거절 판정(src/generate.py decide_abstained) 회귀 테스트 — LLM 호출 없음, 비용 0원

7차에서 모델별로 나눠 답하고 한 모델은 답했는데 전체가 거절된 사례(부당 거절)를 C2(모델별 구간 규칙)로 살리고,
핵심 값이 없는 답에 다른 조건 값만 덧붙인 경우(AB03 패턴)는 계속 거절하는지 고정한다.
예시 문장은 7차 패턴을 본떠 새로 쓴 것 (공식 로그 원문 아님).

실행: python tests/test_abstain_c8.py   (pytest로도 실행 가능)
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("ABSTAIN_SEGMENT_RULE", "1")
from src import generate as g  # noqa: E402

CASES = [
    # (설명, LLM 이 준 abstained, 답변, 기대 거절 여부, 기대 source)
    ("두 모델 중 뒤 모델만 답함 (7차 부당 거절 패턴)", False,
     "DCP-T830DW 잉크젯: 근거에 해당 옵션 이름이 기재되어 있지 않습니다. DCP-L2640DW 레이저: 옵션 이름은 [토너 절약 모드]입니다.",
     False, "segment_override"),
    ("두 모델 중 뒤 모델만 답함, 라벨 뒤 설명 없음", False,
     "DCP-T830DW: 해당 옵션명은 설명서 근거에 기재되어 있지 않습니다. DCP-L2640DW: [토너 절약 모드]입니다.",
     False, "segment_override"),
    ("LLM 이 true 를 줬어도 한 모델이라도 답했으면 부분 답변", True,
     "MFC-T930DW: [포스터(2x2)]를 선택합니다. DCP-T830DW: 이 기능은 설명서에 기재되어 있지 않습니다.",
     False, "segment_override"),
    ("두 모델 모두 기재 없음 → 거절", False,
     "DCP-T830DW: 기재되어 있지 않습니다. DCP-L2640DW: 확인할 수 없습니다.",
     True, "postprocess"),
    ("AB03 패턴: 핵심 값 없음 + 다른 조건 값 덧붙임 → 거절 유지", False,
     "절전 모드 기준 첫 장 출력 시간은 설명서에 기재되어 있지 않습니다. 대기 모드에서는 8.5초 미만입니다.",
     True, "postprocess"),
    ("핵심 코드 의미 없음 + 무관한 안내 덧붙임 → 거절 유지", False,
     "TS-07이 뜻하는 문제는 설명서 근거에 기재되어 있지 않습니다. 공유기가 여러 WEP 키를 쓰면 첫 번째 키를 사용하십시오.",
     True, "postprocess"),
    ("한 모델만 언급한 '없음' 답 → 거절 유지", False,
     "MFC-L2885DW: 정숙 모드의 분당 인쇄 속도는 설명서에 기재되어 있지 않습니다.",
     True, "postprocess"),
    ("확인된 부분이 첫 문장 (C1 이 노리는 모양) → 답변", False,
     "원격 명령은 96, 옵션은 2입니다. 다만 제품 메뉴 경로는 설명서에 기재되어 있지 않습니다.",
     False, None),
    ("LLM 이 true, 모델 구분 없음 → 거절", True,
     "판매 가격은 설명서에 기재되어 있지 않습니다.",
     True, "llm"),
    ("두 모델 모두 미지원(근거 있는 답) → 답변", False,
     "MFC-L2805DW: 자동 양면 스캔을 지원하지 않습니다. DCP-L2640DW: 자동 양면 스캔을 지원하지 않습니다.",
     False, None),
    ("빈 답 → 거절", False, "", True, "empty"),
]


def test_decide_abstained():
    wrong = []
    for name, llm_flag, answer, expect, source in CASES:
        got, info = g.decide_abstained({"abstained": llm_flag, "answer": answer}, answer)
        if got != expect or info["abstain_source"] != source:
            wrong.append((name, expect, got, source, info["abstain_source"]))
    for name, expect, got, source, src in wrong:
        print(f"❌ {name}: 기대 {expect}/{source} · 실제 {got}/{src}")
    assert not wrong, f"{len(wrong)}/{len(CASES)}개 판정 오류"


def test_segment_rule_off_restores_5th():
    """ABSTAIN_SEGMENT_RULE=0 이면 5차와 같은 판정 (첫 문장 규칙만)."""
    os.environ["ABSTAIN_SEGMENT_RULE"] = "0"
    try:
        answer = CASES[0][2]
        got, info = g.decide_abstained({"abstained": False, "answer": answer}, answer)
        assert got is True and info["abstain_source"] == "postprocess"
    finally:
        os.environ["ABSTAIN_SEGMENT_RULE"] = "1"


if __name__ == "__main__":
    test_decide_abstained()
    test_segment_rule_off_restores_5th()
    print(f"OK 8차 거절 판정 {len(CASES)}개 + 스위치 끔 1개")
