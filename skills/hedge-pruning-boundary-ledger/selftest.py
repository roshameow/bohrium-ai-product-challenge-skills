"""Offline smoke and contrast tests. No writes to the package."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(root/'scripts'))
import revision_check as rc
from replay_edits import replay
from span_ledger import segment_manuscript


def main():
    policy = json.loads((root/'resources/hedge-boundary-policy.json').read_text(encoding='utf-8'))
    run = subprocess.run([sys.executable, '-B', str(root/'scripts/precheck.py')], capture_output=True, text=True, check=True)
    assert run.stdout.startswith('PASS'), run.stdout
    from span_ledger import build
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        case = work/'case.json'
        case.write_text(json.dumps({'case_id':'wind', 'materials':['original.txt','evidence.md']}))
        raw = '本研究水平有限，恳请谅解。风速或许可能影响颗粒扩散。'
        (work/'original.txt').write_text(raw, encoding='utf-8')
        for fact in ('风速影响颗粒扩散', '风速可能影响颗粒扩散', '风速或许可能影响颗粒扩散'):
            (work/'evidence.md').write_text(fact+'。', encoding='utf-8')
            ledger = build(case, policy, [])
            plan = {'locked':[], 'changes':ledger['candidate_changes']}
            assert replay(raw, plan)['result']['text'] == fact+'。'
        for fact in ('并非风速影响颗粒扩散', '风速影响颗粒扩散。\n风速可能影响颗粒扩散', ''):
            (work/'evidence.md').write_text(fact, encoding='utf-8')
            ledger = build(case, policy, [])
            assert ledger['spans'][-1]['decision']=='review'
            assert not any('风速' in c['from'] for c in ledger['candidate_changes'])
    source = '甲站升温 2 度。\r\n【锁定】只分析冬季。\r\n乙站降温 5 度。或许可能如此。'
    change = {'from':'或许可能如此。', 'to':'', 'op':'delete', 'basis':'记录只报告两站温差，末句未说明额外限制。',
              'locator':'P1.S4', 'grade':'redundant', 'function':'duplicate_weakening', 'guard':[]}
    def plan(*rows, locks=()):
        return {'locked':list(locks), 'changes':list(rows)}
    assert replay(source, plan())['result']['text'] == source
    assert replay(source, plan(change))['result']['text'] == source[:-len(change['from'])]
    rewrite = {**change, 'from':'甲站升温', 'to':'甲站温度升高', 'op':'rewrite','grade':'necessary'}
    assert replay(source, plan(change, rewrite))['result']['text'].startswith('甲站温度升高 2 度。\r\n')
    for bad in (plan(change,change), plan({**change,'start':1}), plan({**change,'from':'度。'}),
                plan({**change,'from':'冬季'}), plan({**change,'grade':'mixed'}), plan({**change,'basis':''}),
                plan(change, locks=[{'from':'或许'}]), plan({**change,'from':'不在原稿'})):
        try:
            replay(source, bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for name, data in [('original.txt', source), ('plan.json', json.dumps(plan(change)))]:
            (folder/name).write_bytes(data.encode())
        args = [sys.executable, '-B', str(root/'scripts/replay_edits.py'), '--original','original.txt', '--plan','plan.json','--out','copy.json']
        subprocess.run(args, cwd=tmp, check=True)
        assert json.loads((folder/'copy.json').read_bytes()) == replay(source, plan(change))
        assert subprocess.run(args, cwd=tmp, capture_output=True).returncode != 0
    pairs = [('甲站温度上升 3 度。乙站温度下降 5 度。','甲站温度上升 5 度。乙站温度下降 3 度。','fact_number_loss'),
             ('风速误差为 −2%。','风速误差为 2%。','fact_number_loss'),
             ('甲站湿度未见显著变化；乙站湿度出现显著变化。','甲站湿度出现显著变化；乙站湿度未见显著变化。','polarity_flip'),
             ('Output rose by 3%. Demand fell by 4%.','Output fell by 3%. Demand rose by 4%.','direction_flip'),
             ('甲站升温 2 度。乙站降温 5 度。','乙站降温 5 度。甲站升温 2 度。',None)]
    for before, after, expected in pairs:
        report = rc.Report()
        rc.check_local(segment_manuscript(before, 1), after, report)
        assert (expected in report.counts if expected else not report.counts), report.findings
    rev = {'mode':'contract','text':'原稿。','contract':{'case_id':'Y','result':{'text':'原稿。'},'evidence':[], 'changes':[],
           'status':{'code':'success'},'uncertainties':[]}, 'status':{'code':'success'}}
    assert rc.check(rev, {'case_id':'X'}, policy, 'X', [1,50])['counts']['delivery_form']
    import delivery
    for example in sorted((root/'examples/example-case').iterdir()):
        led=build(example/'input.json',policy,[])
        folder=example/'illustrative'
        final=json.loads((folder/'revised-skill.zh.json').read_bytes())
        plan=json.loads((folder/'decisions.json').read_bytes())
        rebuilt=delivery.assemble(led,final['result']['text'],plan)
        assert rebuilt==final
        rebuilt['changes'][0]['locator']='P1.S1'
        rebuilt['evidence'][0]['material_id']='materials/evidence.md:L999'
        errors={row[0] for row in delivery.audit(rebuilt,led)}
        assert {'original_mismatch','source_not_resolved'} <= errors
    print('PASS: packaged examples, literal replay, lock and offset errors, paired reversals and case identity')


if __name__ == '__main__':
    main()
