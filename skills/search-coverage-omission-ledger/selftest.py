"""Check identity conflicts at the public CLI, independently of fixture scores."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def check(case, expected):
    with tempfile.TemporaryDirectory() as d:
        p = Path(d)
        (p / 'case.json').write_text(json.dumps(case), encoding='utf-8')
        subprocess.run([sys.executable, '-B', str(ROOT / 'scripts/coverage_ledger.py'),
                        '--case', 'case.json', '--out', 'ledger.json', '--result', 'result.json',
                        '--markdown', 'report.md', '--json-only'], cwd=p, check=True, stdout=subprocess.DEVNULL)
        data = json.loads((p / 'ledger.json').read_text(encoding='utf-8'))
        assert data['adjudication'][0]['status'] == expected
        assert data['coverage']['matched'] == int(expected == 'matched')
        assert data['coverage']['hits_matched_to_refset'] == int(expected == 'matched')
        assert (p / 'report.md').stat().st_size


if __name__ == '__main__':
    ref = dict(ref_id='R', title='Coastal sea level changes', year=2021,
               authors=[{'family': 'Kim'}], doi='10.1000/ref', pmid='30211234')
    hit = dict(ref, hit_id='A')
    query = dict(query_id='S', source='sample', executed=True, syntax='coastal', hits=[hit])
    case = dict(case_id='synthetic', reference_sources=[dict(name='set', records=[ref])], queries=[query])
    check(case, 'matched')
    hit['doi'] = '10.1000/not-the-same'
    check(case, 'pending_recheck')
    hit.pop('doi'); hit.pop('pmid'); hit.pop('year')
    check(case, 'pending_recheck')
    hit['year'] = 2021
    check(case, 'matched')
    query['status'] = 'BLOCKED'
    check(case, 'omitted')
    print('PASS identity and permission checks')
