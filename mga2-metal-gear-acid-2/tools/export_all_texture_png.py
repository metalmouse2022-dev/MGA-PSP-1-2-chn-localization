"""Export all native PNGs and every image of all known MGA2 QAR/TXP packs."""
import hashlib,json,io,collections
from pathlib import Path
import pycdlib
from mga2_textures import qar_entries,txp_images,decode_image
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'work/media-review/png_all'
def sha(data):return hashlib.sha256(data).hexdigest()
def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=[];packs={};images=[];failed=[];qar_count=0
    for p in sorted((ROOT/'work/nested').rglob('*.qar')):
        qar_count+=1
        try:
            blob=p.read_bytes()
            for name,code,offset,data in qar_entries(blob):
                assert name.endswith('.txp'),name
                digest=sha(data)
                sources.append(dict(qar=str(p.relative_to(ROOT)),name=name,hash=f'{code:08x}',offset=offset,length=len(data),sha256=digest))
                if digest in packs:continue
                folder=Path('textures')/(Path(name).stem+'_'+digest[:12])
                (OUT/folder).mkdir(parents=True,exist_ok=True)
                ids=[]
                for info in txp_images(data):
                    im,extra=decode_image(data,info)
                    dest=folder/f"{info['index']:03d}_{info['width']}x{info['height']}.png"
                    im.save(OUT/dest)
                    # Lossless PNG roundtrip includes original alpha values.
                    from PIL import Image
                    with Image.open(OUT/dest) as check:assert check.convert('RGBA').tobytes()==im.convert('RGBA').tobytes()
                    ids.append(len(images));images.append(dict(file=dest.as_posix(),pack=name,txp_sha256=digest,rgba_sha256=sha(im.tobytes()),**info,**extra))
                packs[digest]=dict(folder=folder.as_posix(),name=name,image_indices=ids)
        except Exception as e:
            failed.append(dict(source=str(p.relative_to(ROOT)),error=repr(e)))
    native=[]
    # Includes the boot/shell PNG assets outside stage archives.
    inv=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'))
    iso=pycdlib.PyCdlib();iso.open(inv['source'])
    try:
        for r in inv['files']:
            if not r['path'].lower().endswith('.png'):continue
            buffer=io.BytesIO();iso.get_file_from_iso_fp(buffer,iso_path=r['path']);data=buffer.getvalue()
            path=Path('original_iso')/r['path'].lstrip('/')
            (OUT/path).parent.mkdir(parents=True,exist_ok=True);(OUT/path).write_bytes(data)
            native.append(dict(source=r['path'],file=path.as_posix(),sha256=sha(data)))
    finally:iso.close()
    seen={}
    for p in sorted((ROOT/'work/nested').rglob('*.png')):
        data=p.read_bytes();digest=sha(data)
        if digest not in seen:
            path=Path('original_nested')/f'{p.stem}_{digest[:12]}.png'
            (OUT/path).parent.mkdir(parents=True,exist_ok=True);(OUT/path).write_bytes(data);seen[digest]=path.as_posix()
        native.append(dict(source=str(p.relative_to(ROOT)),file=seen[digest],sha256=digest))
    counts=dict(qar_files=qar_count,txp_references=len(sources),unique_txp=len(packs),texture_png=len(images),native_png_references=len(native),native_png_files=len(set(r['file'] for r in native)),failed=len(failed))
    report=dict(counts=counts,packs=packs,sources=sources,images=images,native=native,failures=failed,video_translation='excluded by user',known_logo_translation='excluded by user',original_assets_unchanged=True)
    (OUT/'index.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(counts))
    if failed:print(json.dumps(failed[:12],ensure_ascii=False))
if __name__=='__main__':main()
