"""Self-contained input-order and evidence-linkage regressions."""
from pathlib import Path
import sys
import tempfile
import itertools

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'scripts'))
import slr


def run():
    with tempfile.TemporaryDirectory() as d:
        data = [slr.core.make_record(d, i, '/records/' + str(i),
                {'id': 'ID' + str(i), 'title': 'Synthetic spectral analysis', 'year': 2024, 'doi': doi})
                for i, doi in enumerate([None, '10.1000/left', '10.1000/right'])]
        for order in itertools.permutations(data):
            kept, removed = slr.deduplicate(order)
            assert len(kept) == 3 and not removed
        (Path(d) / 'study.md').write_text('Synthetic spectral analysis\n\nExample', encoding='utf-8')
        assert not slr.link_materials(data, d, ['study.md'])['links']
        assert len(slr.link_materials(data[:1], d, ['study.md'])['links']) == 1
    assert slr.direction_for_outcome(['Error decreased but runtime did not change.'], ['error']) == 'decrease'
    assert slr.direction_for_outcome(['Error did not change but runtime decreased.'], ['error']) == 'no_significant_difference'
    print('PASS conflicting identities, source ownership and outcome direction')


if __name__ == '__main__':
    run()
