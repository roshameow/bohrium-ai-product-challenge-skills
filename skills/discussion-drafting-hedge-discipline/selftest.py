"""Offline examples: an unrelated negative cannot support the current claim."""
from pathlib import Path
import json
import sys

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
import draft_check


def test():
    policy = json.loads((ROOT / 'resources/hedge-policy.json').read_text(encoding='utf-8'))
    original = ['西区云量无显著变化', '东区降水量未见显著变化']
    ledger = {'items': [dict(status='negative_result', numbers=[], item_id=f'N{i}', text=t, locator=f'note:{i}') for i,t in enumerate(original)]}
    for draft, expected in [('西区云量无显著变化。东区降水量未见显著变化。', 1),
                            ('西区云量显著增加。东区降水量未见显著变化。', .5),
                            ('西区云量显著增加，东区降水量也显著增加。设备未更换。', 0)]:
        r = draft_check.check(draft, ledger, policy, 'synthetic', [0, 700])
        assert r['coverage']['roles']['negative_result_parity'] == expected
        for row in r['coverage']['roles']['negative_result']['covered']:
            assert row['local_check'].get('quote', '') in draft
    from numeric_direction import changes
    items = [dict(item_id='E', status='established_fact', text='偏差 −0.21 mg/L，p < 0.05')]
    assert not list(changes(items, '偏差 -0.21 mg/L，p < 0.05'))
    diff = list(changes(items, '偏差 0.21 mg/L，p > 0.05'))
    assert len(diff) == 2 and all(x['item_ids'] == ['E'] for x in diff)
    print('PASS independent null-result coverage and sign checks')


if __name__ == '__main__':
    test()
