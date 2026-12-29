#!/usr/bin/env python3
"""Apply an editor's reviewed literal changes against ONE immutable manuscript.
No language model and no inferred edits. Coordinates are Unicode character offsets
in the original including CR/LF. Output is a working copy, not a submission.
"""
import argparse
import json
from pathlib import Path
import re


def locate(original, row):
    token = row.get('from')
    if not isinstance(token, str) or not token.strip():
        raise ValueError('empty original fragment')
    start = row.get('start')
    if start is None:
        start = original.find(token)
        if start < 0 or original.find(token, start + 1) >= 0:
            raise ValueError('missing or ambiguous fragment: supply original start')
    if type(start) is not int or start < 0 or not original.startswith(token, start):
        raise ValueError('stale original offset or text')
    return start, start + len(token)


def replay(original, plan):
    # Require an explicit scope decision. A caller may lock a whole paragraph
    # or a phrase; inline markers always protect the entire line, even short ones.
    if not isinstance(plan, dict) or not all(isinstance(plan.get(k), list) for k in ('locked', 'changes')):
        raise ValueError('expected locked and changes arrays')
    protected = [m.span() for m in re.finditer(
        r'^.*(?:【\s*锁定\s*】|（\s*(?:范围外|锁定)\s*）|<!--\s*(?:locked|锁定)\s*-->).*$', original, re.M | re.I)]
    for lock in plan['locked']:
        if not isinstance(lock, dict):
            raise ValueError('lock needs a literal from field')
        protected.append(locate(original, lock))
    edits = []
    for row in plan['changes']:
        if not isinstance(row, dict) or any(not isinstance(row.get(k), str) or not row[k].strip()
                                           for k in ('basis', 'locator', 'function')):
            raise ValueError('each edit needs basis, locator and function')
        a, b = locate(original, row)
        if any(a < right and left < b for left, right in protected):
            raise ValueError('edit crosses a protected range')
        op, after = row.get('op'), row.get('to')
        if op not in ('delete', 'rewrite') or not isinstance(after, str) or (op == 'delete') != (after == ''):
            raise ValueError('incompatible op and replacement')
        if row.get('grade') not in ('mixed', 'redundant', 'necessary') or (op == 'delete' and row['grade'] != 'redundant'):
            raise ValueError('only redundant fragments can be deleted; locked text cannot be edited')
        if op == 'rewrite' and (not after.strip() or after == row['from']):
            raise ValueError('empty or unchanged rewrite')
        edits.append((a, b, row))
    chunks, log, cursor = [], [], 0
    for a, b, row in sorted(edits, key=lambda x: x[0]):
        if a < cursor:
            raise ValueError('overlapping edits')
        chunks.extend((original[cursor:a], row['to']))
        log.append(dict(row, start=a, end=b))
        cursor = b
    chunks.append(original[cursor:])
    text = ''.join(chunks)
    if not text.strip():
        raise ValueError('empty manuscript')
    return {'result': {'text': text}, 'changes': log, 'protected_ranges': len(protected)}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for arg in ('original', 'plan', 'out'):
        ap.add_argument('--' + arg, type=Path, required=True)
    args = ap.parse_args()
    try:
        copy = replay(args.original.read_bytes().decode('utf-8'), json.loads(args.plan.read_text(encoding='utf-8')))
        with args.out.open('x', encoding='utf-8') as f:
            json.dump(copy, f, ensure_ascii=False, indent=2)
    except (ValueError, OSError) as e:
        ap.error(str(e))


if __name__ == '__main__':
    main()
