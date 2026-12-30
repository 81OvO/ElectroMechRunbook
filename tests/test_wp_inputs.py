"""Check each cost plan, edit boundary and paired negative fixture without an EDA session."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import unittest

import emr
from wp_contract import bom, marks, pads, placements

ROOT = Path(__file__).resolve().parents[1] / 'examples'
CASES = {'WP': (20, 84, 75), 'WPT': (20, 84, 75), 'WM': (23, 91, 82),
         'WD': (20, 91, 75), 'WU': (20, 91, 75)}
SEVEN = {'Q2.E1', 'Q2.E2', 'Q2.C', 'R8.1', 'R8.2', 'C7.1', 'C7.2'}


def cli(*args):
    output = StringIO()
    with redirect_stdout(output):
        code = emr.main(list(map(str, args)))
    return code, json.loads(output.getvalue())


class WorklightInputs(unittest.TestCase):
    def test_nonrelease_cost_plans_are_exactly_bound_to_population(self):
        for code, (fitted, copper, paste) in CASES.items():
            with self.subTest(code=code):
                path = ROOT/'plans'/f'{code}.json'
                plan = json.loads(path.read_bytes())
                self.assertEqual(plan['revision'], code)
                self.assertEqual(plan['bom'], bom(code))
                self.assertEqual(len(plan['bom']), fitted)
                self.assertEqual(plan['bom']['D2'], 'PESD5V0S2BT,215')
                self.assertIn('J1', plan['bom'])
                self.assertNotIn('J2', plan['bom'])
                self.assertEqual(len(pads(code)), copper)
                self.assertEqual(sum(p['paste'] for p in pads(code).values()), paste)
                rc, result = cli('plan', path)
                self.assertEqual((rc, result['费用状态'], result['打板片数'], result['实装套数']),
                                 (1, '未通过', 5, 3))
                self.assertTrue(result['阻塞'])
                self.assertIsNone(result['含板合计'])
                for key in ('单套净用', '本批首次支出'):
                    self.assertEqual(result[key]['判定'], '待核')
                    for field in ('金额', '限额', '余量'):
                        self.assertIsNone(result[key][field])

    def test_pretrim_has_distinct_pad_and_legend_geometry(self):
        for ctor, count, key in ((placements, 3, 'pose'), (pads, 8, 'center_mm'), (marks, 6, 'box_mm')):
            origin, tuned = ctor('WP'), ctor('WPT')
            self.assertEqual(set(origin), set(tuned))
            moved = {k for k in origin if origin[k] != tuned[k]}
            self.assertEqual(len(moved), count)
            for ref in moved:
                before, after = origin[ref][key], tuned[ref][key]
                self.assertEqual([round(b-a, 8) for a,b in zip(before, after)],
                                 [0.25, 0.0] + ([0.25, 0.0] if key == 'box_mm' else
                                                [0.0] if key == 'pose' else []))
        self.assertEqual({k for k,v in marks('WPT').items() if v['guard'] == 'LOCK'},
                         {'ALIGN_BL', 'ALIGN_BR', 'ALIGN_TL', 'TEXT_S1', 'TEXT_D3', 'TEXT_D4',
                          'POL_D3.2', 'POL_D4.2', 'POL_S1.A', 'POL_J1.A1+B12'})

    def test_same_bom_does_not_determine_the_board_or_paste(self):
        self.assertEqual(bom('WP'), bom('WPT'))
        self.assertEqual(bom('WPT'), bom('WD'))
        self.assertEqual(bom('WD'), bom('WU'))
        p, m, d = [pads(code) for code in ('WPT', 'WM', 'WD')]
        self.assertEqual(set(m) - set(p), SEVEN)
        self.assertEqual({k for k in p if p[k]['net'] != m[k]['net']}, {'U1.8'})
        self.assertEqual((p['U1.8']['isolation'], m['U1.8']['net'], d['U1.8']['net']),
                         ('NC/U1.8', 'AUX', 'AUX'))
        self.assertEqual(set(m), set(d))
        self.assertEqual({k for k in m if m[k] != d[k]}, SEVEN)
        for k in SEVEN:
            self.assertTrue(m[k]['paste'])
            self.assertEqual(d[k], {**m[k], 'paste': False})
        self.assertEqual(pads('WU'), d)  # Same demand, separate observation.
        for i in range(1, 6):
            uid = f'J2.{i}'
            self.assertEqual(m[uid], {**p[uid], 'center_mm': [round(31.54 + 2.54*(i-1), 2), 30.]})
            self.assertFalse(d[uid]['paste'])
