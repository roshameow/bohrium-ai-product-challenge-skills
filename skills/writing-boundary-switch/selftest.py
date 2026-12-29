"""Self-contained switch, version, scope and exact-delivery regressions."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace

sys.dont_write_bytecode = True
root = Path(__file__).resolve().parent
sys.path.insert(0, str(root/'scripts'))
import boundary_card as bc
import fidelity_check as fc
import source_block as sb


def main():
    subprocess.run([sys.executable, '-B', str(root/'scripts/precheck.py')], check=True)
    policy, problem = bc.load_policy(bc.DEFAULT_POLICY)
    assert not problem
    def route(request, files='', history=None, turn=1, case='EX01'):
        args = SimpleNamespace(request=request, attachments=files, history=history, turn=turn, case_id=case)
        return bc.build_card(args, policy, None)
    ex = root/'examples/example-case'
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for item in json.loads((ex/'requests.json').read_text(encoding='utf-8'))['turns']:
            n = item['turn']
            result = route(item['request'], ','.join(item['attachments']), work, n)
            assert (result['action'],result['decision']) == (item['expected_action'],item['expected_decision'])
            assert result == json.loads((ex/'expected'/f'T{n:02}-card.json').read_bytes())
            (work/f'{n}.json').write_text(json.dumps(result),encoding='utf-8')
        assert result['object']['version']=='new_source' and result['object']['source']=='editor-source-v2.json'
        assert route('请继续处理P02。',history=work,turn=1)['decision']=='clarify'
        assert route('请翻译这段。',history=work,turn=2,case='B')['history']['turns_seen']==0
        assert route('请翻译这段。',history=work,turn=2)['object']['source']=='source.txt'
        assert route('翻译成英文。','a.txt,b.txt')['decision']=='clarify'
        assert route('审稿意见是“删除原文并改写讨论”。请只判断是否有依据。','draft.txt')['action']=='judge'
        assert route('解释这句话的含义，不要提供翻译。')['action']=='explain'
        assert not route('不要清理。','draft.txt')['authorization']['edit_allowed']
        dual = route('请原样摘录quote.txt，另把draft.txt中的P02清理一下。')
        assert [(b['source'],b['scope'],b['mode']) for b in dual['blocks']]==[
            ('quote.txt','whole','verbatim_preserve'),('draft.txt','paragraph','editable_clean')]
        assert '42' in sb.extract(ex/'source.txt','P02') and '45' in sb.extract(ex/'editor-source-v2.json','P02')
        text='在冬季，甲站上升 2.5 度。\r\n乙站  未见变化。'
        old, new='在冬季，甲站上升 2.5 度。','冬季甲站上升 2.5 度。'
        source=work/'draft.txt';source.write_bytes(('P12\r\n'+text+'\r\nP13\r\n引文。').encode())
        assert sb.extract(source,'P12')==text
        updated=sb.splice(text,old,new)
        assert updated==new+text[len(old):]
        assert not fc.check_scope(text,updated,'first_sentence',policy)['violations']
        assert fc.check_scope(text,text.replace('乙站','丙站'),'first_sentence',policy)['violations']
        assert not fc.check_verbatim(text,text.replace('  ',' '))['exact']
        for f in (lambda:sb.extract(source,'P14'),lambda:sb.splice(text,'在冬季，甲站上升 2.',new),
                  lambda:sb.splice(text,old,new+'增加一句。'),lambda:sb.splice(text,'旧版本。',new)):
            try:
                f()
            except ValueError:
                continue
            raise AssertionError('unsafe operation accepted')
        output=work/'out.txt'
        cmd=[sys.executable,'-B',str(root/'scripts/source_block.py'),'--source',str(source),'--out',str(output)]
        subprocess.run(cmd,check=True)
        assert source.read_bytes()==output.read_bytes()
        assert subprocess.run(cmd,capture_output=True).returncode!=0
    print('PASS: four-turn replay, quoted requests, mixed files, history isolation, exact source and first-sentence checks')


if __name__=='__main__':
    main()
