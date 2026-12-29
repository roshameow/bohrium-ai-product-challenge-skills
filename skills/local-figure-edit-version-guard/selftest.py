"""CLI smoke checks for immutable, recoverable local versions."""
from pathlib import Path
import tempfile
import json
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def run():
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        source = work / 'draft.dat'
        result = work / 'restored.dat'
        def command(op, *args):
            data = subprocess.check_output([sys.executable, '-B', str(ROOT / 'scripts/edit_guard.py'),
                                            op, '--work', tmp, *args], cwd=work)
            return json.loads(data)
        def commit():
            return command('commit', '--id', 'approved', '--file', str(source))
        def recover(reason):
            return command('rollback', '--to', 'approved', '--target', str(result), '--reason', reason)['ok']
        source.write_bytes(b'version one')
        backup = Path(commit()['entry']['backup'])
        assert commit()['entries'] == 1
        source.write_bytes(b'version two')
        assert commit()['entry'] is None and backup.read_bytes() == b'version one'
        assert not recover('') and not result.exists()
        assert recover('approved layout') and result.read_bytes() == b'version one'
        backup.write_bytes(b'corrupt')
        assert not recover('try again') and result.read_bytes() == b'version one'
    print('PASS version immutability and verified rollback')


if __name__ == '__main__':
    run()
