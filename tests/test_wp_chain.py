"""Integration checks at the CLI boundary. No dependency on engineering work folders."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest

import emr

EX = Path(__file__).resolve().parents[1] / 'examples'
PARENTS = dict(WP=None, WPT='WP', WM='WPT', WD='WM', WU='WM')
DNP = {'Q2', 'R8', 'C7'}
SEVEN = {'Q2.E1', 'Q2.E2', 'Q2.C', 'R8.1', 'R8.2', 'C7.1', 'C7.2'}


def call(*args):
    output = StringIO()
    with redirect_stdout(output):
        code = emr.main(list(map(str, args)))
    return code, json.loads(output.getvalue())


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check(plan, revision):
    return call('check', EX/f'plans/{plan}.json', '--project', EX/revision/'native/project/project.eprj3')


class OriginalReceipts(unittest.TestCase):
    def test_parent_snapshots_and_two_closed_sessions(self):
        for case, parent in PARENTS.items():
            with self.subTest(case=case):
                here = EX/case
                src = here/'native'
                spec = json.loads((here/'inspect.json').read_bytes())
                proof = json.loads((src/'proof.json').read_bytes())
                self.assertEqual((spec['revision'], proof['case'], proof['parent']), (case, case, parent))
                self.assertIs(proof['release'], False)
                self.assertNotIn('synthetic', proof['version'])
                self.assertFalse(proof.get('synthetic'))
                self.assertEqual(spec['proof_sha256'], digest(src/'proof.json'))
                files = {p.relative_to(src).as_posix(): digest(p) for p in src.rglob('*') if p.is_file()}
                files.pop('proof.json')
                self.assertEqual(files, proof['files'])
                project = {k[8:]:v for k,v in files.items() if k.startswith('project/')}
                self.assertEqual(project,proof['reopen']['input_project'])
                self.assertEqual(proof['parent_project'], None if parent is None else
                                 json.loads((EX/parent/'native/proof.json').read_bytes())['reopen']['project'])
                sessions = []
                for step, path in (('save','evidence/save.json'), ('reopen','readback.json')):
                    row = proof[step]
                    raw = json.loads((src/path).read_bytes())
                    sessions.append(raw['project'])
                    self.assertEqual(row['project'], project)
                    self.assertIs(row['closed'], True)
                    self.assertEqual((row['exit'],row['version']),(0, proof['version']))
                    for key in ('drc','schDrc','pcbStrict','schStrict','ratlines'):
                        self.assertEqual(row[key], raw[key])
                    self.assertEqual(len(raw['files']), 7 if step=='reopen' else 0)
                self.assertNotEqual(*sessions)

    def test_price_block_and_board_verdict_are_separate(self):
        boards = {}
        for case in PARENTS:
            with self.subTest(case=case):
                rc, report = check(case,case)
                self.assertEqual((rc, report['费用状态']), (1, '未通过'))
                self.assertIsNone(report['含板合计'])
                result = boards[case] = report['板图对账']
                self.assertIs(result['release'], False)
                self.assertEqual((result['计划版次'],result['版次']), (case,case))
                self.assertEqual(result['证据SHA256'], digest(EX/case/'native/proof.json'))
                self.assertEqual(result['判定'], '不符' if case=='WU' else '通过', result['问题'])
                self.assertEqual(len(result['坐标']), 21 if case in ('WP','WPT') else 24)
                self.assertEqual(len(result['实装']), 23 if case=='WM' else 20)
                self.assertEqual(set(result['排除']), {'J2'} | (DNP if case in ('WD','WU') else set()))
                self.assertEqual(set(result['派装']), set(result['实装']))
                self.assertEqual(len(result['混装']['J1机贴盘']),12)
                self.assertEqual(len(result['混装']['J1手焊槽']),4)
                self.assertEqual(len(result['混装']['J2裸盘']),5)
                if case=='WU':
                    self.assertEqual({e['pad'] for e in result['issues'] if e['code']=='WP_PASTE'},SEVEN)
        for key in ('实装','派装','坐标'):
            self.assertEqual(boards['WU'][key],boards['WD'][key])
        self.assertEqual(set(boards['WM']['实装'])-set(boards['WD']['实装']),DNP)

    def test_identical_bom_is_not_a_revision_match(self):
        for a,b in [('WP','WPT'),('WPT','WP'),('WU','WD'),('WD','WU'),('WD','WPT')]:
            with self.subTest(plan=a, project=b):
                plans = [json.loads((EX/f'plans/{k}.json').read_bytes()) for k in (a,b)]
                self.assertEqual(plans[0]['bom'],plans[1]['bom'])
                rc, report = check(a,b)
                board=report['板图对账']
                self.assertEqual((rc,board['判定'],board['计划版次'],board['版次']),(1,'不符',a,b))
                self.assertIn('费用计划版次与所选原生工程版次不符',board['问题'])

    def test_same_bom_mixed_archive_rejected_without_changing_evidence(self):
        with TemporaryDirectory() as temp:
            anchor = Path(temp)/'WD'
            src = EX/'WD/native'
            shutil.copytree(src,anchor/'native')
            zip_path = anchor/'native/gerber.zip'
            original = digest(zip_path)
            shutil.copyfile(EX/'WU/native/gerber.zip',zip_path)
            self.assertNotEqual(digest(zip_path),original)
            rc, report = call('check', EX/'plans/WD.json','--project',anchor/'native/project/project.eprj3')
            self.assertEqual((rc,report['板图对账']['判定']), (1,'不符'))
            self.assertTrue(report['板图对账']['问题'])
            self.assertEqual(digest(anchor/'native/proof.json'),digest(src/'proof.json'))
            self.assertEqual(digest(src/'gerber.zip'),original)


class FullChain(unittest.TestCase):
    def test_compare_from_fresh_physical_reports(self):
        for a,b in [('WPT','WM'),('WM','WD')]:
            with self.subTest(parent=a, next=b):
                code, pair = call('compare',EX/a/'inspect.json',EX/b/'inspect.json','--full')
                # The paired boards remain comparable despite the same four
                # measured locator-mask deficits on each of them.
                self.assertEqual((code,pair.get('relation'),pair.get('comparable')),(1,'direct',True),
                                 str(pair.get('issues',pair.get('原因')))[:500])
                self.assertFalse(pair['release'])
                self.assertEqual(pair['status'], 'fail')
                self.assertEqual(len(pair['issues']), 10)
                for code, stage in zip((a,b),('before','after')):
                    reading = pair[stage]
                    self.assertTrue(reading['complete'])
                    self.assertEqual(reading['status'], 'fail')
                    self.assertEqual(sorted(f['code'] for f in reading['issues']),
                                     ['WP_J1_PROCESS'] + ['WP_MASK_RADIAL']*4)
                    windows = [f for f in reading['issues'] if f['code']=='WP_MASK_RADIAL']
                    self.assertEqual({(f['uid'],f['face']) for f in windows},
                                     {(n,side) for n in ('J1.NP1','J1.NP2') for side in ('T','B')})
                    for window in windows:
                        self.assertEqual(window['rule_mm'],.04)
                        self.assertLess(window['margin_mm'],0)
                        self.assertAlmostEqual(window['actual_mm'], .039987946478, places=10)
                    self.assertEqual(reading['proof_sha256'], digest(EX/code/'native/proof.json'))
                    receipt = reading['stages']['intake']
                    self.assertEqual(receipt['assembly_evidence']['对账判定'], '通过')
                    self.assertEqual(receipt['summary']['layers'],2)
                    self.assertEqual(receipt['summary']['ratlines'],0)
                    self.assertEqual(receipt['summary']['save_ratlines'],0)
                    self.assertEqual(receipt['placement']['contacts'],['J2'])
                    for phase in ('save','reopen'):
                        self.assertEqual(receipt['pcb_detail_counts'][phase]['items'],0)
                    metal = reading['stages']['metal']
                    assembly = reading['stages']['assembly']
                    self.assertEqual(assembly['archive_sha256'],metal['binding']['archive_sha256'])
                    self.assertEqual(assembly['archive_sha256'],digest(EX/code/'native/gerber.zip'))
                    self.assertEqual(set(metal['terminals']),set(assembly['worklight']['pads']))
                    self.assertEqual(len(metal['terminals']),84 if code=='WPT' else 91)
                    self.assertTrue(all(v['complete'] for v in metal['terminals'].values()))
                    for key in ('opens','shorts','near_overlaps','exact_overlaps'):
                        self.assertEqual(metal['summary'][key],0)
                    for key in ('silk_mask_windows','silk_paste_windows','paste_bottom_windows'):
                        self.assertEqual(assembly['summary'][key],0)
                    self.assertEqual(assembly['summary']['paste_top_windows'],82 if code=='WM' else 75)
                physical = pair['changes']['manufacturing']
                self.assertEqual(set(physical['paste_added']), SEVEN if b=='WM' else set())
                self.assertEqual(set(physical['paste_removed']), SEVEN if b=='WD' else set())
                if b=='WD':
                    self.assertTrue(physical['drills']['same'] and physical['same_track_geometry'])
                    for layer, metrics in physical['layers'].items():
                        if layer!='paste_T':
                            self.assertTrue(metrics['same_area_shape'] and metrics['same_operations'])
