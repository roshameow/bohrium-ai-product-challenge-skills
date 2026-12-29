"""Run an isolated long-table regression without touching the supplied examples."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

scripts = Path(__file__).resolve().parent / 'scripts'


def main():
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder/'materials').mkdir()
        fields = {'record_id':'primary_key', 'paper':'context', 'sample_id':'context', 'condition':'context',
                  'analyte':'substance', 'value':'value', 'unit':'unit'}
        spec = {'case_id':'environment-example', 'output_contract':{'case_id':'string','cleaned_table':'array','status':'string'},
                'row_identity':['record_id'], 'context_fields':['paper','sample_id','condition'], 'metric_units':{'nitrate':'mg/L'},
                'data_dictionary':{name:{'type':'number' if name == 'value' else 'text','role':role} for name,role in fields.items()},
                'files':['materials/data.csv']}
        (folder/'case.json').write_text(json.dumps(spec), encoding='utf-8')
        (folder/'materials/data.csv').write_text('''record_id,paper,sample_id,condition,analyte,value,unit
A,P1,S1,-5C,nitrate,1500,µg/L
B,P1,S1,5C,nitrate,9,mg/L
C,P1,S1,5C,nitrate,7,mg/L
D,P1,S2,4C,nitrate,1.5,mg/L
E,P1,S2,4C,nitrate,1500,mg/m³
F,P1,,,nitrate,1,mg/L
G,P1,,,nitrate,1,mg/L
''', encoding='utf-8')
        subprocess.run([sys.executable, '-B', str(scripts/'lit_clean.py'), 'prepare', '--input', tmp, '--output', 'out',
                        '--work', 'work'], cwd=tmp, stdout=subprocess.PIPE, check=True)
        wide = json.loads((folder/'out/cleaned_table.json').read_bytes())
        rows = json.loads((folder/'out/cleaned_records_long.json').read_bytes())
        assert len(rows) == 7 and len(wide) == 6
        assert sorted(sorted(r['_merged_from']) for r in wide) == [['A'],['B'],['C'],['D','E'],['F'],['G']]
        assert all(r['nitrate_mgL'] == 1.5 and r['_units']['nitrate_mgL'] == 'mg/L' for r in rows if r['_row_id'] in 'ADE')
        assert {r['nitrate_mgL'] for r in wide if r['_row_id'] in ('B','C')} == {7,9}
        print('PASS: 7 raw rows; 6 analysis rows; one equivalent pair and no hidden conflict')


if __name__ == '__main__':
    main()
