"""Saved-pool replay only: no clients, retrieval, generation, or server imports."""
import copy
import ast
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import types
from itertools import chain

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.menu_selection import prefer_menu

FIXTURES = json.loads((ROOT / "tests/st04_saved.json").read_text(encoding="utf-8"))


class MenuSelectionTests(unittest.TestCase):
    def run_case(self, f, question=None):
        return prefer_menu(question or f['question'], f['final'], f['pool'], f['models'], f['protected_id'])

    def test_saved_failure_is_repaired(self):
        f = FIXTURES[0]
        result, changes = self.run_case(f)
        self.assertEqual(len(result), 5)
        self.assertEqual(len(changes), 1)
        added = next(h for h in result if h['chunk_id'] == changes[0]['added_id'])
        self.assertIn('[MP Tray (MP 용지함)] > [Paper Size (용지 크기)]', added['content'])
        self.assertIn(f['protected_id'], [h['chunk_id'] for h in result])

    def test_saved_success_is_unchanged(self):
        result, changes = self.run_case(FIXTURES[1])
        self.assertEqual(result, FIXTURES[1]['final'])
        self.assertEqual(changes, [])

    def test_other_tray_does_not_select_mp_only_path(self):
        f = copy.deepcopy(FIXTURES[0])
        for h in f['pool']:
            h['content'] = '\n'.join(line for line in h['content'].splitlines()
                                     if '메뉴 경로:' not in line or '[MP Tray' in line)
        result, changes = self.run_case(f, 'DCP-T830DW에서 용지함 1의 용지 크기 설정 메뉴 경로는?')
        self.assertEqual(changes, [])

    def test_priority_is_not_paper_size(self):
        result, changes = self.run_case(FIXTURES[0], 'DCP-T830DW에서 인쇄 용지함우선순위 설정 메뉴 경로는?')
        self.assertEqual(changes, [])

    def test_paper_check_is_not_paper_size(self):
        result, changes = self.run_case(FIXTURES[0], 'DCP-T830DW에서 용지 확인 설정 메뉴 경로는?')
        self.assertEqual(changes, [])

    def test_wrong_model(self):
        f = copy.deepcopy(FIXTURES[0]); f['models'] = ['MFC-T930DW']
        self.assertEqual(self.run_case(f)[1], [])

    def test_explicit_row_model_is_checked(self):
        f = copy.deepcopy(FIXTURES[0])
        for h in f['pool']:
            if h.get('chunk_type') == 'menu_row':
                h['content'] = h['content'].replace('적용 모델: DCP-T830DW/DCP-T835DW', '적용 모델: MFC-T930DW')
        self.assertEqual(self.run_case(f)[1], [])

    def test_unique_other_requested_evidence_is_preserved(self):
        f = copy.deepcopy(FIXTURES[0])
        for h, word in zip(f['final'][:-1], ['팩스수신', '스캔해상도', '복사배율', '메모리용량']):
            h['content'] += '\n' + word + '에 대한 유일한 설명'
        q = f['question'] + ' 팩스수신, 스캔해상도, 복사배율, 메모리용량도 알려줘.'
        result, changes = self.run_case(f, q)
        self.assertEqual(result, f['final'])
        self.assertEqual(changes, [])

    def test_renamed_ids_and_pages(self):
        f = copy.deepcopy(FIXTURES[0]); mapping = {}
        for h in f['pool'] + f['final']:
            mapping.setdefault(h['chunk_id'], 'arbitrary-' + str(len(mapping)))
            h['chunk_id'] = mapping[h['chunk_id']]; h['source_pdf_page'] = 999
        f['protected_id'] = f['final'][-1]['chunk_id']
        self.assertEqual(len(self.run_case(f)[1]), 1)

    def test_unqualified_question_does_not_force_a_path(self):
        self.assertEqual(self.run_case(FIXTURES[0], 'DCP-T830DW 용지 크기 설정은?')[1], [])

    def test_no_candidate_means_no_injection(self):
        f = copy.deepcopy(FIXTURES[0])
        f['pool'] = [h for h in f['pool'] if '[MP Tray (MP 용지함)] > [Paper Size (용지 크기)]' not in h['content']]
        self.assertEqual(self.run_case(f)[1], [])

    def test_pipeline_with_saved_inputs_and_no_external_calls(self):
        f = FIXTURES[0]
        table = types.ModuleType('src.table_row_slots')
        table.find_table_hits = lambda *a: [f['final'][-1]]
        table.combine_slots = lambda *a, **kw: f['final']
        table.apply_table_slots = lambda *a: f['final']
        tree = ast.parse((ROOT / 'src/pipeline.py').read_text(encoding='utf-8'))
        fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'answer_question')
        # Execute the actual orchestration function with recorded retrieval/rerank
        # and an in-memory generator; importing clients is deliberately avoided.
        ns = dict(os=types.SimpleNamespace(getenv=lambda *a: None), chain=chain,
                  CFG={'max_context_chunks':5,'default_llm':'test','llms':{'test':{}},'temperature':0},
                  answer_settings=lambda:[False,True], table_slots=lambda:'1', rerank_setting=lambda:'1', rewrite_setting=lambda:'0',
                  lookup=lambda q: None, api_pool_size=lambda: 20, DEFAULT_EVIDENCE_LINKS=None,
                  rerank_local=lambda *a: (None, 'off'),
                  POOL_SIZE=20, GENERAL_SLOTS=4, DEFAULT_GENERAL_SLOTS='4', DEFAULT_RERANK_BACKEND='api', long_question=lambda q: False, GEN_MODEL='offline', RERANK_MODEL='offline',
                  SYSTEM='', cache_settings=lambda:[], rerank_system_prompt=lambda pool:'',
                  cache=types.SimpleNamespace(key=lambda *a:'offline',get=lambda k:None,put=lambda *a:None),
                  retrieve=lambda *a,**kw:{'candidates':f['pool'],'status':'retrieved','target_models':f['models']},
                  interleave=lambda hits:f['final'], rerank_pool=lambda *a:f['pool'],
                  rerank=lambda *a:(f['final'][:-1],{},None),
                  usage=lambda *a,**kw:{},
                  generate=lambda q,hits,**kw:{'answer':'offline','abstained':False,'retrieved_chunk_ids':[h['chunk_id'] for h in hits]},
                  time=types.SimpleNamespace(perf_counter=lambda:0, monotonic=lambda:0))
        for h in f['pool']:
            h['rank'] = 1
        exec(compile(ast.Module(body=[fn],type_ignores=[]),'pipeline-offline','exec'),ns)
        with patch.dict(sys.modules, {'src.table_row_slots':table}):
            out = ns['answer_question'](f['question'], with_hits=True)
        self.assertEqual(len(out['retrieved_chunk_ids']),5)
        self.assertIn(f['protected_id'],out['retrieved_chunk_ids'])
        self.assertEqual(len(out['debug']['menu_selection']),1)


if __name__ == '__main__':
    unittest.main()
