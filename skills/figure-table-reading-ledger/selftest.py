"""Offline result and source identity regressions including generated pixels."""
from pathlib import Path
import json
import sys
import tempfile
import io
import contextlib
import subprocess

sys.dont_write_bytecode=True
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'scripts'))
import figure_scan as fs
import assemble_result as ar
import result_check as rc
import self_test as fixtures


def main():
    with tempfile.TemporaryDirectory() as w:
        w=Path(w)
        fx=fixtures.build_fixture(w)
        src=fx['input'];work=w/'work';work.mkdir()
        readings=work/'readings.json';path=w/'report.json'
        def build(data):
            readings.write_text(json.dumps(data),encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                return ar.assemble(src/'case.json',src,work,readings,path,w/'notes.md')
        rd=fixtures.good_readings(fx)
        report=build(rd)
        assert report['status']=='answered'
        report['claims'][0]['paragraph_id']='absent-section'
        path.write_text(json.dumps(report),encoding='utf-8')
        assert not next(x for x in rc.check(path,src/'case.json',src,work)['checks'] if x['id']=='A11_quotes_verified')['ok']
        path.unlink()
        rd['objects']['T01-P003']['rows']=[['HIP','999','99']]
        report=build(rd)
        assert report['status']=='partial'
        assert next(x for x in report['result']['objects'] if x['object_id']=='T01-P003')['rows'][-1][1]=='74.9 ± 3.1'
        report=build(fixtures.good_readings(fx))
        assert report['status']=='answered'
        (src/'readings.csv').write_text('label,value\n"Site, west",0.0040\n',encoding='utf-8')
        updated=build({})
        assert updated['status']!='answered' and list(work.glob('previous-*.json'))
        probe=fs.build_index(src,src/'case.json')
        assert 'readings.csv' in [x['path'] for x in probe['files']]
        csv_root=w/'csv';csv_root.mkdir();(csv_root/'case.json').write_text('{}')
        (csv_root/'T1.csv').write_bytes((src/'readings.csv').read_bytes())
        assert fs.build_index(csv_root)['tables'][0]['rows']==[['Site, west','0.0040']]
        for thickness in range(4):
            def pixel(x,y):
                on=(90-thickness<=y<90 or 16<=x<=41 and 35<=y<90 or 81<=x<=111 and 61<=y<90 or 28<=x<=29 and 21<=y<40)
                return (40,40,40) if on else (255,255,255)
            chart=w/'chart.png'
            fixtures.write_png(chart,150,100,pixel)
            bars=fs.detect_bars(fs.load_png(chart),[0,0,150,100],90,90,0,10,80)
            assert [(r['value'],r['width_px']) for r in bars['bars']]==[(55,26),(29,31)]
    subprocess.run([sys.executable,'-B',str(root/'tests/run_tests.py')],check=True)
    print('PASS: changed input, mislocated quote, conflicting table, CSV and exported PNG axis thicknesses')


if __name__=='__main__':
    main()
