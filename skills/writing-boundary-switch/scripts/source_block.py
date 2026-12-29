#!/usr/bin/env python3
"""Resolve a named source block and optionally replace its first sentence.
Source is explicit; this helper never guesses a file or looks at conversation history.
"""
import argparse
import json
from pathlib import Path
import re

HEADER = re.compile(r'(?m)^[ \t]*(?:#{1,6}[ \t]+)?(P[0-9]+)(?:[：:][ \t]*|[ \t]*\r?\n)')


def pairs(fields):
    obj = {}
    for k, value in fields:
        if k in obj:
            raise ValueError('duplicate JSON key')
        obj[k] = value
    return obj


def extract(source, node=None):
    text = source.read_bytes().decode('utf-8')
    if node is None:
        return text
    hits = []
    if source.suffix.lower() == '.json':
        data = json.loads(text, object_pairs_hook=pairs)
        def visit(x):
            if isinstance(x, list):
                for v in x:
                    visit(v)
            if not isinstance(x, dict):
                return
            if node in x:
                value = x[node]
                if isinstance(value, str):
                    hits.append(value)
                elif isinstance(value, dict) and 'text' in value:
                    hits.append(value['text'])
            if x.get('node_id', x.get('id')) == node:
                hits.append(x.get('text'))
            for key in ('paragraphs', 'sections', 'nodes', 'document', 'blocks'):
                if key in x:
                    visit(x[key])
        visit(data)
    else:
        markers = list(HEADER.finditer(text))
        for i, match in enumerate(markers):
            if match[1] == node:
                right = markers[i+1].start() if i+1<len(markers) else len(text)
                hits.append(text[match.end():right].strip('\r\n'))
    if len(hits) != 1 or not isinstance(hits[0], str) or not hits[0].strip():
        raise ValueError('no unique nonempty block in the specified source; verify version and locator')
    return hits[0]


def splice(text, old, replacement):
    if not isinstance(old, str) or not isinstance(replacement, str) or not old.strip() or not replacement.strip() or not text.startswith(old):
        raise ValueError('empty or stale first sentence')
    # Require explicit original sentence. Do not infer a split at an English
    # abbreviation or decimal; a doubtful boundary calls for manual checking.
    if not re.search(r'[。！？!?\.][”’」』）)]*$', old) or re.search(r'[。！？!?].*[^”’」』）)]|\r|\n|\.\s+\S', old):
        raise ValueError('ambiguous first-sentence boundary')
    if old.endswith('.') and text[len(old):len(old)+1].isdigit():
        raise ValueError('decimal split')
    if re.search(r'[。！？!?].*[^”’」』）)]|\r|\n|\.\s+\S', replacement) or not re.search(r'[。！？!?\.][”’」』）)]*$', replacement):
        raise ValueError('provide one complete replacement sentence')
    return replacement + text[len(old):]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source', type=Path, required=True)
    ap.add_argument('--node')
    ap.add_argument('--first', type=Path, help='JSON object with exact from/to strings, only for an authorized first-sentence edit')
    ap.add_argument('--out', type=Path, required=True)
    args = ap.parse_args()
    try:
        block = extract(args.source, args.node)
        if args.first:
            plan = json.loads(args.first.read_bytes(), object_pairs_hook=pairs)
            block = splice(block, plan['from'], plan['to'])
        with args.out.open('xb') as dst:
            dst.write(block.encode('utf-8'))
    except (KeyError, ValueError, TypeError, OSError) as exc:
        ap.error(str(exc))


if __name__ == '__main__':
    main()
