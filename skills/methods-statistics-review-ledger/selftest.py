"""Paired numeric checks plus the full bundled regression suite."""
from pathlib import Path
import sys
import subprocess

scripts = Path(__file__).resolve().parent / 'scripts'
sys.path.insert(0, str(scripts))
sys.dont_write_bytecode = True
import numeric_audit as audit

if __name__ == '__main__':
    cases = [('t(38)=−2.310, p=.026','consistent'), ('t(38)=-2.310, p=.350','conflict'),
             ('t(38)=-2.310, p=2.6E-2','consistent'), ('t(38)=2.310, p<.001','conflict'),
             ('t(38)=2.310, p<.05','consistent'), ('t(38)=2.310, p≥.05','conflict'),
             ('t(38)=2.310, p=0.026abc',None), ('t(38)=2.310. Other p=.99',None),
             ('one-sided t(38)=2.310, p=.013','unverifiable'), ('t(38)=2.31, p<.026','conflict'),
             ('t(38)=2.31, p<.0264','unverifiable')]
    for text, expected in cases:
        rows = audit.check_t(text)
        assert [r['status'] for r in rows] == ([] if expected is None else [expected]), (text, rows)
    test = subprocess.run([sys.executable, '-B', str(scripts/'self_test.py')], capture_output=True, text=True, check=True)
    assert 'self_test: PASS' in test.stdout, test.stdout[-600:]
    print('PASS', len(cases), 'additional checks;', test.stdout.splitlines()[-1])
