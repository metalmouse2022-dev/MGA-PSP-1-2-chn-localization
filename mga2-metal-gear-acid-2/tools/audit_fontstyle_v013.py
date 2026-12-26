"""Final ISO audit independent of the builder's glyph packing/allocation."""
import argparse,collections,hashlib,io,json,struct,zlib
from pathlib import Path
import pycdlib
from archives import parse_dar
from audit_fontfix_v012 import independent_tokens
from font_probe import gcx_font_model
from gcx_resources import GcxResources
from text_codec import tokenize,FIXED
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'work/fontfix-v012-build';BASE_ISO=ROOT/'output/MGACID2_ULJM05047_zhCN_text_v012.iso'
BASE_SHA='af1f98477c5313f8099b794f6fd932581498b60061e6ebd1e895593ef1734f40'
PUNCT='，。！？、；：‘’“”「」『』《》〈〉【】（）…‥'
def read(iso,p):
 stream=io.BytesIO();iso.get_file_from_iso_fp(stream,iso_path=p);return stream.getvalue()
def unpack(iso,stage):
 raw=read(iso,f'/PSP_GAME/USRDIR/stage/{stage}/_zar');z=zlib.decompressobj();data=z.decompress(raw[4:])+z.flush()
 assert z.eof and not z.unused_data and not z.unconsumed_tail and len(data)==struct.unpack_from('<I',raw)[0]
 return {e.name:e.data for e in parse_dar(data).entries}
def mapping(l):return {v['index']-1:c for c,v in {**l.get('reused_original_glyphs',{}),**l['mapping']}.items()}
def native_pixels(raw):
 # Independently place16rows of8/16bits into18pixel rows at+y1. Pack exactly
 # four2bit pixels per byte, without calling unified_font_v013.
 width=len(raw)//2;stride=width//8;pixels=[0]*324;xoffset=(18-width)//2
 for y in range(16):
  bits=int.from_bytes(raw[y*stride:(y+1)*stride],'big')
  for x in range(width):pixels[(y+1)*18+x+xoffset]=3 if bits&(1<<(width-x-1)) else 0
 return bytes((pixels[k]<<6)|(pixels[k+1]<<4)|(pixels[k+2]<<2)|pixels[k+3] for k in range(0,324,4))
def run(iso_path,work,report):
 oldval=json.loads((BASE/'sample_validation.json').read_text(encoding='utf-8'));v=json.loads((work/'sample_validation.json').read_text(encoding='utf-8'));frozen={(r['file'],r['index']):r for r in oldval['slots']};lookup={(r['file'],r['index']):r for r in v['slots']}
 assert len(frozen)==len(lookup)==9421 and frozen.keys()==lookup.keys()
 font=ROOT/'reference/fonts/unifont-18.0.01/unifont-18.0.01.hex';hexmap={chr(int(a,16)):bytes.fromhex(b) for a,b in (line.split(':') for line in font.read_text(encoding='ascii').splitlines())}
 expected={c:native_pixels(raw) for c,raw in hexmap.items() if '\u3400'<=c<='\u9fff' or c in PUNCT}
 with BASE_ISO.open('rb') as fp:assert hashlib.file_digest(fp,'sha256').hexdigest()==BASE_SHA
 before=pycdlib.PyCdlib();after=pycdlib.PyCdlib();before.open(str(BASE_ISO));after.open(str(iso_path));inv=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'))
 changed=[];resources=0;untracked=0;unified=0;protected=0;tracked=0;selected_chars=set();rewritten=[];changedslots=0;nativecount=0;fixedmaps=0;stages=[];ruby=0
 try:
  for row in inv['files']:
   p=row['path'];assert before.get_record(iso_path=p).extent_location()==after.get_record(iso_path=p).extent_location()
   if read(before,p)!=read(after,p):changed.append(p)
  assert all(p.startswith('/PSP_GAME/USRDIR/stage/') and p.endswith('/_zar') for p in changed)
  for stage in sorted(p.name for p in (ROOT/'work/dar').iterdir() if p.is_dir()):
   originals=list((ROOT/'work/dar'/stage).glob('*.gcx'))+list((ROOT/'work/dar'/stage).glob('*.fcx'))
   if not originals:continue
   a,b=unpack(before,stage),unpack(after,stage);assert a.keys()==b.keys()
   targetnames={p.name for p in originals if f'work/dar/{stage}/{p.name}' in v['font_ledgers'] and p.suffix=='.gcx'}
   assert all(a[k]==b[k] for k in a if k not in targetnames),'Non-target DAR member changed'
   for path in originals:
    key=f'work/dar/{stage}/{path.name}';x,y=a[path.name],b[path.name];gx,gy=GcxResources(x),GcxResources(y);assert gx.table==gy.table and gx.procs==gy.procs
    count=len(gx.table);resources+=count
    if path.suffix=='.fcx':
     assert x==y and gcx_font_model(y,True)['count']==1020
     for i in range(count):
      if (key,i) in lookup:assert gy.resource(i).hex()==lookup[key,i]['encoded_hex']==frozen[key,i]['encoded_hex'];tracked+=1
      else:untracked+=1
     continue
    if count==0:assert x==y;continue
    fx,fy,fo=gcx_font_model(x),gcx_font_model(y),gcx_font_model(path.read_bytes());assert fy['count']<=3060;native=path.read_bytes();nativecount+=fo['count']
    assert y[fy['start']:fy['start']+fo['size']]==native[fo['start']:fo['start']+fo['size']]
    assert x[fx['block']+fx['proc']:]==y[fy['block']+fy['proc']:]
    # Every original appended cell changed in-place must be exclusively
    # referenced by the same selected character in tracked Chinese slots.
    mutations=set(j for j in range(fx['count']) if x[fx['start']+j*81:fx['start']+(j+1)*81]!=y[fy['start']+j*81:fy['start']+(j+1)*81])
    assert not any(j<fo['count'] for j in mutations)
    oldlocal=mapping(oldval['font_ledgers'][key]);newlocal=mapping(v['font_ledgers'][key]);consumers=collections.defaultdict(list);stage_selected=0
    for i in range(count):
     oldraw,newraw=gx.resource(i),gy.resource(i);ot,tail=independent_tokens(oldraw);nt,tail2=independent_tokens(newraw);assert len(ot)==len(nt) and tail==tail2
     parsed=tokenize(oldraw,oldlocal)['tokens'];assert len(parsed)==len(ot)
     if (key,i) in lookup:
      row,oldrow=lookup[key,i],frozen[key,i];assert row['translated_text']==oldrow['translated_text'] and newraw.hex()==row['encoded_hex'];q=tokenize(newraw,newlocal)
      assert not q['unknown_tokens'] and q['text']==row['translated_text'];tracked+=1
      import re
      ruby+=len(re.findall(r'<R=[^<>]*,[^<>]*>',row['translated_text']))
      if oldraw!=newraw:changedslots+=1
     else:assert oldraw==newraw;untracked+=1
     for p,q,t in zip(ot,nt,parsed):
      c=t['display'];chosen=(key,i) in lookup and len(c)==1 and ('\u3400'<=c<='\u9fff' or c in PUNCT)
      j=p['index']
      if j is not None:consumers[j].append(dict(slot=i,char=c,selected=chosen))
      if chosen:
       k=q['index'];assert k is not None and 0<=k<fy['count'];assert y[fy['start']+k*81:fy['start']+(k+1)*81]==expected[c]
       assert int.from_bytes(p['raw'],'big')&0x4000==int.from_bytes(q['raw'],'big')&0x4000
       assert len(p['raw'])==len(q['raw'])==2;unified+=1;stage_selected+=1;selected_chars.add(c)
       if c in FIXED.values():fixedmaps+=1
      else:
       assert p['raw']==q['raw'];protected+=1
       if j is not None:assert x[fx['start']+j*81:fx['start']+(j+1)*81]==y[fy['start']+j*81:fy['start']+(j+1)*81]
    for j in mutations:
     rows=consumers[j];assert rows and all(r['selected'] and r['char']==rows[0]['char'] for r in rows)
     rewritten.append(dict(stage=stage,index=j+1,char=rows[0]['char'],consumer_count=len(rows)))
    stages.append(dict(stage=stage,resources=count,font_count=fy['count'],native_prefix_preserved=fo['count'],unified_tokens=stage_selected,prior_appended_mutations=len(mutations)))
  assert resources==15044 and tracked==9421 and untracked==5623 and len(stages)==70 and len(selected_chars)==2037
 finally:before.close();after.close()
 with iso_path.open('rb') as fp:digest=hashlib.file_digest(fp,'sha256').hexdigest()
 result=dict(passed=True,iso=str(iso_path.resolve()),sha256=digest,size=iso_path.stat().st_size,baseline_sha256=BASE_SHA,files_checked=len(inv['files']),all_lbas_identical=True,changed_iso_files=changed,unchanged_iso_files=len(inv['files'])-len(changed),boot_eboot_resident_row_and_non_gcx_members_byte_identical=True,original_native_glyphs_preserved=nativecount,resources_expected=15044,resources_scanned=resources,tracked_slots_readback=tracked,untracked_slots_byte_identical=untracked,changed_slots=changedslots,byte_identical_tracked_slots=tracked-changedslots,normal_font_files=len(stages),unique_uniform_characters=len(selected_chars),independent_uniform_glyph_checks=unified,fixed_punctuation_remapped_to_local_font=fixedmaps,protected_tokens_byte_identical=protected,mutated_prior_chinese_only_cells=len(rewritten),mutated_cells_reference_proofs=rewritten,ruby_occurrences_same_family_same_original_logic=ruby,all_wording_control_flags_ascii_and_icons_preserved=True,fcx_entire_file_byte_identical=True,fcx_limit=1020,max_normal_font=max(r['font_count'] for r in stages),normal_limit=3060,font_source=str(font),font_sha256=hashlib.sha256(font.read_bytes()).hexdigest(),missing_glyphs=[],xiaodianzhen_used=False,renderer_modified=False,stages=stages,emulator_run=False,user_acceptance='pending')
 report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps({k:val for k,val in result.items() if k not in ['stages','mutated_cells_reference_proofs','changed_iso_files']},ensure_ascii=False,indent=2))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--iso',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--report',type=Path,required=True);a=p.parse_args();run(a.iso,a.work,a.report)
