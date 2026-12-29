"""A synthetic, self-contained regression. No input programs are executed."""
from pathlib import Path
import json,tempfile,xml.etree.ElementTree as ET
from PIL import Image
from xrd_audit.cli import audit_package
from xrd_audit.textmetrics import canonical_display


def test():
    assert canonical_display('LiNi0.5Mn1.5O4 PDF#10-2005') == 'LiNi₀.₅Mn₁.₅O₄ PDF#10-2005'
    assert canonical_display('Co9S8') == 'Co₉S₈'
    assert canonical_display('Sample12') == 'Sample12'
    with tempfile.TemporaryDirectory() as tmp:
        src=Path(tmp)/'source';out=Path(tmp)/'out';src.mkdir()
        meta=dict(column='single',width_cm=8.3,panels={'a':{'x_range':[10,50]},'b':{'x_range':[20,40]}},
                  samples=[dict(name='Alpha',two_theta=[10,20,30,40,50],intensity=[1,1,2,1,1],peaks=[30])])
        (src/'data.json').write_text(json.dumps(meta),encoding='utf-8')
        items=['<svg xmlns="http://www.w3.org/2000/svg" width="235.275591pt" height="285pt" viewBox="0 0 235.275591 285">']
        for panel,dy in [('a',0),('b',142)]:
            items.append(f'<path stroke="black" fill="none" d="M20 {20+dy}V{110+dy}H220"/>')
            items.append(f'<g id="panel-{panel}"><text font-size="7" x="3" y="{10+dy}">({panel})</text></g>')
            items.append(f'<g id="curve-{panel}1"><path stroke="#224477" fill="none" d="M20 {80+dy} L120 {40+dy} L220 {80+dy}"/></g>')
        items.append('<g id="plabel-1-1"><text font-size="7" x="120" y="35" text-anchor="middle">39.0</text></g></svg>')
        (src/'figure.svg').write_text(''.join(items),encoding='utf-8')
        Image.new('RGB',(400,480),'white').save(src/'figure.png',dpi=(125,125))
        found={it['element'] for it in audit_package(src,out)}
        assert found=={'plabel-1-1','figure.png'},found
        trees=[ET.parse(p/'figure.svg') for p in (src,out)]
        assert [x.get('d') for x in trees[0].iter()]==[x.get('d') for x in trees[1].iter()]
        assert '30.0' in ''.join(trees[1].getroot().itertext())
        with Image.open(out/'figure.png') as im:
            assert im.info['dpi'][0]>=300 and abs(im.width/im.info['dpi'][0]*2.54-8.3)<.01
        (out/'data.json').write_bytes((src/'data.json').read_bytes())
        assert not audit_package(out,Path(tmp)/'roundtrip')
    print('PASS: formula, selective repair, path preservation, DPI and round trip')


if __name__=='__main__':
    test()
