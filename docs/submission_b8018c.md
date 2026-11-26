# Day-5 B8018 + C submission candidate

Base: 48b2794. B menu selection and evidence links are combined with C commits
3f39780 and 5910bc3. Both B cache identity and C answer_settings/abstain debug
are retained. Day-5 compare tool and fixed datasets are included unchanged.

Runtime: run_candidate.py, 127.0.0.1:8019. Existing 8004 chunks are verified
by SHA256 and the existing brother_5th_candidate_8004 Chroma collection is used.
ANSWER_CONFIRMED_FIRST=0, ABSTAIN_SEGMENT_RULE=1, ANSWER_CACHE=0.
RETRIEVAL_TABLE_SLOTS=1, RETRIEVAL_RERANK=1, RETRIEVAL_SIBLING_K=3,
RETRIEVAL_REWRITE=0; Downloads/links_8004.jsonl enables evidence links.
Generation/reranking: gpt-6-luna; embedding: text-embedding-3-small.
Credentials are loaded from the existing 5th candidate environment, never copied.

run_full_eval.py invokes evaluation/compare_runs.py with --a-from
reports/compare_d5_base.jsonl, all 126 fixed questions, --runs 2, --workers 4,
--tag d5_b8018c_full. No baseline requests are sent. Output:
reports/compare_d5_b8018c_full.jsonl. Service logs remain local and separate.

Validation: menu regression 12 tests; C abstain 11 + switch-off; existing abstain
guard 12 tests. All pass. No change to existing 8017/8018 processes or their logs.
