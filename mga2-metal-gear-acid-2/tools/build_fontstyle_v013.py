"""Unify translated normal-GCX Han/punctuation without changing rendering logic.

All native game glyphs are preserved. Append-only except capacity-bound init
and st0801demo: reuse former Chinese-only appended cells for the SAME character
after checking ALL resource consumers. Original English/icons and FCX untouched.
"""
import argparse,collections,copy,hashlib,io,json,struct
from pathlib import Path
import pycdlib
from archives import decode_zar,encode_zar,parse_dar,rebuild_resized
from font_probe import gcx_font_model,local_code,sha
from gcx_resources import GcxResources
from text_codec import tokenize
from make_sample import save_json
from unified_font_v013 import selected,unified_glyph,FONT
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'work/fontfix-v012-build'
ISO=ROOT/'output/MGACID2_ULJM05047_zhCN_text_v012.iso'
BASE_SHA='af1f98477c5313f8099b794f6fd932581498b60061e6ebd1e895593ef1734f40'
REUSE_STAGES={'init','st0801demo'}

def oldmap(ledger):
 return {v['index']-1:c for c,v in {**ledger.get('reused_original_glyphs',{}),**ledger['mapping']}.items()}

def transform(data,native,ledger,rows,stage):
 g=GcxResources(data);f=gcx_font_model(data);nf=gcx_font_model(native);lookup={r['index']:r for r in rows}
 assert data[f['start']:f['start']+nf['size']]==native[nf['start']:nf['start']+nf['size']],'Native glyph prefix already changed'
 local=oldmap(ledger);parsed={};targets={};uses=collections.defaultdict(list)
 for i in range(len(g.table)):
  p=tokenize(g.resource(i),local);parsed[i]=p
  if i in lookup:assert p['unknown_tokens']==0 and p['text']==lookup[i]['translated_text'],(stage,i,'baseline reading')
  for t in p['tokens']:
   target=i in lookup and selected(t['display'])
   if target:assert len(bytes.fromhex(t['raw_hex']))==2;targets[(i,t['offset'])]=t['display']
   j=t.get('local_glyph_index')
   if j is not None:
    assert 0<=j<f['count'];uses[j].append(dict(slot=i,offset=t['offset'],char=t['display'],target=target))
 chars=sorted(set(targets.values()));glyphs={c:unified_glyph(c) for c in chars}
 allocation={};reused=[];nextidx=f['count']
 known={**ledger.get('reused_original_glyphs',{}),**ledger['mapping']}
 if nextidx+len(chars)>3060 or stage in REUSE_STAGES:
  # Byte-budget-bound stages require in-place edits to prior Chinese additions. Native
  # glyphs and any cell with an untracked/non-target consumer are immutable.
  assert stage in REUSE_STAGES,'Unexpected capacity case: investigate before mutating'
  for c in chars:
   spec=known.get(c);j=spec['index']-1 if spec else -1
   if j>=nf['count'] and j not in allocation.values() and uses[j] and all(u['target'] and u['char']==c for u in uses[j]):
    allocation[c]=j;reused.append(dict(char=c,index=j+1,old_sha256=sha(data[f['start']+j*81:f['start']+(j+1)*81]),new_sha256=sha(glyphs[c]),consumers=uses[j]))
 for c in chars:
  if c not in allocation:allocation[c]=nextidx;nextidx+=1
 assert nextidx<=3060,(stage,nextidx,'capacity exceeded; no truncation allowed')
 assert len(set(allocation.values()))==len(allocation)
 body=bytearray(data[f['start']:f['start']+f['size']])+bytearray((nextidx-f['count'])*81)
 for c,j in allocation.items():body[j*81:(j+1)*81]=glyphs[c]
 patches=[];changed_tokens=0
 for i,p in parsed.items():
  raw=g.resource(i);new=bytearray(raw)
  for t in p['tokens']:
   c=targets.get((i,t['offset']))
   if c is not None:
    code=int.from_bytes(local_code(allocation[c]+1),'big')|(int(t['code'],16)&0x4000)
    new[t['offset']:t['offset']+2]=code.to_bytes(2,'big');changed_tokens+=1
  if bytes(new)!=raw:patches.append(dict(index=i,expected_hex=raw.hex(),replacement_hex=bytes(new).hex()))
 patched=g.rebuild(patches);delta=len(body)-f['size'];output=bytearray(patched[:f['start']])+body+patched[f['start']+f['size']:]
 struct.pack_into('<I',output,f['start']-4,len(body));struct.pack_into('<I',output,f['block'],f['proc']+delta);output=bytes(output)
 newledger=copy.deepcopy(ledger)
 for c,j in allocation.items():
  newledger.setdefault('reused_original_glyphs',{}).pop(c,None)
  newledger['mapping'][c]=dict(index=j+1,code=local_code(j+1).hex(),sha256=sha(glyphs[c]),family='GNU Unifont18.0.01 default',native_size=16,cell_size=18,pad=[1,1])
 newledger.update(font=str(FONT),font_sha256=sha(FONT.read_bytes()),font_glyph_count=nextidx,unified_native_size=16,unified_cell_size=18,original_native_count=nf['count'],v013_appended_glyphs=nextidx-f['count'],v013_rewritten_chinese_only_cells=len(reused))
 final=GcxResources(output);ff=gcx_font_model(output);assert final.table==g.table and final.procs==g.procs
 assert output[ff['block']+ff['proc']:]==data[f['block']+f['proc']:]
 assert output[ff['start']:ff['start']+nf['size']]==native[nf['start']:nf['start']+nf['size']]
 newlocal=oldmap(newledger);selected_tokens=0;protected_tokens=0;changed_indices={x['index'] for x in patches}
 for i,p in parsed.items():
  raw=final.resource(i);q=tokenize(raw,newlocal);assert len(q['tokens'])==len(p['tokens']) and p['trailing_hex']==q['trailing_hex']
  if i in lookup:assert q['text']==lookup[i]['translated_text'] and not q['unknown_tokens']
  if i not in changed_indices:assert raw==g.resource(i)
  for a,b in zip(p['tokens'],q['tokens']):
   c=targets.get((i,a['offset']))
   if c is not None:
    j=b['local_glyph_index'];assert j==allocation[c] and output[ff['start']+j*81:ff['start']+(j+1)*81]==glyphs[c];assert a['flag4000']==b['flag4000'];selected_tokens+=1
   else:
    assert a['raw_hex']==b['raw_hex'];protected_tokens+=1
    j=a.get('local_glyph_index')
    if j is not None:assert output[ff['start']+j*81:ff['start']+(j+1)*81]==data[f['start']+j*81:f['start']+(j+1)*81]
 return output,newledger,patches,dict(stage=stage,all_resources_scanned=len(g.table),translated_slots=len(rows),changed_slots=len(patches),unified_characters=len(chars),unified_tokens=selected_tokens,protected_tokens=protected_tokens,native_font_count=nf['count'],old_font_count=f['count'],new_font_count=nextidx,appended=nextidx-f['count'],rewritten_prior_chinese_only_cells=len(reused),native_game_glyphs_unchanged=True,other_resource_slots_and_control_tokens_unchanged=True,procedure_payload_unchanged=True,uniform_characters=''.join(chars),reused_cell_evidence=reused)

def build(out):
 assert not out.exists(),'Refuse overwrite'
 with ISO.open('rb') as fp:assert hashlib.file_digest(fp,'sha256').hexdigest()==BASE_SHA
 prior=json.loads((BASE/'sample_validation.json').read_text(encoding='utf-8'));current=copy.deepcopy(prior);current['authorized_revisions']=[]
 manifest=json.loads((BASE/'iso_manifest_fitted.json').read_text(encoding='utf-8'))
 for spec in manifest['replacements'].values():spec['path']=str((BASE/spec['path']).resolve())
 grouped=collections.defaultdict(list)
 for row in current['slots']:
  if row['file'].endswith('.gcx'):grouped[row['file']].append(row)
 # Every actual character is checked before creating any output; no fallback.
 actual=sorted({c for rs in grouped.values() for r in rs for c in r['translated_text'] if selected(c)});missing=[]
 for c in actual:
  try:unified_glyph(c)
  except ValueError as exc:missing.append(dict(char=c,error=str(exc)))
 assert not missing,missing
 out.mkdir(parents=True)
 for p in (BASE/'gcx').rglob('*'):
  if p.is_file():dest=out/'gcx'/p.relative_to(BASE/'gcx');dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(p.read_bytes())
 iso=pycdlib.PyCdlib();iso.open(str(ISO));reports=[]
 try:
  for key,rows in sorted(grouped.items()):
   stage=Path(key).parent.name;name=Path(key).name;path=f'/PSP_GAME/USRDIR/stage/{stage}/_zar';stream=io.BytesIO();iso.get_file_from_iso_fp(stream,iso_path=path)
   dar=decode_zar(stream.getvalue());members={e.name:e.data for e in parse_dar(dar).entries};old=members[name]
   assert old==(BASE/'gcx'/stage/name).read_bytes()
   new,ledger,patches,report=transform(old,(ROOT/key).read_bytes(),prior['font_ledgers'][key],rows,stage)
   current['font_ledgers'][key]=ledger;byindex={r['index']:r for r in rows}
   for patch in patches:
    r=byindex[patch['index']];assert r['encoded_hex']==patch['expected_hex']
    current['authorized_revisions'].append(dict(file=key,index=r['index'],before_encoded_hex=r['encoded_hex'],after_encoded_hex=patch['replacement_hex'],expected_zh=r['translated_text'],zh=r['translated_text'],reason='v013 glyph-only unification; all wording/style flags unchanged'))
    r.update(encoded_hex=patch['replacement_hex'],font_revision='v013 Unifont16 native in18cell')
   (out/'gcx'/stage/name).write_bytes(new)
   newdar,_=rebuild_resized(dar,{name:new});newmembers={e.name:e.data for e in parse_dar(newdar).entries};assert members.keys()==newmembers.keys() and all(members[k]==newmembers[k] for k in members if k!=name)
   packed=encode_zar(newdar);assert decode_zar(packed)==newdar
   dest=out/'zar'/stage/'_zar';dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(packed);manifest['replacements'][path]=dict(path=str(dest.resolve()),new_size=len(packed),max_size=len(packed))
   record=next(r for r in current['files'] if r['path']==key);record.update(output_sha256=sha(new),new_size=len(new),font_style_changed_slots=len(patches),original_native_glyphs_identical=True,prior_appended_glyphs_identical=report['rewritten_prior_chinese_only_cells']==0)
   # Clear a stale inherited promise: init's former appended Chinese pixels
   # are deliberately changed, while every native original remains intact.
   record['old_glyphs_identical']=report['rewritten_prior_chinese_only_cells']==0
   reports.append(report)
 finally:iso.close()
 current['baseline']=dict(iso=str(ISO),sha256=BASE_SHA,prior_work=str(BASE),acceptance='v012 runtime pending; retain all prior images')
 current['summary'].update(font_style_changed_slots=len(current['authorized_revisions']),prior_slots_preserved=len(current['slots'])-len(current['authorized_revisions']),prior_visible_text_preserved=len(current['slots']),new_remaining_text_slots=0,all_original_native_glyphs_identical=True,all_non_target_text_and_glyphs_identical=True)
 current['archives']=[dict(path=k,patched_file=v['path'],size=v['new_size']) for k,v in manifest['replacements'].items()]
 audit=dict(font=str(FONT),font_sha256=sha(FONT.read_bytes()),native_grid=[16,16],game_cell=[18,18],offset=[1,1],renderer_modified=False,ruby='Original BOOT9BF04 half-size sampling retained; same font as body',xiaodianzhen_used=False,missing_glyphs=missing,actual_unique_characters=len(actual),normal_files=len(reports),normal_translated_slots=sum(len(v) for v in grouped.values()),fcx_byte_identical=True,stages=reports,emulator_run=False,user_acceptance='pending')
 current['font_style_integrity']=audit
 save_json(out/'sample_validation.json',current);save_json(out/'iso_manifest.json',manifest);save_json(out/'fontstyle-audit.json',audit)
 print(json.dumps(dict(files=len(reports),slots=audit['normal_translated_slots'],changed_slots=len(current['authorized_revisions']),unique_characters=len(actual),new_cells=sum(r['appended'] for r in reports),rewritten_prior_chinese_only_cells=sum(r['rewritten_prior_chinese_only_cells'] for r in reports),max_font=max(r['new_font_count'] for r in reports),missing=missing),ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();build(a.output.resolve())
