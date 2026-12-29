"""Run the packaged regressions and a real optional scan when available."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

root=Path(__file__).resolve().parent

def run():
    subprocess.run([sys.executable,'-B',str(root/'tests/self_test.py')],check=True)
    try:
        import pymupdf as fitz
    except ImportError:
        print('Scan check skipped: PyMuPDF not installed')
        return
    with tempfile.TemporaryDirectory() as temp:
        d=Path(temp)
        with fitz.open() as doc, fitz.open() as image:
            sheet=image.new_page(width=440,height=250)
            for i,line in enumerate(['Reference control','Sample number 7824','Calibration readings']):
                sheet.insert_text((30,50+i*60),line,fontsize=25)
            page=doc.new_page(width=440,height=250)
            page.insert_image(page.rect,stream=sheet.get_pixmap(matrix=fitz.Matrix(2,2)).tobytes('png'))
            doc.save(d/'scan.pdf')
        case=d/'case.json';case.write_text(json.dumps({'case_id':'scan-check','documents':['scan.pdf']}))
        subprocess.run([sys.executable,'-B',str(root/'scripts/extract.py'),'run','--case',str(case),'--out',str(d/'out')],check=True,cwd=d)
        evidence=json.loads((d/'out/extraction.json').read_text(encoding='utf-8'))
        item=evidence['documents'][0];assert not item['units'] and item['abstentions']
        preview=item['page_witnesses'][0];assert preview['page']==1
        if not shutil.which('tesseract'):
            assert preview['status']=='ocr_unavailable'
        elif preview['status']=='ocr_unverified':
            assert '7824' in [w['text'] for w in preview['words']]
            assert preview['require_visual_review']
        else:
            print('OCR not verified:',preview['status'])
        print('Scan status:',preview['status'])

if __name__=='__main__':
    run()
