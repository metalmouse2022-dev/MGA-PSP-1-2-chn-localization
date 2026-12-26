"""Apply two native texture edits to the accepted v013 baseline, fixed layout."""
import argparse,copy,hashlib,io,json
from pathlib import Path
import pycdlib
from archives import decode_zar,encode_zar,parse_dar
from mga2_textures import qar_entries
from title_assets_v014 import title_credit,notice,sha
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'output/MGACID2_ULJM05047_zhCN_font_v013.iso'
HASH='d88ca915d4790b7acf335245dd956a2bb9aa9ead03781c349ecd57b532113805'
def build(out):
 assert not out.exists(),'Refuse overwrite'
 with BASE.open('rb') as f:assert hashlib.file_digest(f,'sha256').hexdigest()==HASH
 out.mkdir(parents=True);preview=out/'previews';preview.mkdir()
 prior=ROOT/'work/fontstyle-v013-fit-final'
 manifest=json.loads((prior/'iso_manifest_fitted.json').read_text(encoding='utf-8'))
 for spec in manifest['replacements'].values():spec['path']=str((prior/spec['path']).resolve())
 iso=pycdlib.PyCdlib();iso.open(str(BASE));records=[]
 try:
  for stage in ['init','title']:
   path=f'/PSP_GAME/USRDIR/stage/{stage}/_zar';buf=io.BytesIO();iso.get_file_from_iso_fp(buf,iso_path=path)
   olddar=decode_zar(buf.getvalue());dar=parse_dar(olddar);oldqar=next(e.data for e in dar.entries if e.name=='cache.qar');newqar=bytearray(oldqar);patches=[]
   assert oldqar==(ROOT/'work/nested'/stage/'_top/cache.qar').read_bytes()
   for name,code,offset,data in qar_entries(oldqar):
    if name=='lay_title_0.txp':
     assert sha(data).startswith('53e74f0592d1');new,meta=title_credit(data,preview)
    elif stage=='title' and name=='tobidacid_tex.txp':
     assert sha(data).startswith('1588369c0fd4');new,meta=notice(data,preview)
    else:continue
    assert len(new)==len(data);newqar[offset:offset+len(data)]=new
    patches.append(dict(name=name,offset=offset,size=len(data),before_sha256=sha(data),after_sha256=sha(new),**meta))
   newqar=bytes(newqar);assert len(oldqar)==len(newqar)
   before=list(qar_entries(oldqar));after=list(qar_entries(newqar));assert len(before)==len(after)
   targets={p['name'] for p in patches}
   for a,b in zip(before,after):
    assert a[:3]==b[:3]
    if a[0] not in targets:assert a==b
   newdar=dar.rebuild({'cache.qar':newqar});assert len(newdar)==len(olddar)
   reread=parse_dar(newdar)
   for a,b in zip(dar.entries,reread.entries):
    assert a.name==b.name and a.payload_offset==b.payload_offset and a.size==b.size
    if a.name!='cache.qar':assert a.data==b.data
   packed=encode_zar(newdar);assert decode_zar(packed)==newdar
   dest=out/'zar'/stage/'_zar';dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(packed)
   qdest=out/'qar'/stage/'cache.qar';qdest.parent.mkdir(parents=True,exist_ok=True);qdest.write_bytes(newqar)
   manifest['replacements'][path]=dict(path=str(dest.resolve()),new_size=len(packed),max_size=len(packed))
   records.append(dict(stage=stage,path=path,qar_before_sha256=sha(oldqar),qar_after_sha256=sha(newqar),patches=patches,dar_size=len(newdar),all_internal_offsets_preserved=True))
 finally:iso.close()
 report=dict(baseline=str(BASE),baseline_sha256=HASH,records=records,all_text_unchanged=True,emulator_run=False,user_acceptance='pending')
 (out/'texture-patches.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 (out/'iso_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps(dict(archives=len(records),texture_copies=sum(len(r['patches']) for r in records),unique_edited_textures=2,internal_relocation=False)))
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();build(a.output.resolve())
