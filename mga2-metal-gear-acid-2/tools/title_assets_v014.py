"""Fixed-length MGA2 TXP patching for title credit and one alpha-mask notice."""
import hashlib,json,os,struct,zlib
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont,ImageFilter
from font_probe import read_cmap
from mga2_textures import txp_images,decode_image,swizzle_addresses
from unified_font_v013 import native_image
ROOT=Path(__file__).resolve().parents[1]
FONT=Path(os.environ.get('MGA2_FONT_FUSION10', ROOT/'reference/fonts/fusion10/fusion-pixel-10px-monospaced-zh_hans.ttf'))
def sha(data):return hashlib.sha256(data).hexdigest()
def indices(data,info):
    fmt=info['format'];w=info['width'];h=info['height'];bits=4 if fmt&255==4 else 8;p=info['pixel_offset'];size=w*h*bits//8
    if fmt&0x20000:
        n=struct.unpack_from('<I',data,p)[0];raw=zlib.decompress(data[p+4:p+4+n])
    else:raw=data[p:p+size]
    assert len(raw)==size
    linear=np.frombuffer(raw,dtype=np.uint8)[swizzle_addresses(w*bits//8,h)]
    if bits==8:return linear.copy()
    result=np.empty((h,w),dtype=np.uint8);result[:,0::2]=linear&15;result[:,1::2]=linear>>4
    return result
def patch_indices(data,info,new):
    old=indices(data,info);assert old.shape==new.shape
    bits=4 if info['format']&255==4 else 8
    assert new.max()<(1<<bits)
    linear=new if bits==8 else new[:,0::2]|(new[:,1::2]<<4)
    packed=np.empty(linear.size,dtype=np.uint8);packed[swizzle_addresses(linear.shape[1],linear.shape[0])]=linear
    raw=packed.tobytes();p=info['pixel_offset'];out=bytearray(data)
    if info['format']&0x20000:
        oldlen=struct.unpack_from('<I',data,p)[0];encoded=zlib.compress(raw,9)
        # No TXP/QAR pointer relocation: fit inside the original compressed stream slot.
        assert len(encoded)<=oldlen,('compressed slot overflow',len(encoded),oldlen)
        out[p:p+4]=struct.pack('<I',len(encoded));out[p+4:p+4+len(encoded)]=encoded
        changed_range=[p,p+4+len(encoded)];compression=dict(old=oldlen,new=len(encoded),slot_preserved=True)
    else:
        out[p:p+len(raw)]=raw;changed_range=[p,p+len(raw)];compression=None
    out=bytes(out);assert len(out)==len(data) and np.array_equal(indices(out,info),new)
    assert out[:changed_range[0]]==data[:changed_range[0]] and out[changed_range[1]:]==data[changed_range[1]:]
    return out,dict(changed_byte_range=changed_range,compression=compression,changed_pixels=int(np.count_nonzero(old!=new)))
def native_text(text):
    glyphs=[native_image(c) for c in text]
    canvas=Image.new('L',(sum(g.width for g in glyphs),16));x=0
    for glyph in glyphs:canvas.paste(glyph,(x,0));x+=glyph.width
    return canvas
def palette(data,info):
    n=16 if info['format']&255==4 else 256;p=info['palette_offset']
    return np.frombuffer(data[p:p+n*4],dtype=np.uint8).reshape(n,4)
def title_credit(data,outdir):
    info=list(txp_images(data))[1];assert (info['width'],info['height'],info['format'])==(480,480,5)
    old=indices(data,info);new=old.copy();pal=palette(data,info);mask=native_text('metalmouse汉化')
    x=480-mask.width-10;y=248
    full=Image.new('L',(480,480));full.paste(mask,(x,y));shadow=full.filter(ImageFilter.MaxFilter(3))
    opaque=np.flatnonzero(pal[:,3]==255);assert len(opaque)>0
    near=lambda rgb:int(opaque[np.argmin(np.sum((pal[opaque,:3].astype(float)-rgb)**2,axis=1))])
    dark=near(np.array([0,0,0]));light=near(np.array([245,245,215]))
    sm=np.array(shadow)>0;fg=np.array(full)>0;new[sm]=dark;new[fg]=light
    result,meta=patch_indices(data,info,new);a,_=decode_image(data,info);b,_=decode_image(result,info)
    outside=~sm;assert np.array_equal(np.array(a)[outside],np.array(b)[outside])
    a.save(outdir/'title-background-before.png');b.save(outdir/'title-background-after.png');b.crop((0,0,480,272)).save(outdir/'title-top272-preview.png')
    meta.update(texture_index=1,credit='metalmouse汉化',pixel_origin=[x,y],ink_size=list(mask.size),palette_unchanged=True,outside_stroke_unchanged=True,foreground_rgba=pal[light].tolist(),shadow_rgba=pal[dark].tolist())
    return result,meta
def notice(data,outdir):
    infos=list(txp_images(data));info=infos[1];assert (info['width'],info['height'],info['format'])==(256,264,0x20004)
    old=indices(data,info);pal=palette(data,info);assert np.all(pal[:,:3]==[255,0,0])
    rgba,_=decode_image(data,info);alpha=np.array(rgba)[:,:,3];canvas=Image.fromarray(alpha.copy());draw=ImageDraw.Draw(canvas)
    regions=[(12,32,244,52),(12,59,244,83),(12,95,244,132)]
    for box in regions:draw.rectangle((box[0],box[1],box[2]-1,box[3]-1),fill=0)
    rows=json.loads((ROOT/'translations/images-v014-final.json').read_text(encoding='utf-8'))['entries'];byid={r['id']:r['zh'] for r in rows}
    heading=native_text(byid['tobid-heading']);assert heading.width<=232;canvas.paste(heading,(12,34))
    font=ImageFont.truetype(str(FONT),10);cmap=read_cmap(FONT)
    draw=ImageDraw.Draw(canvas)
    for ident,y in [('tobid-wait',60),('tobid-manual',96)]:
        for line in byid[ident].split('\n'):
            assert all(c.isspace() or ord(c) in cmap for c in line),('missing glyph',line)
            box=font.getbbox(line);assert box[2]-box[0]<=232 and box[3]-box[1]<=10
            draw.text((12-box[0],y-box[1]),line,font=font,fill=255);y+=12
    desired=np.array(canvas);lut=np.argmin(np.abs(np.arange(256)[:,None].astype(int)-pal[:,3][None,:].astype(int)),axis=1).astype(np.uint8)
    new=old.copy();inside=np.zeros(old.shape,dtype=bool)
    for x0,y0,x1,y1 in regions:inside[y0:y1,x0:x1]=True
    new[inside]=lut[desired[inside]]
    result,meta=patch_indices(data,info,new);after,_=decode_image(result,info)
    assert np.array_equal(np.array(after)[~inside],np.array(rgba)[~inside]);assert np.all(np.array(after)[:,:,:3]==[255,0,0])
    # The other texture, English heading and bottom English logo are untouched.
    assert indices(result,infos[0]).tobytes()==indices(data,infos[0]).tobytes()
    rgba.save(outdir/'001_256x264-before.png');after.save(outdir/'001_256x264-zhCN.png')
    beforealpha=Image.fromarray(alpha);afteralpha=after.getchannel('A');beforealpha.save(outdir/'notice-alpha-before.png');afteralpha.save(outdir/'notice-alpha-after.png')
    for name,im in [('notice-preview-before.png',rgba),('notice-preview-after.png',after)]:
        bg=Image.new('RGBA',im.size,(255,255,255,255));bg.alpha_composite(im);bg.convert('RGB').save(outdir/name)
    meta.update(texture_index=1,regions=regions,english_and_logo_pixels_unchanged=True,texture0_unchanged=True,rgb_remains_red=True,palette_unchanged=True,fonts=['GNU Unifont18.0.01 16px','Fusion Pixel 10px zh_hans'])
    return result,meta
