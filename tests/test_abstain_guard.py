"""A 검수 / 거절 안전장치(src/generate.py says_not_found) 회귀 테스트 — LLM 호출 없음, 비용 0원

공지(11/24): 본문만 '확인할 수 없음'이고 abstained=false면 오답, 답할 수 있는 질문에 abstained=true여도 오답.
→ 첫 문장 표현이 조금 달라도 판정이 바뀌지 않는지 고정한다.
  - 답변(False): 목록에 없음 = 미지원(공식 DEV-06), 가이드 단계 적용 제외, 설명서 내 상충, 부분 답변
  - 거절(True): 설명서에 값 자체가 없음, 다른 조건의 값만 있음, 질문을 되묻는 '…지 않는지는 확인할 수 없음'
문항 출처: evaluation/answerability_cases_a.jsonl (AB = 거절, AN = 답변)

실행: python tests/test_abstain_guard.py   (pytest로도 실행 가능)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from src.generate import says_not_found  # noqa: E402

CASES = [
    # (설명, LLM 답변 첫 문장 예시, 거절이어야 하나)
    ("AN01 미지원 표준형", "MFC-L2805DW는 자동 양면 스캔을 지원하지 않습니다(설명서의 자동 양면 스캔 적용 모델 목록에 없음).", False),
    ("AN01 미지원 변형 — 목록에 나와 있지 않음", "MFC-L2805DW는 설명서의 자동 양면 스캔 적용 모델 목록에 나와 있지 않습니다.", False),
    ("AN02 미지원 변형 — 목록에서 찾을 수 없음", "HL-L2464DW는 LAN 적용 모델 목록에서 찾을 수 없으므로 유선 LAN을 지원하지 않습니다.", False),
    ("AN06 단계 제외", "DCP-T830DW는 9단계를 따르지 않습니다. 9단계는 MFC-T930DW/MFC-T935DW만 해당합니다.", False),
    ("AN06 단계 제외 변형 — 명시되어 있지 않음", "9단계 적용 모델에 DCP-T830DW는 명시되어 있지 않습니다.", False),
    ("AN09 설명서 내 상충", "설명서 안에서 기재가 다릅니다. 61쪽은 80매, 460쪽 각주는 1매입니다.", False),
    ("부분 답변 — 첫 문장이 답", "네, DCP-T830DW는 유선 LAN을 지원합니다. 다만 케이블 길이 제한은 설명서에 기재되어 있지 않습니다.", False),
    ("잘못된 전제 정정", "DCP-T830DW는 잉크젯 제품이라 토너 카트리지를 사용하지 않습니다.", False),
    ("AB01 값 없음", "DCP-T830DW의 분당 인쇄 매수는 설명서에서 확인할 수 없습니다.", True),
    ("AB03 다른 조건 값만 있음", "절전 모드 기준 첫 장 출력 시간은 설명서에 기재되어 있지 않습니다. 대기 모드에서는 8.5초 미만입니다.", True),
    ("AB04 설명서 밖", "HL-L2464DW의 판매 가격은 설명서에 기재되어 있지 않습니다.", True),
    ("되묻는 표현 — 지원하지 않는지는 확인 불가", "DCP-T830DW가 컬러 인쇄를 지원하지 않는지는 설명서에서 확인할 수 없습니다.", True),
]


def test_abstain_guard():
    wrong = [(name, text, expect) for name, text, expect in CASES if says_not_found(text) != expect]
    for name, text, expect in wrong:
        print(f"❌ {name}: 기대 {'거절' if expect else '답변'} / 실제 {'답변' if expect else '거절'} — {text}")
    assert not wrong, f"{len(wrong)}/{len(CASES)}개 판정 오류"


if __name__ == "__main__":
    test_abstain_guard()
    print(f"OK 거절 안전장치 {len(CASES)}개")
