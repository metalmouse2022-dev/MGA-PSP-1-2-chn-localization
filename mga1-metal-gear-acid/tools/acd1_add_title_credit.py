"""Add a fixed bottom-right title credit to v006; no emulator is launched."""
from __future__ import annotations
import hashlib,io,json,shutil,struct,zlib
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
import pycdlib
from acd1_archives import decode_zar,encode_zar,parse_dar
from acd1_media_images import qar_entries,txp_images,decode_texture,unswizzle_addresses
from acd1_fonts import DEFAULT_FONTS,read_cmap
from acd1_build_iso import file_hash,inspect_growth_layout,read_file_hash,check_interval

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'output/MGACID_ULJM05001_zhCN_full_v006_relocated.iso'
BASE_SHA='d26febe195be3a97d6c82a307f0cc13230e0a4bf15facb66596ebb9aef0c02b3'
TARGET='/PSP_GAME/USRDIR/stage/title/_zar'
OUT=ROOT/'output/MGACID_ULJM05001_zhCN_full_v007_metalmouse.iso'
WORK=ROOT/'work/title-credit-v007'
REPORT=ROOT/'reports/title-credit-v007.json'
TEXT='metalmouse汉化'

def sha(data):return hashlib.sha256(data).hexdigest()

def patch_txp(data):
    assert sha(data)=='74ffee924c0ef11d2d979262d7ed2a079f5df059c3ac109b02543a8fbd9687c5'
    header=struct.unpack_from('<8I',data)
    info=list(txp_images(data))[10]
    assert (info['width'],info['height'],info['format'])==(288,24,0x20004)
    descriptor=header[3]+10*16;material=header[5]+10*48
    assert material==0x2c0 and struct.unpack_from('<I',data,material+4)[0]==0x95b069
    assert struct.unpack_from('<I',data,material+12)[0]==(20<<16)|280
    assert struct.unpack_from('<I',data,material+20)[0]==descriptor
    length=struct.unpack_from('<I',data,info['pixel_offset'])[0]
    source=zlib.decompress(data[info['pixel_offset']+4:info['pixel_offset']+4+length])
    linear=np.frombuffer(source,dtype=np.uint8)[unswizzle_addresses(144,24)]
    old=np.empty((24,288),dtype=np.uint8)
    old[:,0::2]=linear&15;old[:,1::2]=linear>>4
    indices=np.zeros((24,480),dtype=np.uint8);indices[:,:288]=old
    font_path=DEFAULT_FONTS[10]
    assert all(read_cmap(font_path).get(ord(c)) for c in TEXT)
    font=ImageFont.truetype(str(font_path),10)
    assert font.getlength(TEXT)==70
    ink=Image.new('L',(480,24));outline=Image.new('L',(480,24))
    ImageDraw.Draw(outline).text((404,2),TEXT,font=font,fill=255,stroke_width=1,stroke_fill=255)
    ImageDraw.Draw(ink).text((404,2),TEXT,font=font,fill=255)
    edge=np.asarray(outline)>0;body=np.asarray(ink)>0
    assert not edge[:,:288].any()
    palette=np.frombuffer(data[info['palette_offset']:info['palette_offset']+64],dtype=np.uint8).reshape(16,4)
    assert palette[6].tolist()==[0,0,0,255] and palette[10].tolist()==[228,228,228,255]
    indices[edge]=6;indices[body]=10
    packed=(indices[:,0::2]|(indices[:,1::2]<<4)).astype('uint8')
    swizzled=np.empty(480*24//2,dtype=np.uint8)
    swizzled[unswizzle_addresses(240,24)]=packed
    compressed=zlib.compress(swizzled.tobytes(),9)
    start=(len(data)+15)&~15
    result=bytearray(data+b'\0'*(start-len(data))+struct.pack('<I',len(compressed))+compressed)
    result.extend(b'\0'*((-len(result))%16))
    physical=struct.unpack_from('<I',data,descriptor)[0]
    struct.pack_into('<I',result,descriptor,(physical&~0xfff)|480)
    struct.pack_into('<I',result,descriptor+8,start)
    struct.pack_into('<I',result,material+12,(20<<16)|480)
    struct.pack_into('<f',result,material+36,479/512)
    output=bytes(result)
    after_info=list(txp_images(output))[10]
    before,_=decode_texture(data,info);after,_=decode_texture(output,after_info)
    assert np.array_equal(np.asarray(after)[:,:288],np.asarray(before))
    for n,item in enumerate(txp_images(output)):
        if n!=10:
            assert output[header[3]+n*16:header[3]+(n+1)*16]==data[header[3]+n*16:header[3]+(n+1)*16]
    allowed=set(range(descriptor,descriptor+4))|set(range(descriptor+8,descriptor+12))|set(range(material+12,material+16))|set(range(material+36,material+40))
    assert all(a==b or i in allowed for i,(a,b) in enumerate(zip(data,output)))
    after.save(WORK/'copyright-and-credit-v007.png')
    return output,dict(text=TEXT,texture_index=10,physical_size=[480,24],logical_size=[480,20],
        screen_origin=[0,252],text_origin=[404,254],text_box_on_screen=[403,254,475,266],
        font=str(font_path),font_sha256=file_hash(font_path),font_size=10,single_font_for_entire_credit=True,
        original_288_columns_RGBA_unchanged=True,palette_unchanged=True,other_11_textures_unchanged=True,
        source_sha256=sha(data),output_sha256=sha(output),preview='work/title-credit-v007/copyright-and-credit-v007.png',
        location_evidence='reports/title-credit-location-v007.json')

def rebuild_qar(data,new_txp):
    entries=list(qar_entries(data));chunks=[];size=0
    for entry in entries:
        payload=new_txp if entry['member']=='title_bg.txp' else entry['data']
        chunks.append(payload);padding=(-len(payload))%128;chunks.append(b'\0'*padding);size+=len(payload)+padding
    footer=size;directory=bytearray(struct.pack('<HH',len(entries),0))
    for e in entries:
        payload=new_txp if e['member']=='title_bg.txp' else e['data']
        directory.extend(struct.pack('<II',int(e['member_hash'],16),len(payload)))
    for e in entries:directory.extend(e['member'].encode('ascii')+b'\0')
    directory.extend(b'\0'*((-len(directory))%4))
    output=b''.join(chunks)+directory+struct.pack('<I',footer)
    assert (len(output)-len(data))%16==0
    actual=list(qar_entries(output));assert len(actual)==len(entries)
    for a,b in zip(entries,actual):
        assert (a['member'],a['member_hash'])==(b['member'],b['member_hash'])
        assert b['data']==(new_txp if a['member']=='title_bg.txp' else a['data'])
    return output

def rebuild_dar(data,new_qar):
    archive=parse_dar(data);chunks=[data[:4]]
    for e in archive.entries:
        payload=new_qar if e.name=='cache.qar' else e.data
        header=bytearray(e.header);struct.pack_into('<I',header,e.size_offset-e.record_offset,len(payload))
        chunks.extend([header,payload,e.separator])
    output=b''.join(chunks);actual=parse_dar(output)
    for a,b in zip(archive.entries,actual.entries):assert a.name==b.name and b.data==(new_qar if a.name=='cache.qar' else a.data)
    return output

def main():
    assert not OUT.exists() and not REPORT.exists()
    assert file_hash(BASE)==BASE_SHA
    iso=pycdlib.PyCdlib();iso.open(str(BASE))
    stream=io.BytesIO();iso.get_file_from_iso_fp(stream,iso_path=TARGET);old_zar=stream.getvalue()
    dar=decode_zar(old_zar);archive=parse_dar(dar);q=next(e.data for e in archive.entries if e.name=='cache.qar')
    txp=next(e['data'] for e in qar_entries(q) if e['member']=='title_bg.txp')
    new_txp,credit=patch_txp(txp);new_q=rebuild_qar(q,new_txp);new_dar=rebuild_dar(dar,new_q);new_zar=encode_zar(new_dar,9)
    assert decode_zar(new_zar)==new_dar
    (WORK/'title_bg.credit.txp').write_bytes(new_txp);(WORK/'title.credit.zar').write_bytes(new_zar)
    print(json.dumps(dict(step='credit_texture_and_archive_ready',text=TEXT)),flush=True)
    _,records=inspect_growth_layout(BASE,iso)
    entries=[r for r in records if r['directory']=='/PSP_GAME/USRDIR/stage/title' and r['identifier']==b'_zar']
    assert len(entries)==1
    record=entries[0];assert record['flags']==0 and record['size']==len(old_zar)
    paths=sorted(d.rstrip('/')+'/'+n for d,_,fs in iso.walk(iso_path='/') for n in fs)
    assert len(paths)==283
    original_size=BASE.stat().st_size;assert original_size%2048==0
    lba=original_size//2048;new_size=original_size+((len(new_zar)+2047)//2048)*2048
    with BASE.open('rb') as source,OUT.open('xb') as target:
        shutil.copyfileobj(source,target,4<<20);target.write(new_zar);target.write(b'\0'*(new_size-target.tell()))
        target.seek(record['offset']+2);target.write(struct.pack('<I',lba)+struct.pack('>I',lba)+struct.pack('<I',len(new_zar))+struct.pack('>I',len(new_zar)))
        target.seek(16*2048+80);target.write(struct.pack('<I',new_size//2048)+struct.pack('>I',new_size//2048))
    allowed=[(record['offset']+2,record['offset']+18),(16*2048+80,16*2048+88)]
    with BASE.open('rb') as source,OUT.open('rb') as target:
        cursor=0
        for start,end in sorted(allowed):check_interval(source,target,cursor,start);cursor=end
        check_interval(source,target,cursor,original_size)
    result=pycdlib.PyCdlib();result.open(str(OUT));readbacks=[]
    assert sorted(d.rstrip('/')+'/'+n for d,_,fs in result.walk(iso_path='/') for n in fs)==paths
    for path in paths:
        before,bs=read_file_hash(iso,path);after,sz=read_file_hash(result,path)
        assert (after,sz)==((sha(new_zar),len(new_zar)) if path==TARGET else (before,bs))
        readbacks.append(dict(path=path,sha256=after,size=sz,changed=path==TARGET))
    actual=result.get_record(iso_path=TARGET);assert actual.extent_location()==lba and actual.data_length==len(new_zar)
    assert result.pvd.space_size==new_size//2048
    result.close();iso.close()
    report=dict(schema='acd1-title-credit-v007',base=str(BASE),base_sha256=BASE_SHA,output=str(OUT),output_sha256=file_hash(OUT),
        output_bytes=new_size,credit=credit,modified_ISO_files=[TARGET],files_read_back=readbacks,
        all_other_282_files_unchanged=True,original_prefix_unchanged_except_directory_and_PVD=True,
        translated_text_and_fonts_unchanged=True,original_English_and_copyright_preserved=True,
        runtime_tested=False,emulator_launched=False,emulator_policy='Any future emulator test launch requires prior explicit user approval')
    with REPORT.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(dict(output=str(OUT),sha256=report['output_sha256'],credit=TEXT,runtime_tested=False),ensure_ascii=True),flush=True)

if __name__=='__main__':main()
