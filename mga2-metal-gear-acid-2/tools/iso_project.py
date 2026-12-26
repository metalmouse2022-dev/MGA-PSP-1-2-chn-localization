"""Read-only source inventory and fixed-layout ISO patching for ULJM05047."""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import struct
from pathlib import Path
import pycdlib

ROOT = Path(__file__).resolve().parents[1]

def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda: f.read(4 << 20), b''):
            h.update(b)
    return h.hexdigest()

def sfo(data):
    magic, version, keys, values, count = struct.unpack_from('<4s4I', data)
    assert magic == b'\0PSF'
    result = {}
    for j in range(count):
        k, kind, size, capacity, off = struct.unpack_from('<HHIII', data, 20+j*16)
        name = data[keys+k:data.index(0, keys+k)].decode('ascii')
        value = data[values+off:values+off+size]
        result[name] = struct.unpack('<I', value)[0] if kind == 0x404 else value.rstrip(b'\0').decode('utf-8')
    return result

def inventory(source, target):
    target.mkdir(parents=True, exist_ok=True)
    iso = pycdlib.PyCdlib()
    iso.open(str(source))
    entries, extents = [], []
    with source.open('rb') as raw:
        for directory, dirs, files in iso.walk(iso_path='/'):
            for name in files:
                path = directory.rstrip('/') + '/' + name
                rec = iso.get_record(iso_path=path)
                lba, length = rec.extent_location(), rec.data_length
                assert lba * 2048 + length <= source.stat().st_size, path
                raw.seek(lba*2048)
                data = raw.read(length)
                sha = hashlib.sha256(data).hexdigest()
                extract = ('/stage/' in path or '/modules/' in path or '/SYSDIR/' in path and '/UPDATE/' not in path or path in ['/PSP_GAME/PARAM.SFO','/UMD_DATA.BIN'])
                row = dict(path=path, lba=lba, size=length, sha256=sha, extracted=extract)
                if extract:
                    output = target / path.lstrip('/')
                    output.parent.mkdir(parents=True, exist_ok=True)
                    if output.exists():
                        assert digest(output) == sha, f'Existing extracted source differs: {output}'
                    else:
                        iso.get_file_from_iso(str(output), iso_path=path)
                    assert digest(output) == sha, path
                entries.append(row)
                if length:
                    extents.append((lba*2048, lba*2048+length, path))
        extents.sort()
        overlaps = [(a[2], b[2]) for a,b in zip(extents, extents[1:]) if a[1]>b[0]]
        assert not overlaps, overlaps
    groups = {}
    for row in entries:
        groups.setdefault(row['sha256'], []).append(row['path'])
    meta = sfo((target/'PSP_GAME/PARAM.SFO').read_bytes())
    assert meta['DISC_ID'] == 'ULJM05047', meta
    result = dict(source=str(source.resolve()), source_size=source.stat().st_size,
        source_sha256=digest(source), sector_size=2048,
        volume_sectors=iso.pvd.space_size, metadata=meta,
        umd_data=(target/'UMD_DATA.BIN').read_bytes().decode('ascii').replace('\0',''),
        files=sorted(entries,key=lambda r:r['path']), duplicate_content=[v for v in groups.values() if len(v)>1],
        checks=dict(files=len(entries), extracted=sum(r['extracted'] for r in entries), bounds_valid=True,
                    file_extents_overlap=overlaps, extracted_raw_iso_comparison=True),
        limitation='Disc metadata and layout checked; not compared with an external known-good dump database.')
    iso.close()
    report=ROOT/'reports/source_inventory.json'
    report.parent.mkdir(parents=True,exist_ok=True)
    report.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ['files','duplicate_content']},ensure_ascii=False,indent=2))

if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--source',type=Path,default=ROOT/'0224.iso')
    p.add_argument('--extract',type=Path,default=ROOT/'original/extracted')
    a=p.parse_args()
    inventory(a.source,a.extract)
