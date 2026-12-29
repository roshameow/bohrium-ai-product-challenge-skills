"""Second pass for sign/comparator changes invisible to unsigned token checks."""
import re
from decimal import Decimal

NUM = r'(?:\d+(?:\.\d+)?|\.\d+)'
P = re.compile(r'(?<![a-zA-Z])(?:p|P)\s*(<=|>=|[=<>≤≥＜＞＝])\s*(' + NUM + r')(?![\dEe])')
MEASURE = re.compile(r'(?<![\w.\-−+])([+−-]?)\s*(' + NUM + r')\s*(%|[a-zA-Zµμ°]+(?:/[a-zA-Zµμ]+)*)(?![a-zA-Z0-9/])', re.ASCII)
OPS = {'≤': '<=', '≥': '>=', '＜': '<', '＞': '>', '＝': '='}


def values(text):
    for m in P.finditer(text):
        yield ('p', Decimal(m[2])), OPS.get(m[1], m[1]), m
    for m in MEASURE.finditer(text):
        # A hyphen after a number is potentially a range separator. A number
        # after ± is a spread, not the primary signed estimate.
        if re.search(r'(?:\d\s*[-–—~]|±)\s*$', text[:m.start()] + m[1]):
            continue
        value = Decimal(m[2])
        if value:
            yield (m[3], value), '-' if m[1] in ('-', '−') else '+', m


def changes(items, draft):
    index = {}
    for item in items:
        if item.get('status') not in ('established_fact', 'negative_result'):
            continue
        for key, direction, _ in values(item.get('text', '')):
            index.setdefault(key, {}).setdefault(direction, []).append(item['item_id'])
    for key, actual, m in values(draft):
        options = index.get(key, {})
        if len(options) != 1 or actual in options:
            continue
        expected, ids = next(iter(options.items()))
        yield {'quote': m[0].strip(), 'expected': expected, 'observed': actual,
               'item_ids': sorted(set(ids)), 'line': 1 + draft.count('\n', 0, m.start())}
