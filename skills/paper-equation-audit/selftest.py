"""Run real-domain regression cases and verify the packaged assertion count."""
import json
from pathlib import Path
import subprocess
import sys

scripts = Path(__file__).resolve().parent / 'scripts'
sys.dont_write_bytecode = True
sys.path.insert(0, str(scripts))
import eqcore as e
import eq_algebra as algebra

if __name__ == '__main__':
    pol = e.load_policy()
    for expr, env in [(r'\cos^{0.5}(3)', {}), (r'\sqrt[-3]{0}', {}),
                      ('x_{i+1}^2', {'x': 3, 'i': 1}), ('x_1', {'x': 3}),
                      ('x^2', {'x': 1e200}), ('x', {'x': float('nan')})]:
        try:
            e.evaluate_ast(e.parse_latex(expr, pol), env, pol)
        except ValueError:
            continue
        raise AssertionError(expr)
    row = algebra._check_one_substitution('example', e.parse_latex('y=x_{i+1}', pol),
                                           {'x': 3, 'i': 1, 'y': 3}, {}, pol)
    assert 'unresolved_subscript' in row['reason']
    assert e.evaluate_ast(e.parse_latex('x_1^2', pol), {'x_1': 7, 'x': 3}, pol) == 49
    data = json.loads(subprocess.check_output([sys.executable, '-B', str(scripts/'self_test.py')]))
    assert data['status'] == 'PASS' and data['passed'] == data['checks'] > 0 and not data['failed']
    print('PASS real-domain probes and', data['passed'], 'packaged checks')
