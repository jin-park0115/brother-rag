"""C / Streamlit 시연 화면 — 서버와 같은 answer_question()을 그대로 호출해서 결과를 보여준다.

실행: streamlit run app.py   (CHROMA_INDEX_DIR / CHROMA_COLLECTION 은 서버와 같게)
공식 채점은 server.py(API)로만 한다. 이 화면은 팀 확인·발표 시연용.
검색 방식은 대회 기간에 실제로 쓴 구성들이다. 선택하면 그 구성의 RETRIEVAL_*·ANSWER_GAP_FILL 값만 이 요청에 적용한다.
"""
import json
import os
import time
from pathlib import Path

import streamlit as st

from src import cache
from src.pipeline import EMBED_MODEL, GEN_MODEL, answer_question

ROOT = Path(__file__).resolve().parent
EXAMPLES = [json.loads(l)["question"] for l in open(ROOT / "evaluation/dev_questions.jsonl", encoding="utf-8") if l.strip()]

# 이름 → (retrieve mode, 환경 변수). 표에 없는 스위치는 코드 기본값(= FINAL 제출판).
PRESETS = {
    "① Vector 5": ("vector", {"RETRIEVAL_TABLE_SLOTS": "0", "RETRIEVAL_RERANK": "0", "ANSWER_GAP_FILL": "0"}),
    "② Hybrid 5 (BM25+Vector, RRF)": ("hybrid", {"RETRIEVAL_TABLE_SLOTS": "0", "RETRIEVAL_RERANK": "0", "ANSWER_GAP_FILL": "0"}),
    "③ Hybrid 4 + 사양표 행 1 (3차)": ("hybrid", {"RETRIEVAL_TABLE_SLOTS": "1", "RETRIEVAL_RERANK": "0", "ANSWER_GAP_FILL": "0"}),
    "④ Hybrid → API 리랭크 4+1 (4~8차)": ("hybrid", {"RETRIEVAL_RERANK_BACKEND": "api", "RETRIEVAL_GENERAL_SLOTS": "4", "RETRIEVAL_POOL_MAX": "20",
                                                   "RETRIEVAL_RERANK_BODY_CHARS_DEFAULT": "600", "ANSWER_GAP_FILL": "0"}),
    "⑤ Hybrid → BGE 로컬 리랭크 4+1 (9차)": ("hybrid", {"RETRIEVAL_RERANK_BACKEND": "local", "RETRIEVAL_GENERAL_SLOTS": "4",
                                                    "RETRIEVAL_POOL_MAX": "20", "ANSWER_GAP_FILL": "0"}),
    "⑥ Hybrid 8+1, 리랭크 없음 (11/29 후보)": ("hybrid", {"RETRIEVAL_RERANK_BACKEND": "hybrid", "RETRIEVAL_GENERAL_SLOTS": "8",
                                                     "RETRIEVAL_POOL_MAX": "20", "ANSWER_GAP_FILL": "0"}),
    "⑦ FINAL 제출판: 후보 40 → API 리랭크 20+1 + 보완 검색": ("hybrid", {}),
}
MANAGED = sorted({k for _, env in PRESETS.values() for k in env})
STATUS_TEXT = {"answered": "답변", "abstained": "거부 (근거 없음)", "unsupported_model": "대상 외 모델", "retrieval_error": "검색 오류"}


def apply(env):
    """선택한 구성만 적용 (이전 선택이 남지 않게 관리 대상 변수는 먼저 지움)."""
    for k in MANAGED:
        os.environ.pop(k, None)
    os.environ.update(env)


st.set_page_config(page_title="Brother RAG", layout="wide")
st.title("Brother 프린터 설명서 RAG")
st.caption(f"생성 `{GEN_MODEL}` · 임베딩 `{EMBED_MODEL}` · 답변 캐시 {'켜짐' if cache.enabled() else '꺼짐'} · 자료 6종 1,122쪽 · 청크 2,504개")

c1, c2 = st.columns([3, 2])
pick = c1.selectbox("예시 질문 (evaluation/dev_questions.jsonl)", ["직접 입력"] + EXAMPLES)
preset = c2.radio("검색 방식", list(PRESETS), index=len(PRESETS) - 1)
# 폼으로 묶어야 입력 직후(Enter 없이) 버튼을 눌러도 방금 쓴 질문이 그대로 넘어간다
with st.form("ask"):
    question = st.text_input("질문", value="" if pick == "직접 입력" else pick)
    submitted = st.form_submit_button("질문하기", type="primary")

if submitted and not question.strip():
    st.warning("질문을 입력하세요.")
if submitted and question.strip():
    mode, env = PRESETS[preset]
    apply(env)
    t0 = time.perf_counter()
    try:
        # 실행 중임을 보이게 (FINAL 제출판은 리랭크·보완 검색까지 해서 보통 5~30초)
        with st.spinner(f"검색하고 답변을 만드는 중이에요… ({preset.split(' ')[0]} · 보통 5~30초)"):
            out = answer_question(question, mode=mode, with_hits=True)
    except Exception as e:  # 인덱스 없음·API 키 없음·LLM 오류
        st.error(f"오류: {type(e).__name__} — 인덱스(`python -m src.build_index`)와 `.env`의 OPENAI_API_KEY를 확인하세요.")
        st.stop()
    total = time.perf_counter() - t0
    d, u = out["debug"], out["usage"]

    left, right = st.columns([3, 2])
    with left:
        st.subheader("답변")
        (st.warning if out["abstained"] else st.success)(
            f"상태: {STATUS_TEXT.get(out['status'], out['status'])}" + (" · abstained=true" if out["abstained"] else ""))
        if d.get("retrieval_status") == "retrieval_error":
            st.error(f"검색 오류: {d.get('reason')}")
        st.write(out["answer"])
        st.markdown("**인용 근거** (채점에는 앞 5개)")
        if out["evidence"]:
            for e in out["evidence"]:
                st.markdown(f"- `{e['document_id']}` · PDF **{e['pdf_page']}쪽**" + (f" · {e['title']}" if e.get("title") else ""))
        else:
            st.caption("근거 없음 (evidence: [])")
    with right:
        st.subheader("측정")
        m1, m2, m3 = st.columns(3)
        m1.metric("전체 시간", f"{total:.1f}초")
        m2.metric("토큰", f"{u['total_tokens']:,}")
        m3.metric("캐시", "적중" if u.get("cache_hit") else "미적중")
        st.caption(f"검색 방식 **{preset}** · 상태 `{d.get('retrieval_status')}` · 대상 모델 {d.get('target_models') or '없음 (전체 검색)'}")
        rr = d.get("rerank") or {}
        if rr:
            st.markdown("**재정렬**")
            backend = rr.get("backend") or "api"
            if backend == "api_fallback" and env.get("RETRIEVAL_RERANK_BACKEND") != "local":  # API 리랭크 구성에서는 원래 경로
                backend = "api"
            st.caption(f"방식 `{backend}` · 후보 {len(rr.get('candidate_ids') or [])}개 · "
                       f"대체 사유 `{rr.get('fallback_reason') or '-'}` · {rr.get('latency_ms', 0)}ms")
            if rr.get("candidate_ids"):
                with st.expander("재정렬 전 후보 순서 (Hybrid)"):
                    st.code("\n".join(f"{i}. {c}" for i, c in enumerate(rr["candidate_ids"], 1)))

    hits = d.get("hits", [])
    st.subheader(f"LLM에 넣은 근거 {len(hits)}개 (재정렬 후)")
    for i, h in enumerate(hits, 1):
        score = h.get("score")
        label = (f"{i}. {h.get('document_id')} · PDF {h.get('source_pdf_page')}쪽"
                 + (f" · {h.get('score_type', 'score')} {float(score):.4f}" if isinstance(score, (int, float)) else "")
                 + f" · 적용 {', '.join(h.get('applicable_models') or []) or '-'}")
        with st.expander(label):
            st.caption(f"chunk_id `{h.get('chunk_id')}` · 인쇄 쪽 {h.get('printed_page') or '-'}"
                       f" · 연결 페이지 {h.get('related_pdf_pages') or '-'}")
            st.text((h.get("content") or "")[:3000])
