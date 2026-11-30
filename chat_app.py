"""C / Brother 프린터 상담 챗봇 — FINAL 제출판과 같은 answer_question()(코드 기본값)을 그대로 쓴다.

실행: streamlit run chat_app.py   (CHROMA_INDEX_DIR / CHROMA_COLLECTION 은 서버와 같게)
질문마다 따로 검색한다(이전 대화 내용은 검색에 쓰지 않음). 모델명을 질문에 넣어야 정확하다.
"""
import streamlit as st

from src.pipeline import answer_question

st.set_page_config(page_title="Brother 프린터 상담", page_icon="🖨️")
st.title("🖨️ Brother 프린터 상담 챗봇")
st.caption("공식 설명서·빠른 설정 가이드·브로슈어 6종(1,122쪽) 근거로 답해요. 질문에 모델명(예: MFC-L2885DW)을 넣어 주세요.")

if "msgs" not in st.session_state:
    st.session_state.msgs = []


def show(m):
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if m.get("evidence"):
            with st.expander(f"근거 {len(m['evidence'])}개"):
                for e in m["evidence"]:
                    st.markdown(f"- `{e['document_id']}` PDF **{e['pdf_page']}쪽**" + (f" · {e['title']}" if e.get("title") else ""))
        if m.get("meta"):
            st.caption(m["meta"])


with st.sidebar:
    if st.button("대화 지우기"):
        st.session_state.msgs = []
        st.rerun()
    st.markdown("**예시**\n- MFC-L2885DW 자동 양면 스캔 지원하나요?\n- DCP-T830DW 잉크 교체 방법 알려줘\n- HL-L2464DW 용지함 최대 몇 장?")

for m in st.session_state.msgs:
    show(m)

if q := st.chat_input("프린터에 대해 물어보세요"):
    user = {"role": "user", "content": q}
    st.session_state.msgs.append(user)
    show(user)
    with st.spinner("설명서에서 찾는 중… (보통 5~30초)"):
        try:
            out = answer_question(q, mode="hybrid")
            bot = {"role": "assistant", "content": out["answer"] or "(빈 답변)", "evidence": out["evidence"],
                   "meta": ("⚠️ 근거가 없어 답하지 않았어요 · " if out["abstained"] else "")
                   + f"토큰 {out['usage']['total_tokens']:,}"}
        except Exception as e:  # 인덱스 없음·API 키 없음·LLM 오류
            bot = {"role": "assistant", "content": f"오류가 났어요: {type(e).__name__}. 인덱스와 OPENAI_API_KEY를 확인하세요."}
    st.session_state.msgs.append(bot)
    show(bot)
