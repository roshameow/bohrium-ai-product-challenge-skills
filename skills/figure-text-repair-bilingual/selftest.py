"""Run the packaged regression suite from an arbitrary working directory."""
import json
import subprocess
import sys
from pathlib import Path


if __name__ == '__main__':
    root = Path(__file__).resolve().parent
    data = subprocess.check_output([sys.executable, '-B', str(root / 'scripts/self_test.py'), str(root)])
    result = json.loads(data)
    if not result.get('clear') or result['failed'] or result['passed'] != result['total']:
        raise SystemExit('Check the report from scripts/self_test.py; not all checks passed')
    print('PASS label regression suite', result['passed'])
