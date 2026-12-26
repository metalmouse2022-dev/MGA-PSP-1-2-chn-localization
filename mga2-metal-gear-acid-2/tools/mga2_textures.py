"""Read-only MGA2 JP QAR/TXP research helpers. QAR footer per tools-mgs/Codec."""
import struct
import zlib
import numpy as np
from PIL import Image
from functools import lru_cache
def qar_entries(data):
    footer=struct.unpack_from('<I',data,len(data)-4)[0]
    assert 0<=footer<len(data)-4
    count,unknown=struct.unpack_from('<HH',data,footer)
    assert unknown==0 and footer+4+count*8<len(data)-4
    info=[struct.unpack_from('<II',data,footer+4+i*8) for i in range(count)]
    pos=footer+4+count*8;offset=0
    for h,size in info:
        end=data.index(0,pos);name=data[pos:end].decode('ascii');pos=end+1
        assert name and '/' not in name and '\\' not in name and offset+size<=footer
        yield name,h,offset,data[offset:offset+size]
        offset=(offset+size+127)&~127
    assert offset==footer
    assert not any(data[pos:len(data)-4])

def txp_images(data):
    header=struct.unpack_from('<8I',data)
    flags,ident,count,table,count2,nexttable,zero1,zero2=header
    assert table>=32 and table+count*16<=len(data) and count<=4096
    assert count==count2 and table+count*16==nexttable
    for i in range(count):
        packed,fmt,pixel,palette=struct.unpack_from('<4I',data,table+i*16)
        width=packed&0xfff;height=(packed>>16)&0xfff
        assert 0<width<=4096 and 0<height<=4096
        yield dict(index=i,width=width,height=height,packed=f'{packed:08x}',format=fmt,pixel_offset=pixel,palette_offset=palette)

@lru_cache(maxsize=512)
def swizzle_addresses(width_bytes,height):
    assert width_bytes%16==0 and height%8==0
    y,x=np.indices((height,width_bytes),dtype=np.int32)
    result=(y//8)*(width_bytes*8)+(x//16)*128+(y%8)*16+x%16
    assert np.array_equal(np.sort(result.ravel()),np.arange(width_bytes*height))
    return result

def decode_image(data,info):
    w,h,fmt,p,c=(info[k] for k in ('width','height','format','pixel_offset','palette_offset'))
    assert fmt in (4,5,0x20004,0x20005),f'Unknown TXP pixel format {fmt:x}'
    bpp=4 if (fmt&255)==4 else 8
    size=w*h*bpp//8
    if fmt&0x20000:
        length=struct.unpack_from('<I',data,p)[0]
        assert p+4+length<=len(data)
        z=zlib.decompressobj();pixels=z.decompress(data[p+4:p+4+length])+z.flush()
        assert z.eof and not z.unused_data and not z.unconsumed_tail
        assert len(pixels)==size,(len(pixels),size)
    else:
        assert p+size<=len(data)
        pixels=data[p:p+size]
    colors=16 if bpp==4 else 256
    assert c+colors*4<=len(data)
    palette=np.frombuffer(data[c:c+colors*4],dtype=np.uint8).reshape(colors,4)
    linear=np.frombuffer(pixels,dtype=np.uint8)[swizzle_addresses(w*bpp//8,h)]
    # Verify inverse tiling preserves every packed source byte.
    back=np.empty(size,dtype=np.uint8);back[swizzle_addresses(w*bpp//8,h)]=linear
    assert back.tobytes()==pixels
    if bpp==4:
        indices=np.empty((h,w),dtype=np.uint8)
        indices[:,0::2]=linear&15;indices[:,1::2]=linear>>4
    else:indices=linear
    assert int(indices.max())<colors
    return Image.fromarray(palette[indices]),dict(pixel_format=bpp,compressed=bool(fmt&0x20000),decoded_bytes=size)

if __name__=='__main__':
    from pathlib import Path
    import collections,json
    counters=collections.Counter();headers=collections.Counter();seen=set();failed=[];textures=0
    for p in Path('work/nested').rglob('*.qar'):
        try:
            for name,h,offset,data in qar_entries(p.read_bytes()):
                if not name.endswith('.txp'):counters['non_txp']+=1;continue
                counters['txp']+=1
                import hashlib
                digest=hashlib.sha256(data).hexdigest()
                if digest in seen:continue
                seen.add(digest);headers[str(struct.unpack_from('<8I',data))]+=1
                try:
                    for image in txp_images(data):
                        counters['format_'+str(image['format'])]+=1;textures+=1
                except Exception as e:failed.append(dict(file=str(p),entry=name,error=repr(e),header=struct.unpack_from('<8I',data)))
        except Exception as e:failed.append(dict(file=str(p),error=repr(e)))
    result=dict(counters=counters,unique_txp=len(seen),textures=textures,failed=failed,headers=headers)
    Path('work/media-review/texture-probe.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='headers'},indent=2))
