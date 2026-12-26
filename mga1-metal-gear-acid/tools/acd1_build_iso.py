# Adapted for ULJM05001 from hanhua-gongcheng/scripts/mgacid2/build_iso.py; 2026-11-06.
"""Make an independent fixed-layout ISO copy; exact-size replacements by default.

Manifest (replacement paths are relative to its own directory):
{"source_sha256":"...", "replacements":{"/PSP_GAME/USRDIR/stage/init/_zar":"patched/init_zar"}}

Extents stay put. Explicit --allow-file-resize updates both-endian directory
lengths; growth requires all-zero unused space and shrink preserves the old
tail bytes. All other bytes stay put. Existing outputs are never overwritten.
Replacement files must already be complete/valid; no implicit stream padding.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import sys
import time
import pycdlib

ROOT = Path(__file__).resolve().parents[1]
CHUNK = 4 << 20
EXPECTED_SOURCE_SHA256 = 'f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475'


class BuildError(ValueError):
    pass


def file_hash(path: Path) -> str:
    result = hashlib.sha256()
    with path.open('rb') as source:
        for data in iter(lambda: source.read(CHUNK), b''):
            result.update(data)
    return result.hexdigest()


class HashWriter:
    def __init__(self):
        self.digest = hashlib.sha256()
        self.count = 0

    def write(self, data):
        self.digest.update(data)
        self.count += len(data)
        return len(data)


def read_file_hash(iso: pycdlib.PyCdlib, path: str) -> tuple[str, int]:
    sink = HashWriter()
    iso.get_file_from_iso_fp(sink, iso_path=path)
    return sink.digest.hexdigest(), sink.count


def check_interval(source, output, start: int, end: int):
    source.seek(start)
    output.seek(start)
    cursor = start
    while cursor < end:
        size = min(CHUNK, end-cursor)
        a, b = source.read(size), output.read(size)
        if len(a) != size or len(b) != size:
            raise BuildError(f'Truncated image in interval 0x{cursor:x}')
        if a != b:
            raise BuildError(f'Non-target image bytes differ near 0x{cursor:x}')
        cursor += size


def inspect_growth_layout(source: Path, iso: pycdlib.PyCdlib):
    """Read occupied structures and raw directory records without rewriting ISO.

    The current PSP image has one ISO9660 tree. Growth with Joliet/enhanced/other
    supplemental trees is refused rather than silently missing another owner.
    """
    if iso.joliet_vd is not None or iso.enhanced_vd is not None or iso.svds:
        raise BuildError('File growth with supplemental ISO directory trees is not verified')
    occupied = [dict(start=0,end=16*2048,kind='system',path='system-area')]
    records = []
    image_size = source.stat().st_size
    seen_dirs = set()
    with source.open('rb') as raw:
        terminator = False
        for sector in range(16,min(image_size//2048,272)):
            raw.seek(sector*2048)
            descriptor = raw.read(2048)
            if descriptor[1:6] != b'CD001':
                raise BuildError(f'Unrecognized volume descriptor at LBA {sector}')
            occupied.append(dict(start=sector*2048,end=(sector+1)*2048,kind='descriptor',path=f'VD-{sector}'))
            kind = descriptor[0]
            if kind in (1,2):
                table_size = struct.unpack_from('<I',descriptor,132)[0]
                if table_size != struct.unpack_from('>I',descriptor,136)[0]:
                    raise BuildError('Path table length LE/BE disagree')
                table_span = (table_size+2047)//2048*2048
                locations = [struct.unpack_from('<I',descriptor,140)[0],
                             struct.unpack_from('<I',descriptor,144)[0],
                             struct.unpack_from('>I',descriptor,148)[0],
                             struct.unpack_from('>I',descriptor,152)[0]]
                for index,location in enumerate(locations):
                    if location and table_span:
                        if location*2048+table_span > image_size:
                            raise BuildError('Path table outside source ISO')
                        occupied.append(dict(start=location*2048,end=location*2048+table_span,
                                             kind='path-table',path=f'VD-{sector}-PT-{index}'))
            if kind == 255:
                terminator = True
                break
        if not terminator:
            raise BuildError('Volume descriptor terminator not found within bounded scan')
        for directory,dirs,files in iso.walk(iso_path='/'):
            record = iso.get_record(iso_path=directory)
            start = record.extent_location()*2048
            size = record.data_length
            if start < 0 or start+size > image_size:
                raise BuildError(f'Directory outside image: {directory}')
            occupied.append(dict(start=start,end=start+size,kind='directory',path=directory))
            if (start,size) not in seen_dirs:
                seen_dirs.add((start,size))
                raw.seek(start)
                data = raw.read(size)
                pos = 0
                while pos < size:
                    length = data[pos]
                    if not length:
                        pos = (pos//2048+1)*2048
                        continue
                    if length < 34 or pos+length > size or pos//2048 != (pos+length-1)//2048:
                        raise BuildError(f'Invalid raw directory record at {start+pos}')
                    entry = data[pos:pos+length]
                    extent = struct.unpack_from('<I',entry,2)[0]
                    payload_size = struct.unpack_from('<I',entry,10)[0]
                    if extent != struct.unpack_from('>I',entry,6)[0] or payload_size != struct.unpack_from('>I',entry,14)[0]:
                        raise BuildError(f'Directory record LE/BE disagree at {start+pos}')
                    name_length = entry[32]
                    if 33+name_length > length:
                        raise BuildError('Directory filename outside record')
                    records.append(dict(offset=start+pos,extent=extent,size=payload_size,
                                        identifier=entry[33:33+name_length],flags=entry[25],
                                        xattr=entry[1],unit=entry[26],gap=entry[27],
                                        directory=directory))
                    pos += length
            for name in files:
                path = directory.rstrip('/')+'/'+name
                file_record = iso.get_record(iso_path=path)
                if file_record.data_length:
                    occupied.append(dict(start=file_record.extent_location()*2048,
                                         end=file_record.extent_location()*2048+file_record.data_length,
                                         kind='file',path=path))
    return occupied,records


def prepare(inventory_path: Path, manifest_path: Path, source_override: Path | None = None,
            allow_file_growth: bool = False):
    inventory = json.loads(inventory_path.read_text(encoding='utf-8'))
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    expected_hash = inventory['source_sha256']
    if (inventory.get('schema') != 'acd1-source-inventory-v1' or expected_hash != EXPECTED_SOURCE_SHA256
            or inventory.get('metadata',{}).get('DISC_ID') != 'ULJM05001'
            or inventory.get('metadata',{}).get('DISC_VERSION') != '1.02'):
        raise BuildError('This builder is bound to the verified ULJM05001 1.02 source inventory')
    if manifest.get('source_sha256') != expected_hash:
        raise BuildError('Replacement manifest source_sha256 must equal inventory source_sha256')
    if inventory.get('sector_size') != 2048:
        raise BuildError('Only this project\'s 2048-byte ISO sector layout is supported')
    source = (source_override or Path(inventory['source'])).resolve()
    if source.stat().st_size != inventory['source_size']:
        raise BuildError('Source ISO size differs from inventory')
    before_hash = file_hash(source)
    if before_hash != expected_hash:
        raise BuildError('Source ISO SHA-256 differs from inventory')
    replacements = manifest.get('replacements')
    if not isinstance(replacements, dict) or not replacements:
        raise BuildError('Manifest requires a non-empty replacements object')
    entries = {entry['path']:entry for entry in inventory['files']}
    if len(entries) != len(inventory['files']):
        raise BuildError('Inventory contains duplicate ISO paths')
    prepared = []
    iso = pycdlib.PyCdlib()
    try:
        iso.open(str(source))
        occupied, directory_records = inspect_growth_layout(source,iso) if allow_file_growth else ([],[])
        for iso_path, replacement_spec in replacements.items():
            if iso_path not in entries:
                raise BuildError(f'Unknown ISO path: {iso_path}')
            entry = entries[iso_path]
            if isinstance(replacement_spec,str):
                replacement_path = replacement_spec
                declared_new_size = None
                declared_max_size = None
            elif isinstance(replacement_spec,dict):
                replacement_path = replacement_spec['path']
                declared_new_size = replacement_spec.get('new_size')
                declared_max_size = replacement_spec.get('max_size')
            else:
                raise BuildError(f'{iso_path}: replacement must be a path string or bounded object')
            replacement = Path(replacement_path)
            if not replacement.is_absolute():
                replacement = manifest_path.parent / replacement
            replacement = replacement.resolve()
            if replacement == source or os.path.samefile(replacement, source):
                raise BuildError('Replacement input cannot be the source ISO')
            size = replacement.stat().st_size
            if declared_new_size is not None and declared_new_size != size:
                raise BuildError(f'{iso_path}: declared new_size differs from replacement file')
            if size != entry['size'] and not allow_file_growth:
                raise BuildError(f'{iso_path}: fixed file length {entry["size"]}, replacement {size}; no implicit padding')
            record = iso.get_record(iso_path=iso_path)
            if record.extent_location() != entry['lba'] or record.data_length != entry['size']:
                raise BuildError(f'{iso_path}: actual ISO extent/size differs from inventory')
            original_hash, decoded_size = read_file_hash(iso,iso_path)
            if decoded_size != entry['size'] or original_hash != entry['sha256']:
                raise BuildError(f'{iso_path}: original member differs from inventory')
            offset = entry['lba'] * 2048
            if offset < 0 or offset + size > inventory['source_size']:
                raise BuildError(f'{iso_path}: extent outside source ISO')
            metadata_updates = []
            growth = size-entry['size']
            next_occupied = offset+entry['size']
            capacity = entry['size']
            if growth:
                if growth > 0 and not entry['size']:
                    raise BuildError('Growth of zero-length files is not verified')
                if declared_new_size is None or declared_max_size is None:
                    raise BuildError(f'{iso_path}: resizing requires manifest new_size and max_size')
                if not isinstance(declared_max_size,int) or declared_max_size < size:
                    raise BuildError(f'{iso_path}: max_size must bound the new file size')
                if growth > 0:
                    end = offset+entry['size']
                    candidates = []
                    for span in occupied:
                        if span['kind']=='file' and span['path']==iso_path:
                            continue
                        if span['start'] < end < span['end']:
                            raise BuildError(f'{iso_path}: source shares an occupied extent')
                        if span['start'] >= end:
                            candidates.append(span['start'])
                    next_occupied = min(candidates,default=inventory['source_size'])
                    capacity = next_occupied-offset
                if declared_max_size > capacity or size > capacity:
                    raise BuildError(f'{iso_path}: requested max/new size exceeds contiguous capacity {capacity}')
                if size > 0xffffffff:
                    raise BuildError('ISO9660 data_length cannot exceed u32')
                if growth > 0:
                    with source.open('rb') as raw:
                        raw.seek(end)
                        extra = raw.read(growth)
                    if len(extra) != growth or any(extra):
                        raise BuildError(f'{iso_path}: growth would consume nonzero original padding')
                identifier = record.file_identifier()
                owners = [r for r in directory_records if r['extent']==entry['lba'] and r['identifier']==identifier and not r['flags']&2]
                if not owners:
                    raise BuildError(f'{iso_path}: no raw directory record owner found')
                for owner in owners:
                    if owner['size'] != entry['size'] or owner['flags']&128 or owner['xattr'] or owner['unit'] or owner['gap']:
                        raise BuildError(f'{iso_path}: unsupported multi-extent/interleaved/extended record owner')
                    metadata_updates.append(dict(offset=owner['offset']+10,
                                                 original_hex=(struct.pack('<I',entry['size'])+struct.pack('>I',entry['size'])).hex(),
                                                 replacement_hex=(struct.pack('<I',size)+struct.pack('>I',size)).hex(),
                                                 directory=owner['directory']))
            prepared.append(dict(iso_path=iso_path, replacement=str(replacement),
                                 offset=offset,size=size,
                                 original_size=entry['size'],replacement_size=size,
                                 growth_bytes=growth,contiguous_capacity=capacity,
                                 declared_max_size=declared_max_size,next_occupied_offset=next_occupied,
                                 original_padding_zero=True if growth > 0 else None,
                                 growth_padding_zero_checked=growth > 0,
                                 directory_record_updates=metadata_updates,
                                 original_sha256=original_hash,
                                 replacement_sha256=file_hash(replacement)))
    finally:
        iso.close()
    prepared.sort(key=lambda item:item['offset'])
    for a,b in zip(prepared,prepared[1:]):
        if a['offset'] + a['size'] > b['offset']:
            raise BuildError('Replacement extents overlap')
    return source, inventory, before_hash, prepared


def build(inventory_path: Path, manifest_path: Path, output: Path | None,
          report_path: Path | None, source_override: Path | None = None,
          check_only: bool = False, allow_file_growth: bool = False):
    started = time.monotonic()
    source, inventory, before_hash, prepared = prepare(inventory_path,manifest_path,source_override,allow_file_growth)
    summary = dict(source=str(source), source_sha256=before_hash, source_size=inventory['source_size'],
                   inventory_sha256=file_hash(inventory_path),manifest_sha256=file_hash(manifest_path),
                   replacements=prepared)
    if check_only:
        summary.update(preflight_passed=True,iso_generated=False)
        print(json.dumps(summary,ensure_ascii=False,indent=2))
        return summary
    if output is None or report_path is None:
        raise BuildError('--out and --report are required unless --check-only is specified')
    output = output.resolve()
    report_path = report_path.resolve()
    partial = output.with_name(output.name + '.partial')
    for path in (output, partial, report_path):
        if path.exists():
            raise BuildError(f'Output already exists; refusing overwrite: {path}')
        if path == source or path == inventory_path.resolve() or path == manifest_path.resolve():
            raise BuildError(f'Output collides with source/manifest/inventory: {path}')
    if output == report_path or partial == report_path:
        raise BuildError('ISO output and report paths must differ')
    if any(Path(item['replacement']).resolve() in (output,partial,report_path) for item in prepared):
        raise BuildError('Output collides with a replacement input')
    output.parent.mkdir(parents=True,exist_ok=True)
    report_path.parent.mkdir(parents=True,exist_ok=True)
    # Opening with xb ensures a separate new file rather than a hard link or
    # accidentally opening the user's playable baseline for in-place mutation.
    with source.open('rb') as reader, partial.open('xb') as writer:
        shutil.copyfileobj(reader,writer,CHUNK)
    with partial.open('r+b') as target:
        for item in prepared:
            replacement = Path(item['replacement'])
            if replacement.stat().st_size != item['size'] or file_hash(replacement) != item['replacement_sha256']:
                raise BuildError(f'Replacement changed after preflight: {replacement}')
            target.seek(item['offset'])
            with replacement.open('rb') as reader:
                shutil.copyfileobj(reader,target,CHUNK)
        for item in prepared:
            for update in item['directory_record_updates']:
                target.seek(update['offset'])
                if target.read(8) != bytes.fromhex(update['original_hex']):
                    raise BuildError('Directory length field changed before patch')
                target.seek(update['offset'])
                target.write(bytes.fromhex(update['replacement_hex']))
        target.flush()
        os.fsync(target.fileno())
    if partial.stat().st_size != inventory['source_size']:
        raise BuildError('ISO length changed during fixed-layout build')
    with partial.open('rb') as target:
        for item in prepared:
            for update in item['directory_record_updates']:
                target.seek(update['offset'])
                if target.read(8) != bytes.fromhex(update['replacement_hex']):
                    raise BuildError('Directory length LE/BE field readback failed')
    # Compare every byte outside the target file extents, including directory
    # metadata, alignment gaps, each target\'s trailing sector and source tail.
    non_target_bytes = 0
    allowed_regions = [(item['offset'],item['offset']+item['replacement_size']) for item in prepared]
    allowed_regions.extend((u['offset'],u['offset']+8) for item in prepared for u in item['directory_record_updates'])
    allowed_regions.sort()
    merged_regions = []
    for start,end in allowed_regions:
        if merged_regions and start <= merged_regions[-1][1]:
            merged_regions[-1] = (merged_regions[-1][0],max(end,merged_regions[-1][1]))
        else:
            merged_regions.append((start,end))
    with source.open('rb') as a, partial.open('rb') as b:
        cursor = 0
        for start,end in merged_regions:
            check_interval(a,b,cursor,start)
            non_target_bytes += start-cursor
            cursor = end
        check_interval(a,b,cursor,inventory['source_size'])
        non_target_bytes += inventory['source_size']-cursor
    patches = {item['iso_path']:item for item in prepared}
    readback = []
    iso = pycdlib.PyCdlib()
    try:
        iso.open(str(partial))
        discovered = {directory.rstrip('/')+'/'+name for directory,dirs,files in iso.walk(iso_path='/') for name in files}
        if discovered != {entry['path'] for entry in inventory['files']}:
            raise BuildError('ISO directory file set changed')
        for entry in inventory['files']:
            iso_path = entry['path']
            record = iso.get_record(iso_path=iso_path)
            expected_size = patches[iso_path]['replacement_size'] if iso_path in patches else entry['size']
            if record.extent_location() != entry['lba'] or record.data_length != expected_size:
                raise BuildError(f'{iso_path}: output extent/size changed')
            expected = patches[iso_path]['replacement_sha256'] if iso_path in patches else entry['sha256']
            actual, count = read_file_hash(iso,iso_path)
            if count != expected_size or actual != expected:
                raise BuildError(f'{iso_path}: pycdlib output readback mismatch')
            readback.append(dict(path=iso_path,sha256=actual,size=count,patched=iso_path in patches))
    finally:
        iso.close()
    after_hash = file_hash(source)
    if after_hash != before_hash:
        raise BuildError('Source ISO changed during build/verification')
    summary.update(output=str(output),output_sha256=file_hash(partial),output_size=partial.stat().st_size,
                   source_sha256_after=after_hash,
                   checks=dict(expected=len(inventory['files']),scanned=len(readback),skipped=0,failed=0,
                               fixed_layout=True,all_files_pycdlib_readback=True,
                               file_lengths_unchanged=all(p['growth_bytes']==0 for p in prepared),
                               directory_lengths_both_endian_verified=True,
                               non_target_bytes_identical=True,non_target_bytes_scanned=non_target_bytes,
                               source_unchanged=True),files=readback,passed=True,
                   allow_file_growth=allow_file_growth,
                   allow_file_resize=allow_file_growth,
                   directory_record_fields_updated=sum(len(p['directory_record_updates']) for p in prepared),
                   elapsed_seconds=round(time.monotonic()-started,2),
                   limitation='Offline ISO structure/content checks only; not emulator execution or in-game acceptance.')
    # os.rename on Windows fails if the destination exists, retaining the
    # exclusive-create protection if another process creates it during the run.
    partial.rename(output)
    with report_path.open('x',encoding='utf-8') as report:
        json.dump(summary,report,ensure_ascii=False,indent=2)
        report.write('\n')
    print(json.dumps({key:value for key,value in summary.items() if key not in ('files','replacements')},ensure_ascii=False,indent=2))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory',type=Path,required=True)
    parser.add_argument('--replacements',type=Path,required=True)
    parser.add_argument('--source',type=Path,help='Optional relocated source ISO; SHA-256 must still match inventory')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--report',type=Path)
    parser.add_argument('--check-only',action='store_true')
    parser.add_argument('--allow-file-growth','--allow-file-resize',dest='allow_file_growth',action='store_true',help='Explicit size change: keep LBA and update both-endian lengths; growth consumes bounded all-zero padding, shrink preserves old tail')
    args = parser.parse_args()
    build(args.inventory.resolve(),args.replacements.resolve(),args.out,args.report,args.source,args.check_only,args.allow_file_growth)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except (BuildError,OSError,KeyError,TypeError,ValueError) as exc:
        raise SystemExit(str(exc))
