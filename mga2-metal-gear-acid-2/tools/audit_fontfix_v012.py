"""Final ISO audit with an independent token/address calculation for FCX glyphs."""
import hashlib,io,json,struct,zlib
from pathlib import Path
import pycdlib
from archives import parse_dar
from font_probe import gcx_font_model
from gcx_resources import GcxResources
from text_codec import tokenize
ROOT=Path(__file__).resolve().parents[1];KEY='work/dar/init/res_rsrc.fcx'
def read(iso,p):
 s=io.BytesIO();iso.get_file_from_iso_fp(s,iso_path=p);return s.getvalue()
def members(iso,stage):
 p=read(iso,f'/PSP_GAME/USRDIR/stage/{stage}/_zar');z=zlib.decompressobj();d=z.decompress(p[4:])+z.flush();assert z.eof and not z.unused_data and len(d)==int.from_bytes(p[:4],'little')
 return {e.name:e.data for e in parse_dar(d).entries}
def independent_tokens(raw):
 # Literal reproduction of the BOOT token reader and signed division in
 # glyph resolver. It does not call the project codec or relocation helper.
 pos=0;out=[]
 while pos<len(raw):
  start=pos;a=raw[pos];pos+=1
  if a==31 or a>=128:
   b=raw[pos];pos+=1;c=(0x8000|(b+127)) if a==31 else a*256+b
  else:c=0x8000|a
  code=c&0xbfff;idx=None
  if 0x8c00<=code<=0x8fff or 0x9400<=code<=0x97ff or 0x9c00<=code<=0x9fff:
   bank=int((code-0x8400)/1024);within=code-bank*1024-0x8401;within-=int(within/256);idx=within+{2:0,4:1020,6:2040}[bank]
  out.append(dict(start=start,end=pos,raw=raw[start:pos],index=idx))
  if a==0:break
 return out,raw[pos:]
def run():
 base=ROOT/'output/MGACID2_ULJM05047_zhCN_text_v011r2.iso';new=ROOT/'output/MGACID2_ULJM05047_zhCN_text_v012.iso'
 with base.open('rb') as f:basehash=hashlib.file_digest(f,'sha256').hexdigest()
 assert basehash=='3ac52ce7471331ebb7e07e82aae67b6bb32c2da226457cf4760eb30f9c1274a8'
 before=pycdlib.PyCdlib();after=pycdlib.PyCdlib();before.open(str(base));after.open(str(new));validation=json.loads((ROOT/'work/fontfix-v012-build/sample_validation.json').read_text(encoding='utf-8'));oldval=json.loads((ROOT/'work/text-v011-build-r3/sample_validation.json').read_text(encoding='utf-8'));inv=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'));cache={};compared=0;changed=[];preserved=0
 try:
  a,b=members(before,'init'),members(after,'init');assert a.keys()==b.keys() and all(a[k]==b[k] for k in a if k!='res_rsrc.fcx')
  x,y=a['res_rsrc.fcx'],b['res_rsrc.fcx'];gx,gy=GcxResources(x),GcxResources(y);fx,fy=gcx_font_model(x,True),gcx_font_model(y,True);assert gx.table==gy.table and gx.procs==gy.procs and fy['count']==1020
  assert x[fx['block']+fx['proc']:]==y[fy['block']+fy['proc']:]
  used=set();destinations=set();changed_slots=[];old_crossed=set();fixed_positions=0
  for i in range(2200):
   oldraw,newraw=gx.resource(i),gy.resource(i);ot,tail=independent_tokens(oldraw);nt,tail2=independent_tokens(newraw);assert len(ot)==len(nt) and tail==tail2
   if oldraw!=newraw:changed_slots.append(i)
   for p,q in zip(ot,nt):
    if p['index'] is None:assert p['raw']==q['raw'];continue
    oi,ni=p['index'],q['index'];assert ni is not None and 0<=ni<1020;used.add(oi);compared+=1
    assert x[fx['start']+oi*25:fx['start']+(oi+1)*25]==y[fy['start']+ni*25:fy['start']+(ni+1)*25]
    if oi<1020:assert oi==ni and p['raw']==q['raw']
    else:old_crossed.add(oi);destinations.add(ni);fixed_positions+=1
  assert not destinations&used and len(old_crossed)==114 and len(changed_slots)==131
  for i in range(1020):
   if i not in destinations:assert x[fx['start']+i*25:fx['start']+(i+1)*25]==y[fy['start']+i*25:fy['start']+(i+1)*25]
  revisions={(r['file'],r['index']):r for r in validation['authorized_revisions']};oldlookup={(r['file'],r['index']):r for r in oldval['slots']}
  for row in validation['slots']:
   p=Path(row['file']);stage=p.parent.name
   if stage not in cache:cache[stage]=members(after,stage)
   resource=GcxResources(cache[stage][p.name]).resource(row['index']);assert resource.hex()==row['encoded_hex'];old=oldlookup[(row['file'],row['index'])];assert old['translated_text']==row['translated_text']
   if (row['file'],row['index']) in revisions:
    rev=revisions[(row['file'],row['index'])];assert old['encoded_hex']==rev['before_encoded_hex'] and row['encoded_hex']==rev['after_encoded_hex'] and old['translated_text']==rev['zh']==rev['expected_zh']
   else:assert row['encoded_hex']==old['encoded_hex'];preserved+=1
   l=validation['font_ledgers'][row['file']];m={**l.get('reused_original_glyphs',{}),**l['mapping']};parsed=tokenize(resource,{v['index']-1:c for c,v in m.items()});assert not parsed['unknown_tokens'] and parsed['text']==row['translated_text']
  for row in inv['files']:
   p=row['path'];assert before.get_record(iso_path=p).extent_location()==after.get_record(iso_path=p).extent_location()
   if read(before,p)!=read(after,p):changed.append(p)
  assert changed==['/PSP_GAME/USRDIR/stage/init/_zar']
 finally:before.close();after.close()
 assert len(validation['slots'])==9421 and preserved==9290 and compared==12096
 source=json.loads((ROOT/'work/cards-source.json').read_text(encoding='utf-8'))['glyph_map'];oldmapping={**oldval['font_ledgers'][KEY].get('reused_original_glyphs',{}),**oldval['font_ledgers'][KEY]['mapping']};newmapping={**validation['font_ledgers'][KEY].get('reused_original_glyphs',{}),**validation['font_ledgers'][KEY]['mapping']};matches=[]
 for c,wrong in [('觉','自'),('听','己'),('玩','疲'),('播','救')]:
  old=oldmapping[c];idx=old['index']-1;fold=idx%1020;assert source[str(fold)]==wrong
  matches.append(dict(char=c,old_index=old['index'],old_code=old['code'],folded_original_char=wrong,folded_index=fold+1,new_index=newmapping[c]['index'],new_code=newmapping[c]['code']))
 report=dict(passed=True,baseline_sha256_unchanged=basehash,fcx_slots_expected=2200,fcx_slots_scanned=2200,skipped=0,failed=0,independent_used_glyph_bitmap_checks=compared,affected_characters=114,changed_slots=131,changed_glyph_tokens=fixed_positions,postfix_and_resource_table_identical=True,all_visible_text_unchanged=True,all_referenced_glyph_bitmaps_preserved=True,first_segment_occupied_cells_never_overwritten=True,all_references_below1020=True,new_fcx_font_count=1020,tracked_slots_readback=9421,prior_slots_byte_identical=preserved,reviewed_glyph_only_revisions=131,all_other_71_resource_files_preserved_by_byte_identity=True,iso_files_checked=462,changed_iso_files=changed,unchanged_iso_files=461,all_lbas_identical=True,boot_and_eboot_byte_identical=True,screenshot_matches=matches,observed_failure='In supplied screenshots, cross-segment FCX codes select the first-segment glyph at index modulo1020; exact pointer-initialization site not established.',fix='Keep wording and used glyph pixels; relocate114 referenced high glyphs to audited unused cells below1020. No executable patch.',emulator_run=False,user_acceptance='pending')
 (ROOT/'reports/fontfix-v012-final-audit.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':run()
