"""Apply the audited FCX code/glyph relocation on the full-text v011r2 image."""
import argparse,copy,hashlib,io,json
from pathlib import Path
import pycdlib
from archives import decode_zar,encode_zar,parse_dar,rebuild_resized
from fcx_font_fix import compact_fcx
from gcx_resources import GcxResources
from text_codec import tokenize
from make_sample import save_json
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'work/text-v011-build-r3';ISO=ROOT/'output/MGACID2_ULJM05047_zhCN_text_v011r2.iso';HASH='3ac52ce7471331ebb7e07e82aae67b6bb32c2da226457cf4760eb30f9c1274a8';KEY='work/dar/init/res_rsrc.fcx'
def build(out):
 assert not out.exists(),'Refuse overwrite'
 with ISO.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==HASH
 prior=json.loads((BASE/'sample_validation.json').read_text(encoding='utf-8'));validation=copy.deepcopy(prior);manifest=json.loads((BASE/'iso_manifest_fitted.json').read_text(encoding='utf-8'))
 for spec in manifest['replacements'].values():spec['path']=str((BASE/spec['path']).resolve())
 iso=pycdlib.PyCdlib();iso.open(str(ISO));s=io.BytesIO()
 try:iso.get_file_from_iso_fp(s,iso_path='/PSP_GAME/USRDIR/stage/init/_zar')
 finally:iso.close()
 dar=decode_zar(s.getvalue());members={e.name:e.data for e in parse_dar(dar).entries};old=members['res_rsrc.fcx'];source=json.loads((ROOT/'work/cards-source.json').read_text(encoding='utf-8'))
 data,ledger,patches,audit=compact_fcx(old,prior['font_ledgers'][KEY],original_map=source['glyph_map'])
 lookup={(r['file'],r['index']):r for r in validation['slots']};mapping={**ledger.get('reused_original_glyphs',{}),**ledger['mapping']};local={v['index']-1:c for c,v in mapping.items()};g=GcxResources(data);revisions=[]
 for p in patches:
  r=lookup[(KEY,p['index'])];assert r['encoded_hex']==p['expected_hex']
  parsed=tokenize(g.resource(p['index']),local);assert parsed['unknown_tokens']==0 and parsed['text']==r['translated_text']
  revisions.append(dict(file=KEY,index=p['index'],before_encoded_hex=r['encoded_hex'],after_encoded_hex=p['replacement_hex'],expected_zh=r['translated_text'],zh=r['translated_text'],reason='FCX small-font cross-segment address wrap; glyph-only remapping, no wording change'))
  r.update(encoded_hex=p['replacement_hex'],font_revision='v012 audited first-segment relocation')
 validation['font_ledgers'][KEY]=ledger;validation['authorized_revisions']=revisions
 for record in validation['files']:
  if record['path']==KEY:record.update(output_sha256=hashlib.sha256(data).hexdigest(),new_size=len(data),font_remapped_slots=len(patches))
 validation['baseline']=dict(iso=str(ISO),sha256=HASH,prior_work=str(BASE),all_prior_visible_text_unchanged=True)
 validation['summary'].update(font_remapped_slots=len(patches),font_remapped_characters=audit['affected_cross_segment_glyphs'],new_remaining_text_slots=0,prior_slots_preserved=len(prior['slots'])-len(patches),prior_visible_text_preserved=len(prior['slots']))
 validation['fcx_fontfix']=audit
 out.mkdir(parents=True)
 for p in (BASE/'gcx').rglob('*'):
  if p.is_file():d=out/'gcx'/p.relative_to(BASE/'gcx');d.parent.mkdir(parents=True,exist_ok=True);d.write_bytes(p.read_bytes())
 (out/'gcx/init/res_rsrc.fcx').write_bytes(data)
 packed_dar,layout=rebuild_resized(dar,{'res_rsrc.fcx':data});newmembers={e.name:e.data for e in parse_dar(packed_dar).entries};assert all(v==newmembers[k] for k,v in members.items() if k!='res_rsrc.fcx')
 packed=encode_zar(packed_dar);assert decode_zar(packed)==packed_dar
 path=out/'zar/init/_zar';path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(packed);manifest['replacements']['/PSP_GAME/USRDIR/stage/init/_zar']=dict(path=str(path.resolve()),new_size=len(packed),max_size=len(packed))
 for r in validation['archives']:
  if r['path']=='/PSP_GAME/USRDIR/stage/init/_zar':r.update(patched_file=str(path.resolve()),size=len(packed))
 save_json(out/'sample_validation.json',validation);save_json(out/'iso_manifest.json',manifest);save_json(out/'fcx-font-remap.json',audit)
 print(json.dumps({k:v for k,v in audit.items() if k not in ['moves','unused_aliases_removed']},ensure_ascii=False))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();build(a.output.resolve())
