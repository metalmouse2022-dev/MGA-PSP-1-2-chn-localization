"""Read the built ISO and independently decode the edited PSP texture tiles."""
import hashlib,io,json,struct,zlib,collections
from pathlib import Path
import numpy as np
from PIL import Image
import pycdlib
from archives import parse_dar
from gcx_resources import GcxResources
ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'output/MGACID2_ULJM05047_zhCN_font_v013.iso'
ISO=ROOT/'output/MGACID2_ULJM05047_zhCN_title_v014.iso'
WORK=ROOT/'work/title-v014-build'
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def read(iso,path):
 b=io.BytesIO();iso.get_file_from_iso_fp(b,iso_path=path);return b.getvalue()
def dar(iso,stage):
 blob=read(iso,f'/PSP_GAME/USRDIR/stage/{stage}/_zar');z=zlib.decompressobj();raw=z.decompress(blob[4:])+z.flush()
 assert z.eof and not z.unused_data and not z.unconsumed_tail and len(raw)==struct.unpack_from('<I',blob)[0]
 return {r.name:r.data for r in parse_dar(raw).entries}
def qar(data):
 tail=struct.unpack_from('<I',data,len(data)-4)[0];count=struct.unpack_from('<I',data,tail)[0];assert count<65536
 pos=tail+4+count*8;offset=0;entries={}
 for i in range(count):
  code,size=struct.unpack_from('<II',data,tail+4+i*8);end=data.index(0,pos);name=data[pos:end].decode('ascii');pos=end+1
  assert name not in entries and offset+size<=tail;entries[name]=(offset,data[offset:offset+size]);offset=(offset+size+127)//128*128
 assert offset==tail;return entries
def image(data,index):
 count,table=struct.unpack_from('<II',data,8);assert index<count
 packed,fmt,p,c=struct.unpack_from('<4I',data,table+16*index);w=packed&4095;h=(packed>>16)&4095
 assert fmt in [4,5,0x20004,0x20005]
 bits=4 if fmt&255==4 else 8;size=w*h*bits//8
 if fmt&0x20000:
  n=struct.unpack_from('<I',data,p)[0];z=zlib.decompressobj();raw=z.decompress(data[p+4:p+4+n])+z.flush();assert z.eof and not z.unused_data and not z.unconsumed_tail
 else:raw=data[p:p+size]
 assert len(raw)==size
 pitch=w*bits//8;linear=np.zeros((h,pitch),dtype=np.uint8);cursor=0
 # Separate block reader, not the vector address formula used by the builder.
 for by in range(0,h,8):
  for bx in range(0,pitch,16):
   tile=np.frombuffer(raw[cursor:cursor+128],dtype=np.uint8).reshape(8,16);linear[by:by+8,bx:bx+16]=tile;cursor+=128
 assert cursor==size
 if bits==4:
  indices=np.empty((h,w),dtype=np.uint8);indices[:,0::2]=linear%16;indices[:,1::2]=linear//16
 else:indices=linear
 n=1<<bits;pal=np.frombuffer(data[c:c+n*4],dtype=np.uint8).reshape(n,4)
 return pal[indices]
def main():
 assert digest(BASE)=='d88ca915d4790b7acf335245dd956a2bb9aa9ead03781c349ecd57b532113805'
 inv=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'))
 patches=json.loads((WORK/'texture-patches.json').read_text(encoding='utf-8'))
 v=json.loads((ROOT/'work/fontstyle-v013-build-final/sample_validation.json').read_text(encoding='utf-8'))
 a=pycdlib.PyCdlib();b=pycdlib.PyCdlib();a.open(str(BASE));b.open(str(ISO));changed=[];images=0;protected=0;textslots=0;allslots=0
 acache={};bcache={}
 try:
  for row in inv['files']:
   p=row['path'];assert a.get_record(iso_path=p).extent_location()==b.get_record(iso_path=p).extent_location()
   if read(a,p)!=read(b,p):changed.append(p)
  assert set(changed)=={f'/PSP_GAME/USRDIR/stage/{s}/_zar' for s in ['init','title']}
  for record in patches['records']:
   stage=record['stage'];am=dar(a,stage);bm=dar(b,stage);acache[stage]=am;bcache[stage]=bm
   assert am.keys()==bm.keys() and all(am[k]==bm[k] for k in am if k!='cache.qar')
   aq=qar(am['cache.qar']);bq=qar(bm['cache.qar']);targets={p['name']:p for p in record['patches']}
   assert aq.keys()==bq.keys() and len(am['cache.qar'])==len(bm['cache.qar'])
   for name,(offset,old) in aq.items():
    newoffset,new=bq[name];assert offset==newoffset and len(old)==len(new)
    if name not in targets:assert old==new;continue
    p=targets[name];lo,hi=p['changed_byte_range'];assert old[:lo]==new[:lo] and old[hi:]==new[hi:]
    n=struct.unpack_from('<I',old,8)[0];assert n==struct.unpack_from('<I',new,8)[0]
    for i in range(n):
     x,y=image(old,i),image(new,i);images+=1
     if i!=1:assert np.array_equal(x,y);protected+=1;continue
     if name=='lay_title_0.txp':
      expected=np.array(Image.open(WORK/'previews/title-background-after.png').convert('RGBA'));assert np.array_equal(y,expected)
      allowed=np.zeros(x.shape[:2],dtype=bool);allowed[247:265,357:471]=True
      assert np.array_equal(x[~allowed],y[~allowed])
     else:
      expected=np.array(Image.open(WORK/'previews/001_256x264-zhCN.png').convert('RGBA'));assert np.array_equal(y,expected)
      allowed=np.zeros(x.shape[:2],dtype=bool)
      for x0,y0,x1,y1 in p['regions']:allowed[y0:y1,x0:x1]=True
      assert np.array_equal(x[~allowed],y[~allowed]) and np.all(y[:,:,:3]==[255,0,0])
  # Read every retained tracked string and prove complete GCX/FCX payloads equal v013.
  for row in v['files']:
   key=row['path'];stage=Path(key).parent.name;name=Path(key).name
   if stage not in acache:acache[stage]=dar(a,stage);bcache[stage]=dar(b,stage)
   assert acache[stage][name]==bcache[stage][name]
   allslots+=len(GcxResources(bcache[stage][name]).table)
  for row in v['slots']:
   stage=Path(row['file']).parent.name;name=Path(row['file']).name
   assert GcxResources(bcache[stage][name]).resource(row['index']).hex()==row['encoded_hex'];textslots+=1
  assert textslots==9421 and allslots==15044
 finally:a.close();b.close()
 result=dict(passed=True,iso=str(ISO.relative_to(ROOT)),sha256=digest(ISO),size=ISO.stat().st_size,baseline_v013_unchanged=True,iso_files_checked=len(inv['files']),changed_files=changed,other_files_byte_identical=460,all_lbas_identical=True,independent_texture_decodes=images,protected_texture_copies=protected,translated_notice_texture0_unchanged=True,notice_rgb_red_alpha_preserved=True,notice_english_and_logo_pixels_preserved=True,all_gcx_fcx_byte_identical=True,raw_resource_slots_preserved=allslots,tracked_slots_readback=textslots,no_internal_relocation=True,emulator_run=False,user_acceptance='pending')
 (ROOT/'reports/title-v014-final-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 ISO.with_suffix('.iso.sha256').write_text(f"{result['sha256']}  {ISO.name}\n",encoding='ascii')
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
