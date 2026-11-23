"""A+B / 검색만 채점하는 평가 (LLM 답변 없음) — 청크·검색 버전끼리 빠르게 비교

정답 = (문서, PDF 쪽) 일치. 문항에 gold_contains가 있으면 그 글자가 청크 본문에도 있어야 정답(행 단위로 엄격하게).

지표 (v2, 진님 리뷰 반영)
  Hit@1 / Hit@5(모델별) : retriever가 모델마다 따로 낸 top-k를 이어 붙인 목록 기준 (두 모델 질문이면 최대 10개)
  Hit@LLM               : 실제 파이프라인처럼 pipeline.interleave()로 섞고 중복 뺀 뒤 앞 max_context_chunks(5)개 기준
                          = LLM이 실제로 보는 근거. 방식 비교는 이 값을 기준으로 볼 것
  유형별 Hit@LLM        : 문항 category별 (절차형 등이 나빠지는지 확인용)
청크 번호가 바뀌어도 문항 파일을 고칠 필요가 없게 chunk_id 대신 쪽·글자로 매긴다.

모드
  --mode bm25-local  (기본, 비용 0원) chunks.jsonl을 읽어 간이 BM25로 검색. API·색인 불필요.
                     Kiwi(kiwipiepy)가 있으면 형태소, 없으면 글자 2개 단위. 모델 필터는 retriever와 같은 규칙
                     (질문의 대상 모델별로 applicable_models에 그 모델이 있는 청크만, 모델 없으면 전체).
  --mode vector / hybrid / (B가 추가한 모드 이름)  src.retriever.retrieve(mode=…)를 그대로 호출
                     → 질문마다 임베딩 API 비용이 조금 듦 (--yes 필요). retriever가 모르는 모드면 오류로 표시

예)
  python evaluation/retrieval_eval.py --tag v17_bm25
  python evaluation/retrieval_eval.py --tag v17_vector --mode vector --yes
  python evaluation/retrieval_eval.py --questions evaluation/retrieval_questions_a.jsonl evaluation/laser_questions.jsonl

결과: 화면 요약 + reports/retrieval_eval_<tag>.csv (문항별 정답 순위). 질문·정답 쪽만 있고 답변 원문은 없음.
※ 공식 평가 문항·결과는 다른 팀과 공유 금지 (Portal 규칙)
"""
import argparse
import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from itertools import chain, zip_longest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DEFAULT_Q = ["evaluation/dev_questions.jsonl", "evaluation/laser_questions.jsonl",
             "evaluation/public_questions.jsonl", "evaluation/retrieval_questions_a.jsonl"]
MODEL_CODE = re.compile(r"(?:DCP|MFC|HL)-[TL]\d{3,4}[A-Z]{0,4}")


def interleave(candidates):
    """src/pipeline.py interleave()와 같은 규칙: 모델별 후보를 번갈아 섞고 같은 chunk_id는 한 번만.
    (pipeline을 import하면 생성 모델 설정까지 불러오므로 규칙만 복사 — pipeline이 바뀌면 같이 맞출 것)"""
    groups = {}
    for c in candidates:
        groups.setdefault(c.get("target_model"), []).append(c)
    out, seen = [], set()
    for c in chain.from_iterable(zip_longest(*groups.values())):
        if c and c.get("chunk_id") not in seen:
            seen.add(c.get("chunk_id"))
            out.append(c)
    return out


def context_size():
    """config/generation.yaml의 max_context_chunks (LLM에 넣는 근거 수). 못 읽으면 5"""
    m = re.search(r"^max_context_chunks:\s*(\d+)", (ROOT / "config/generation.yaml").read_text(encoding="utf-8"), re.M) \
        if (ROOT / "config/generation.yaml").exists() else None
    return int(m.group(1)) if m else 5


def load_jsonl(path):
    p = ROOT / path
    if not p.exists() or not p.stat().st_size:
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def tokenizer():
    try:
        from kiwipiepy import Kiwi
        kiwi = Kiwi()
        keep = ("NN", "SL", "SN", "XR", "VV", "VA")   # 다라님 #34 품사 필터와 같은 계열
        return "kiwi", lambda t: [x.form.lower() for x in kiwi.tokenize(MODEL_CODE.sub(" ", t)) if x.tag.startswith(keep)]
    except Exception:
        def bigram(t):
            out = []
            for w in re.findall(r"[가-힣]+|[A-Za-z]+|\d+", MODEL_CODE.sub(" ", t).lower()):
                out.append(w)
                if re.match("[가-힣]", w) and len(w) > 2:
                    out += [w[i:i + 2] for i in range(len(w) - 1)]
            return out
        return "bigram", bigram


class LocalBM25:
    def __init__(self, chunks, tok, k1=1.2, b=0.75):
        self.c, self.tok, self.k1, self.b = chunks, tok, k1, b
        self.tf = [Counter(tok(c["content"])) for c in chunks]
        self.len = [sum(t.values()) for t in self.tf]
        self.avg = sum(self.len) / len(self.len)
        self.df = Counter(w for t in self.tf for w in t)
        self.N = len(chunks)

    def search(self, q, models, k):
        qt = self.tok(q)
        out = []
        for i, c in enumerate(self.c):
            if models is not None and not set(models) & set(c.get("applicable_models") or []):
                continue
            tf, s = self.tf[i], 0.0
            for w in qt:
                if w in tf:
                    idf = math.log(1 + (self.N - self.df[w] + .5) / (self.df[w] + .5))
                    s += idf * tf[w] * (self.k1 + 1) / (tf[w] + self.k1 * (1 - self.b + self.b * self.len[i] / self.avg))
            if s > 0:
                out.append((s, c))
        out.sort(key=lambda x: -x[0])
        return [c for _, c in out[:k]]


def detect_models(q, catalog):
    found = []
    for code in MODEL_CODE.findall(q.upper()):
        if code in catalog and code not in found:
            found.append(code)
    return found


def is_hit(c, q):
    if c.get("document_id") != q["source_document"] or c.get("source_pdf_page") not in q["source_pdf_pages"]:
        return False
    g = q.get("gold_contains")
    return not g or re.sub(r"\s+", "", g) in re.sub(r"\s+", "", c.get("content", ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="local")
    ap.add_argument("--mode", default="bm25-local", help="bm25-local(무료) / vector / hybrid / B가 retriever에 추가한 모드")
    ap.add_argument("--chunks", default="data/processed/chunks.jsonl")
    ap.add_argument("--questions", nargs="+", default=DEFAULT_Q)
    ap.add_argument("--top-k", type=int, default=5)
    ap.add_argument("--yes", action="store_true", help="vector/hybrid: 임베딩 API 비용 발생에 동의")
    args = ap.parse_args()

    qs = [q for f in args.questions for q in load_jsonl(f)
          if q.get("source_pdf_pages") and q.get("answerable", True) is not False]
    if not qs:
        sys.exit("문항이 없습니다 (--questions 확인)")
    catalog = json.loads((ROOT / "config/model_catalog.json").read_text(encoding="utf-8"))

    if args.mode == "bm25-local":
        chunks = load_jsonl(args.chunks)
        name, tok = tokenizer()
        engine = LocalBM25(chunks, tok)
        versions = sorted({str(c.get("data_version")) for c in chunks})
        print(f"[bm25-local · {name}] 청크 {len(chunks)}개 {versions} · 문항 {len(qs)}개 · 비용 0원")

        def run(q):
            models = detect_models(q["question"], catalog) or None
            if models is None:
                return engine.search(q["question"], None, args.top_k)
            res = []
            for m in models:   # retriever와 같이 모델별로 따로 검색해서 합침
                res += [dict(c, target_model=m) for c in engine.search(q["question"], [m], args.top_k)]
            return res
    else:
        if not args.yes:
            sys.exit(f"{args.mode} 모드는 질문 {len(qs)}개만큼 임베딩 API를 호출합니다(비용 발생). 동의하면 --yes를 붙이세요.")
        from src.retriever import retrieve

        def run(q):
            r = retrieve(q["question"], mode=args.mode, top_k=args.top_k)
            if r.get("status") == "retrieval_error":
                print(f"  ⚠️ {q.get('question_id')}: retrieval_error ({r.get('reason')})")
            return r.get("candidates") or []

    ctx = context_size()
    rows, h1, h5, hl, mrr = [], 0, 0, 0, 0.0
    by_cat = defaultdict(lambda: [0, 0])
    for q in qs:
        cands = run(q)
        rank = next((i + 1 for i, c in enumerate(cands) if is_hit(c, q)), None)
        llm = interleave(cands)[:ctx]   # LLM이 실제로 받는 근거
        lrank = next((i + 1 for i, c in enumerate(llm) if is_hit(c, q)), None)
        n_models = max(1, len(detect_models(q["question"], catalog)))
        h1 += rank == 1
        h5 += rank is not None and rank <= args.top_k * n_models
        hl += lrank is not None
        mrr += 1 / lrank if lrank else 0
        cat = q.get("category") or "기타"
        by_cat[cat][0] += lrank is not None
        by_cat[cat][1] += 1
        top = llm[0] if llm else {}
        rows.append({"question_id": q.get("question_id"), "category": cat, "models": n_models,
                     "gold_pages": " ".join(map(str, q["source_pdf_pages"])),
                     "rank_per_model": rank or "", "rank_llm": lrank or "",
                     "top1": f"{top.get('document_id', '')[:9]} p{top.get('source_pdf_page', '')}",
                     "question": q["question"]})
    n = len(qs)
    print(f"Hit@1 {h1}/{n} ({h1 / n:.0%}) · Hit@{args.top_k}(모델별) {h5}/{n} ({h5 / n:.0%}) · "
          f"Hit@LLM(섞은 뒤 앞 {ctx}개) {hl}/{n} ({hl / n:.0%}) · MRR@LLM {mrr / n:.3f}")
    print("유형별 Hit@LLM: " + " · ".join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(by_cat.items())))
    lost = [r for r in rows if r["rank_per_model"] and not r["rank_llm"]]
    if lost:
        print("모델별 top-k엔 있었는데 섞은 뒤 LLM 입력에서 빠진 문항:")
        for r in lost:
            print(f"  {r['question_id']} (모델별 {r['rank_per_model']}위) {r['question'][:45]}")
    miss = [r for r in rows if not r["rank_per_model"]]
    if miss:
        print("놓친 문항:")
        for r in miss:
            print(f"  {r['question_id']} (정답 p{r['gold_pages']}, LLM 1위 {r['top1']}) {r['question'][:45]}")
    out = ROOT / f"reports/retrieval_eval_{args.tag}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"→ {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
