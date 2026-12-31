"""Materialize the exact example text files into a fresh output directory."""
from pathlib import Path
import json,sys

def unpack(root,dest):
    entries=json.loads((root/'reference-results.json').read_text(encoding='utf-8'))
    dest.mkdir(parents=True,exist_ok=False)
    for rel,text in entries.items():
        path=dest/rel
        if dest.resolve() not in path.resolve().parents:
            raise ValueError('invalid fixture path')
        path.parent.mkdir(parents=True,exist_ok=True)
        with path.open('x',encoding='utf-8',newline='')as f:f.write(text)
if __name__=='__main__':unpack(Path(__file__).resolve().parents[1],Path(sys.argv[1]))
