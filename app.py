"""C / Streamlit 시연 화면 — 서버와 같은 answer_question()을 그대로 호출해서 결과를 보여준다.

실행: streamlit run app.py
공식 채점은 server.py(API)로만 한다. 이 화면은 팀 확인·발표 시연용.
"""
import json
import time
from pathlib import Path

import streamlit as st

from src import cache
from src.pipeline import EMBED_MODEL, GEN_MODEL, answer_question

ROOT = Path(__file__).resolve().parent
EXAMPLES = [json.loads(l)["question"] for l in open(ROOT / "evaluation/dev_questions.jsonl", encoding="utf-8") if l.strip()]
MODES = {"vector": "① Vector", "hybrid": "② Hybrid (BM25+Vector) — B 구현 후", "hybrid_rerank": "③ Hybrid + Re-ranking — B 구현 후"}
STATUS_TEXT = {"answered": "답변", "abstained": "거부 (근거 없음)", "unsupported_model": "대상 외 모델", "retrieval_error": "검색 오류"}

st.set_page_config(page_title="Brother RAG", layout="wide")
st.title("Brother 프린터 설명서 RAG")
st.caption(f"생성 `{GEN_MODEL}` · 임베딩 `{EMBED_MODEL}` · 답변 캐시 {'켜짐' if cache.enabled() else '꺼짐'}")

c1, c2 = st.columns([3, 1])
pick = c1.selectbox("예시 질문 (evaluation/dev_questions.jsonl)", ["직접 입력"] + EXAMPLES)
mode = c2.radio("검색 방식", list(MODES), format_func=MODES.get)
question = st.text_input("질문", value="" if pick == "직접 입력" else pick)

if st.button("질문하기", type="primary", disabled=not question.strip()):
    t0 = time.perf_counter()
    try:
        out = answer_question(question, mode=mode, with_hits=True)
    except Exception as e:  # 인덱스 없음·API 키 없음·LLM 오류
        st.error(f"오류: {type(e).__name__} — 인덱스(`python src/build_index.py`)와 `.env`의 OPENAI_API_KEY를 확인하세요.")
        st.stop()
    total = time.perf_counter() - t0
    d, u = out["debug"], out["usage"]

    left, right = st.columns([3, 2])
    with left:
        st.subheader("답변")
        (st.warning if out["abstained"] else st.success)(
            f"상태: {STATUS_TEXT.get(out['status'], out['status'])}" + (" · abstained=true" if out["abstained"] else ""))
        if d["retrieval_status"] == "retrieval_error":
            st.error(f"검색 오류: {d['reason']}" + (" — 이 검색 방식은 아직 구현 전입니다." if d["reason"] == "unsupported_retrieval_mode" else ""))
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
        st.caption(f"검색 상태 `{d['retrieval_status']}` · 사유 `{d['reason']}` · 대상 모델 {d['target_models'] or '없음 (전체 검색)'}")

    hits = d.get("hits", [])
    st.subheader(f"검색 후보 {len(hits)}개")
    for i, h in enumerate(hits, 1):
        label = f"{i}. PDF {h['source_pdf_page']}쪽 · {h['score_type']} {h['score']:.4f} · 적용 {', '.join(h['applicable_models']) or '-'}"
        with st.expander(label):
            st.caption(f"chunk_id `{h['chunk_id']}` · 문서 `{h['document_id']}` · 인쇄 쪽 {h.get('printed_page') or '-'}"
                       f" · 연결 페이지 {h.get('related_pdf_pages') or '-'}")
            st.text(h["content"][:3000])
