"""Optional independent page witness. Never silently merge OCR with native quotes."""
import csv
import io
import math
import shutil
import subprocess
import time


def verify(path, doc, deadline, lang='eng'):
    pages = sorted({r.get('page') for r in doc.get('abstentions', [])
                    if r.get('kind') == 'page_without_text' and isinstance(r.get('page'), int)})
    if not pages or doc.get('encrypted'):
        return []
    rows = []
    try:
        import pymupdf
    except ImportError:
        return [{'page':p, 'status':'renderer_unavailable'} for p in pages]
    exe = shutil.which('tesseract')
    with pymupdf.open(str(path)) as pdf:
        if pdf.needs_pass or not pdf.is_pdf:
            return []
        for i, p in enumerate(pages):
            record = {'page':p, 'source_sha256':doc['sha256'], 'require_visual_review':True}
            rows.append(record)
            if i >= 6 or time.monotonic() >= deadline:
                record['status']='preview_limit'
                continue
            page = pdf[p-1]
            # Preserve independent native text if a second parser can recover it.
            words = page.get_text('words', sort=True)
            if words:
                record.update(status='alternative_text', coordinates='unrotated PDF points from top left',
                              words=[{'text':w[4], 'box':list(w[:4])} for w in words[:4000]],
                              truncated=len(words)>4000)
                continue
            if not exe:
                record['status']='ocr_unavailable'
                continue
            rect = page.rect
            if not (0 < rect.width < 20000 and 0 < rect.height < 20000):
                record['status']='unsupported_dimensions'
                continue
            scale=min(3.0, math.sqrt(5_000_000 / (rect.width * rect.height)),4096/max(rect.width,rect.height))
            bitmap=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale), colorspace=pymupdf.csGRAY, alpha=False)
            record.update(coordinates='rendered image pixels from top left; boxes are [x0,y0,x1,y1]',
                          render_size=[bitmap.width,bitmap.height],rotation=page.rotation,language=lang)
            try:
                done=subprocess.run([exe,'stdin','stdout','-l',lang,'--psm','3','tsv'],
                                    input=bitmap.tobytes('png'),capture_output=True,
                                    timeout=max(.1,min(10.,deadline-time.monotonic())))
            except subprocess.TimeoutExpired:
                record['status']='ocr_time_limit'
                continue
            if done.returncode:
                record['status']='ocr_failed'
                continue
            reader=csv.DictReader(io.StringIO(done.stdout.decode('utf-8','replace')),delimiter='\t',quoting=csv.QUOTE_NONE)
            tokens=[]
            for line in reader:
                if line.get('level')!='5' or not (line.get('text') or '').strip():
                    continue
                x,y,w,h=(int(line[f]) for f in ('left','top','width','height'))
                tokens.append(dict(text=line['text'],box=[x,y,x+w,y+h],confidence=float(line['conf']),
                                   line=[int(line[f]) for f in ('block_num','par_num','line_num')]))
                if len(tokens)>4000:break
            record.update(status='ocr_unverified' if tokens else 'no_text',words=tokens[:4000],truncated=len(tokens)>4000)
    return rows
