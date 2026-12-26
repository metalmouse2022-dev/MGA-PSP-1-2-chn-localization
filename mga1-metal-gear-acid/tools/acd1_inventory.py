"""Inventory ULJM05001 1.02 and extract immutable analysis inputs only.

This is a project-local reader, not a generic ISO extractor. It preserves the
source and refuses a different source hash. No keys, saves or emulator data.
"""
from __future__ import annotations
import argparse
from collections import Counter
import io
import json
from pathlib import Path
import struct
import sys
import pycdlib
from acd1_archives import decode_zar, nested_archives, sha256, write_immutable, safe_child
from acd1_build_iso import file_hash, inspect_growth_layout
from acd1_gcx_resources import GcxResources

EXPECTED_SHA = 'f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475'


def json_new(path: Path, value):
    write_immutable(path, (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode('utf-8'))


def read_sfo(data: bytes):
    magic, version, keys, values, count = struct.unpack_from('<4s4I', data)
    if magic != b'\0PSF':
        raise ValueError('SFO signature mismatch')
    result = {}
    for i in range(count):
        keyoff, fmt, length, capacity, off = struct.unpack_from('<HHIII', data, 20+16*i)
        start = keys+keyoff
        key = data[start:data.index(b'\0', start)].decode('ascii')
        value = data[values+off:values+off+length]
        if len(value) != length:
            raise ValueError('SFO truncated value')
        result[key] = struct.unpack('<I', value)[0] if fmt == 0x404 else value.rstrip(b'\0').decode('utf-8')
    return result


def inventory(source: Path, root: Path):
    source = source.resolve()
    root = root.resolve()
    source_hash = file_hash(source)
    if source_hash != EXPECTED_SHA:
        raise ValueError('This inventory is bound to the verified ULJM05001 1.02 source hash')
    iso = pycdlib.PyCdlib()
    iso.open(str(source))
    files, containers = [], []
    try:
        occupied, raw_records = inspect_growth_layout(source, iso)
        if any(s['end'] > source.stat().st_size for s in occupied):
            raise ValueError('Occupied extent outside physical source file')
        metadata = None
        for directory, _, names in iso.walk(iso_path='/'):
            for name in names:
                path = directory.rstrip('/')+'/'+name
                record = iso.get_record(iso_path=path)
                buffer = io.BytesIO()
                iso.get_file_from_iso_fp(buffer, iso_path=path)
                data = buffer.getvalue()
                if len(data) != record.data_length:
                    raise ValueError(f'File read length mismatch: {path}')
                row = dict(path=path, size=len(data), lba=record.extent_location(), sha256=sha256(data))
                files.append(row)
                if name in ('BOOT.BIN', 'EBOOT.BIN', 'PARAM.SFO', 'UMD_DATA.BIN', '_zar') or name.lower().endswith('.prx'):
                    write_immutable(safe_child(root/'work/source/iso', path.lstrip('/')), data)
                if name == 'PARAM.SFO':
                    metadata = read_sfo(data)
                if name != '_zar':
                    continue
                stage = Path(path).parent.name
                unpacked = decode_zar(data)
                members, scripts = [], {}
                for label, archive in nested_archives(unpacked, stage):
                    if archive.rebuild() != archive.raw:
                        raise ValueError(f'DAR original rebuild mismatch: {label}')
                    local = root/'work/source/stage'/Path(*label.split('::'))
                    for entry in archive.entries:
                        member = dict(path=label+'::'+entry.name, name=entry.name,
                                      archive=label, offset=entry.payload_offset, size=entry.size,
                                      sha256=sha256(entry.data))
                        members.append(member)
                        if entry.name.lower().endswith(('.gcx','.fcx','.row','.rlc')) or entry.name=='data.cnf':
                            target = safe_child(local, entry.name)
                            write_immutable(target, entry.data)
                            member['extracted'] = target.relative_to(root).as_posix()
                        if entry.name.lower().endswith(('.gcx','.fcx')):
                            gcx=GcxResources(entry.data)
                            summary=gcx.summary()
                            summary['name']=entry.name
                            summary['roundtrip_identical']=gcx.rebuild()==entry.data
                            gap=gcx.proc_offset-gcx.font_offset
                            side=10 if entry.name.endswith('.fcx') else 24
                            font_bytes=struct.unpack_from('<I',entry.data,gcx.block_start+gcx.font_offset)[0]
                            summary['font_model_valid']=gap==font_bytes+4 and font_bytes%((side*side)//4)==0
                            summary['font_to_proc_bytes']=gap
                            summary['candidate_side']=side
                            summary['candidate_glyph_count']=font_bytes//((side*side)//4) if summary['font_model_valid'] else None
                            scripts[entry.name]=(summary,gcx)
                g=scripts['scenerio.gcx'][1]; f=scripts['localfont.fcx'][1]
                if g.table!=f.table or g.plain!=f.plain:
                    raise ValueError(f'GCX/FCX pair differs: {stage}')
                offset=row['lba']*2048; end=offset+len(data)
                next_occupied=min((s['start'] for s in occupied if s['start']>=end), default=source.stat().st_size)
                with source.open('rb') as raw:
                    raw.seek(end); padding=raw.read(next_occupied-end)
                containers.append(dict(stage=stage,path=path,source_size=len(data),source_sha256=sha256(data),
                    unpacked_size=len(unpacked),unpacked_sha256=sha256(unpacked),
                    next_occupied_offset=next_occupied,contiguous_capacity=next_occupied-offset,
                    gap_bytes=next_occupied-end,gap_all_zero=not any(padding),
                    members=members,scripts=[v[0] for v in scripts.values()],
                    paired_table_and_resources_identical=True))
        if len(files)!=283 or len(containers)!=43:
            raise ValueError('Verified source file/container counts changed')
        with source.open('rb') as raw:
            raw.seek(16*2048); pvd=raw.read(2048)
        le=struct.unpack_from('<I',pvd,80)[0]; be=struct.unpack_from('>I',pvd,84)[0]
        if le != be:
            raise ValueError('PVD volume length endian mismatch')
        source_inventory=dict(schema='acd1-source-inventory-v1',source=str(source),source_sha256=source_hash,
            source_size=source.stat().st_size,sector_size=2048,metadata=metadata,
            pvd_sectors=le,pvd_declared_bytes=le*2048,pvd_minus_file_bytes=le*2048-source.stat().st_size,
            files=sorted(files,key=lambda x:x['path']),checks=dict(expected=283,scanned=len(files),skipped=0,failed=0,
            all_occupied_extents_in_bounds=True,original_source_unchanged=file_hash(source)==source_hash),
            limitation='Static resource/layout inventory; runtime and good-disc database certification not performed.')
        resource_inventory=dict(schema='acd1-resource-inventory-v1',source_sha256=source_hash,
            checks=dict(expected=43,scanned=len(containers),skipped=0,failed=0),
            summary=dict(zar=43,dar=sum(1+sum(m['name'].lower().endswith('.dar') for m in c['members']) for c in containers),
                members=sum(len(c['members']) for c in containers),gcx=43,fcx=43,
                physical_slots=sum(s['resource_count'] for c in containers for s in c['scripts']),
                paired_source_slots=sum(c['scripts'][0]['resource_count'] for c in containers),
                all_pairs_identical=True,all_seeds_zero=all(s['seed']==0 for c in containers for s in c['scripts'])),
            limitation='Slots include duplicated/non-Japanese/control data; not unique translatable sentence count. Font dimensions/counts remain structural candidates, not runtime capacity.',
            containers=sorted(containers,key=lambda x:x['stage']))
        json_new(root/'reports/inventory-source.json',source_inventory)
        json_new(root/'reports/inventory-resources.json',resource_inventory)
        print(json.dumps(dict(source_files=len(files),containers=len(containers),metadata=metadata,
            resources=resource_inventory['summary'],source_inventory='reports/inventory-source.json',
            resource_inventory='reports/inventory-resources.json'),ensure_ascii=False,indent=2))
    finally:
        iso.close()


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path(__file__).resolve().parents[1]/'0014.iso')
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    args=parser.parse_args()
    inventory(args.source,args.root)
