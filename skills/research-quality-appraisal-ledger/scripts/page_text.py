"""Local native PDF text only. Never treat a binary container as article text."""
import re


def read_pdf(path):
    try:
        try:
            import pymupdf as pdf
        except ImportError:
            import fitz as pdf
    except (ImportError, OSError):
        return '', 'unavailable', 'PDF reader unavailable; supply page-marked text'
    pages, gaps = [], []
    try:
        with pdf.open(str(path)) as doc:
            if not doc.is_pdf or doc.needs_pass:
                return '', 'unavailable', 'Invalid or locked PDF'
            for i in range(len(doc)):
                number = i + 1
                try:
                    content = doc[i].get_text('text', sort=True).strip()
                except Exception:
                    content = ''
                if not content or not any(c.isalpha() for c in content) or '\ufffd' in content:
                    gaps.append(number)
                    continue
                # Ignore embedded pseudo-page directives; only physical page order counts.
                content = re.sub(r'<!--\s*page:\s*\d+\s*-->', ' ', content, flags=re.I)
                pages.append(f'<!-- page: {number} -->\n{content}\n')
    except Exception:
        return '', 'unavailable', 'Cannot open PDF; supply page-marked text'
    if not pages:
        return '', 'requires_ocr', 'No usable native PDF text; request transcription and review'
    if gaps:
        return ''.join(pages), 'partial_native', 'Native text missing or unreadable on PDF pages: ' + ', '.join(map(str, gaps))
    return ''.join(pages), 'native_pdf', ''
