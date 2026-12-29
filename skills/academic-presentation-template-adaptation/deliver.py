#!/usr/bin/env python3
"""Run the editable-deck workflow in a new directory; never reuse old renders."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from case_pipeline import read_json, write_json, sha256, compose_result

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('case','template','plan','output'):
        parser.add_argument('--'+name, type=Path, required=True)
    parser.add_argument('--source-deck', type=Path)
    parser.add_argument('--source', type=Path, action='append', default=[], help='Supporting file, repeat as needed')
    parser.add_argument('--slides', type=int, help='Required count from the brief')
    parser.add_argument('--backend', choices=('auto','office','keynote','wasm'), default='auto')
    parser.add_argument('--font-file', action='append', type=Path, default=[])
    parser.add_argument('--draft', type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    case = read_json(args.case, {})
    if not isinstance(case,dict) or not (case.get('case_id') or case.get('id')):
        parser.error('Pass the original JSON case with its identifier.')
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):parser.error('Use a fresh output directory; previous work is not overwritten.')
    case_id = case.get('case_id') or case.get('id')
    steps=[]
    def step(script, *argv, acceptable=(0,)):
        cmd = [sys.executable,'-B',str(ROOT/script),*map(str,argv)]
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=165)
        steps.append({'tool': script, 'code':run.returncode, 'summary':run.stdout[-800:], 'diagnostic':run.stderr[-800:]})
        if script!='case_pipeline.py':write_json(out/'steps.json',steps)
        if run.returncode not in acceptable:raise ValueError(f'{script} failed: see steps.json')
    def save_partial(reason):
        result,audit = compose_result(case,'partial',{'limitations':[reason], 'summary':reason,
                      'presentation':'presentation.pptx' if (out/'presentation.pptx').is_file() else None})
        write_json(out/'result.json',result);write_json(out/'contract-status.json',audit)
    save_partial('Not yet verified: deck adaptation in progress.')
    try:
        plan = read_json(args.plan, {})
        rows = plan.get('slides',[]) if isinstance(plan,dict) else []
        if not rows or not isinstance(rows,list): raise ValueError('No slides in plan')
        if args.slides is not None and len(rows)!=args.slides:raise ValueError('Slide count disagrees with the brief')
        for row in rows:
            n=row.get('source_slide')
            if n is not None and (not args.source_deck or type(n) is not int or n<1):
                raise ValueError('A source slide requires the real starting deck and a positive index')
        inputs=[('target_template',args.template)]
        if args.source_deck: inputs.append(('starting_deck',args.source_deck))
        inputs.extend(('supporting_source',f) for f in args.source)
        if len({f.resolve() for _,f in inputs})!=len(inputs):raise ValueError('Inputs must be distinct')
        if len({f.name for _,f in inputs})!=len(inputs):raise ValueError('Ambiguous source filenames; disambiguate before mapping')
        files=[{'relative_path':f.name,'selected_role':role,'bytes':f.stat().st_size,'sha256':sha256(f)} for role,f in inputs]
        write_json(out/'source-index.json',{'case_id':case_id,'files':files})
        shutil.copyfile(args.plan,out/'slide-plan.json')
        src=['--source-deck',args.source_deck] if args.source_deck else []
        template=['--template',args.template,*src]
        deck=out/'presentation.pptx'; pdf=out/'presentation.pdf'; previews=out/'previews'
        ledger=['--evidence-map',out/'evidence-map.json','--speaker-notes',out/'speaker-notes.json',
                '--preservation-ledger',out/'content-preservation-ledger.json']
        step('inspect_template.py',args.template,*src,'--output',out/'deck-inventory.json')
        step('adapt_deck.py',*template,'--plan',out/'slide-plan.json','--output',deck,*ledger,
             '--change-log',out/'change-log.json','--run-report',out/'run-report.json',acceptable=(0,2))
        if not deck.is_file():raise ValueError('Compiler did not create an editable presentation')
        view=['--pptx',deck,'--pdf',pdf,'--png-dir',previews]
        fonts=[v for path in args.font_file for v in ('--font-file',path)]
        step('render_deck.py',*view,'--manifest',out/'render-manifest.json','--contact-sheet',out/'contact-sheet.png',
             '--backend',args.backend,*fonts,acceptable=(0,2))
        step('validate_deck.py',*view,*template,*ledger,'--output',out/'validation-report.json',acceptable=(0,2))
        if any(sha256(f)!=rec['sha256'] for (_,f),rec in zip(inputs,files)):raise ValueError('Source changed during compilation')
        draft=['--draft',args.draft] if args.draft else []
        step('case_pipeline.py','finalize','--case',args.case,'--output',out,*draft,acceptable=(0,2))
        print(steps[-1]['summary'].strip());return steps[-1]['code']
    except (ValueError,OSError,subprocess.TimeoutExpired,TypeError,AttributeError) as exc:
        save_partial(str(exc));print(exc,file=sys.stderr);return 2


if __name__=='__main__':raise SystemExit(main())
