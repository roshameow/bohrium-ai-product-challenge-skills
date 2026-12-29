"""Exercise scope boundaries, duplicate references and article separation."""
from pathlib import Path
import json
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
import evidence_check as ec
import appraisal_ledger as al


def run():
    index = ec.build_index('<!-- page: 1 -->\n## Methods\nFirst note.\n'
                           '<!-- page: 10 -->\n## Methods\nLater note.\n## Results\nObserved values.')
    for fragment, locator, status in [
        ('First note', 'p.1 §Methods', 'verified'), ('Later note', 'p.1 §Methods', 'misplaced'),
        ('Later note', 'p.10 §Methods', 'verified'), ('First note', 'p.10', 'misplaced'),
        ('First note', 'p.7', 'misplaced'), ('Observed values', 'p.10 §Methods', 'misplaced'),
        ('First note', '§Missing', 'misplaced'), ('Imaginary quote', 'p.1', 'not_found')]:
        assert ec.check_quote(fragment, index, locator)['status'] == status
    policy, digest = al.load_policy(al.DEFAULT_POLICY)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for folder in ['a', 'b']:
            (root / folder).mkdir()
            (root / folder / 'paper.md').write_text('## Notes\nUnclassified document.\n## References\nA retrospective cohort study.', encoding='utf-8')
        (root / 'metadata.json').write_text(json.dumps({'records':[{'title':'A retrospective cohort study'}]}))
        case = {'case_id':'separation', 'documents':['a/paper.md', 'b/paper.md'],
                'materials':['a/paper.md', {'path':'metadata.json'}]}
        output = al.build(case, root / 'case.json', policy, digest)
        docs = output['result']['documents']
        assert len(docs) == 2 and len(output['result']['grades']['document_grades']) == 2
        assert all(doc['design']['profile'] == 'other' for doc in docs)
    for folder in sorted((ROOT / 'examples/example-case').glob('EX*')):
        src = folder / 'input.json'
        result = al.build(json.loads(src.read_text(encoding='utf-8')), src, policy, digest)
        expected = json.loads((folder / 'expected/appraisal.json').read_text(encoding='utf-8'))
        assert result['result']['documents'] == expected['result']['documents'], folder.name
    print('PASS scope, article isolation and example appraisals')


if __name__ == '__main__':
    run()
