from pathlib import Path
from pptx import Presentation
from pptx.util import Inches
from pptx.oxml import parse_xml
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from PIL import Image
import json,tempfile,sys,subprocess as sp
p=Path(__file__).resolve().parent
sys.path.insert(0,str(p));import render_deck
checks=[]
def ck(name,v):
 checks.append(bool(v))
 if not v:print('failed',name)
with tempfile.TemporaryDirectory() as w:
 w=Path(w);src=Presentation();src.save(w/'template.pptx');slide=src.slides.add_slide(src.slide_layouts[1]);slide.shapes.title.text='Optical calibration';body=slide.placeholders[1].text_frame;para=body.paragraphs[0]
 def formula(text):return parse_xml(f'<a14:m xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main" xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:oMath><m:r><m:t>{text}</m:t></m:r></m:oMath></a14:m>')
 para.add_run().text='Given ';para._p.append(formula('x=2'));para.add_run().text=', obtain ';para._p.append(formula('y=6'));para.add_run().text=' in the lab.';body.add_paragraph().text='End of measurement.';slide.notes_slide.notes_text_frame.text='Retain raw optical counts.';src.save(w/'source.pptx')
 (w/'plan.json').write_text(json.dumps({'slides':[{'role':'methods','source_slide':1,'speaker_notes':'Calibrate first.','sources':[{'id':'S','locator':'slide 1'}]}]}))
 def cli(script,*args):return sp.run([sys.executable,'-B',str(p/script),*args],cwd=w,capture_output=True,text=True)
 a=cli('adapt_deck.py','--source-deck','source.pptx','--template','template.pptx','--output','out.pptx','--plan','plan.json','--speaker-notes','notes.json');ck('adapt',a.returncode==0)
 with ZipFile(w/'out.pptx')as z:
  parts={n:z.read(n) for n in z.namelist()};root=ET.fromstring(parts['ppt/slides/slide1.xml']);branches=root.findall('.//{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent')
  def extract(branch):
   def walk(node):
    if node.tag.endswith('}AlternateContent'):
     yield from walk(node.find('{http://schemas.openxmlformats.org/markup-compatibility/2006}'+branch));return
    if node.tag.endswith('}t') and node.text:yield node.text
    for child in node:yield from walk(child)
   return list(walk(root))
  for branch in ['Choice','Fallback']:
   ck('formula order '+branch,len(branches)==2 and extract(branch)[-6:]==['Given ','x=2',', obtain ','y=6',' in the lab.','End of measurement.'])
  ck('source notes','Retain raw optical counts.' in str(parts.get('ppt/notesSlides/notesSlide1.xml')))
 for name,extra,issue in [('original',None,None),('stray','ppt/theme/theme99.xml','template_theme_changed'),('master','ppt/slideMasters/slideMaster99.xml','template_master_changed')]:
  with ZipFile(w/'audit.pptx','w') as z:
   for n,v in parts.items():z.writestr(n,v)
   if extra:z.writestr(extra,parts['ppt/theme/theme1.xml'])
  cli('validate_deck.py','--pptx','audit.pptx','--template','template.pptx','--output','check.json');report=json.load(open(w/'check.json'));issues={b['type']for b in report['blocking_issues']};ck(name,issue in issues if issue else not {'template_theme_changed','template_master_changed'}&issues)
 previews=w/'shots';previews.mkdir()
 for i in range(1,13):Image.new('RGB',(5,5),(i,0,0)).save(previews/f'page-{i}.png')
 try:files=render_deck.normalize_preview_names(previews);ck('page order',[Image.open(f).getpixel((0,0))[0] for f in files]==list(range(1,13)))
 except OSError:ck('page order',False)
 (previews/'untouched.txt').write_text('keep');(w/'old.pdf').write_bytes(b'not a fresh render')
 import os
 env=dict(os.environ,PATH=str(w));sp.run([sys.executable,'-B',str(p/'render_deck.py'),'--backend','office','--pptx','out.pptx','--pdf','old.pdf','--png-dir','shots','--manifest','manifest.json'],cwd=w,capture_output=True,env=env)
 ck('non-destructive',(previews/'untouched.txt').is_file());ck('no stale pdf',(w/'manifest.json').is_file() and json.load(open(w/'manifest.json'))['pdf'] is None)
print(sum(checks),len(checks));sys.exit(not all(checks))
