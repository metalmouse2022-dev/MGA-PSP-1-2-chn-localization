# Adapted for ULJM05001 from hanhua-gongcheng/scripts/mgacid2/archives.py; 2026-11-06.
"""ULJM-05001 ZAR/DAR analysis and conservative reinjection.

Fixed replacements preserve all unknown bytes. Explicit resized replacements
are limited to this source's top-level GCX/localfont and zero-alignment layout.
Container relocation checks do not establish engine/runtime compatibility.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path, PurePosixPath
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
SOURCE_STAGES = ROOT / 'work/source/iso/PSP_GAME/USRDIR/stage'


class FormatError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def align(value: int, boundary: int) -> int:
    return (value + boundary - 1) & ~(boundary - 1)


@dataclass(frozen=True)
class DarEntry:
    name: str
    record_offset: int
    size_offset: int
    payload_offset: int
    size: int
    header: bytes
    data: bytes
    separator: bytes


@dataclass(frozen=True)
class DarArchive:
    raw: bytes
    entries: tuple[DarEntry, ...]

    def rebuild(self, replacements: dict[str, bytes] | None = None) -> bytes:
        replacements = replacements or {}
        names = [entry.name for entry in self.entries]
        unknown = set(replacements) - set(names)
        if unknown:
            raise FormatError(f'Unknown DAR members: {sorted(unknown)}')
        if replacements and len(set(names)) != len(names):
            raise FormatError('Ambiguous duplicate DAR names; replace by a verified unique owner first')
        chunks = [self.raw[:4]]
        for entry in self.entries:
            payload = replacements.get(entry.name, entry.data)
            if len(payload) != entry.size:
                raise FormatError(f'{entry.name}: fixed slot {entry.size}, got {len(payload)}; no truncation or implicit padding')
            chunks.extend((entry.header, payload, entry.separator))
        result = b''.join(chunks)
        if len(result) != len(self.raw):
            raise FormatError('DAR rebuild changed archive size')
        return result


def parse_dar(data: bytes) -> DarArchive:
    if len(data) < 4:
        raise FormatError('DAR count truncated')
    count = struct.unpack_from('<I', data)[0]
    if count > (len(data) - 4) // 8:
        raise FormatError('DAR count cannot fit in available bytes')
    entries = []
    pos = 4
    for index in range(count):
        record = pos
        end_name = data.find(b'\0', pos)
        if end_name < 0:
            raise FormatError(f'DAR member {index}: unterminated name')
        try:
            name = data[pos:end_name].decode('ascii')
        except UnicodeDecodeError as exc:
            raise FormatError(f'DAR member {index}: non-ASCII name') from exc
        if not name:
            raise FormatError(f'DAR member {index}: empty name')
        size_offset = align(end_name + 1, 4)
        if size_offset + 4 > len(data):
            raise FormatError(f'{name}: size field truncated')
        size = struct.unpack_from('<I', data, size_offset)[0]
        start = align(size_offset + 4, 16)
        end = start + size
        if end >= len(data):
            raise FormatError(f'{name}: payload/separator outside archive')
        if data[end] != 0:
            raise FormatError(f'{name}: missing one-byte post-payload separator')
        entries.append(DarEntry(name, record, size_offset, start, size,
                                data[record:start], data[start:end], data[end:end+1]))
        pos = end + 1
    if pos != len(data):
        raise FormatError(f'DAR consumed {pos} of {len(data)} bytes; unexplained tail rejected')
    return DarArchive(data, tuple(entries))


def decode_zar(data: bytes, max_unpacked: int = 512 << 20) -> bytes:
    if len(data) < 6:
        raise FormatError('ZAR header/stream truncated')
    size = struct.unpack_from('<I', data)[0]
    if size > max_unpacked:
        raise FormatError(f'ZAR declared size {size} exceeds limit {max_unpacked}')
    dec = zlib.decompressobj()
    try:
        payload = dec.decompress(data[4:], size + 1)
    except zlib.error as exc:
        raise FormatError(f'Invalid ZAR zlib stream: {exc}') from exc
    if not dec.eof or dec.unconsumed_tail or dec.unused_data:
        raise FormatError('ZAR stream has no EOF, exceeds declaration, or contains unexplained trailing bytes')
    if len(payload) != size:
        raise FormatError(f'ZAR declares {size} bytes, decoded {len(payload)}')
    return payload


def encode_zar(payload: bytes, level: int = 6) -> bytes:
    if len(payload) > 0xffffffff:
        raise FormatError('ZAR uncompressed size does not fit u32')
    return struct.pack('<I', len(payload)) + zlib.compress(payload, level)


def replace_path(data: bytes, member_path: tuple[str, ...], payload: bytes) -> bytes:
    if not member_path:
        raise FormatError('Empty member path')
    archive = parse_dar(data)
    name = member_path[0]
    found = [entry for entry in archive.entries if entry.name == name]
    if len(found) != 1:
        raise FormatError(f'Member {name!r} occurs {len(found)} times')
    replacement = payload if len(member_path) == 1 else replace_path(found[0].data, member_path[1:], payload)
    return archive.rebuild({name: replacement})


def rebuild_resized(data: bytes, replacements: dict[str, bytes]) -> tuple[bytes, list[dict]]:
    """Resize only verified top-level GCX/FCX members; return bytes and deltas.

    This deliberately does not relocate QAR data or edit nested DAR consumers.
    Callers still own GCX offsets/references and the outer ZAR/ISO capacity gate.
    """
    archive = parse_dar(data)
    allowed = {'scenerio.gcx', 'localfont.fcx'}
    if not set(replacements).issubset(allowed):
        raise FormatError('Resizing is limited to top-level scenerio.gcx / localfont.fcx')
    names = [entry.name for entry in archive.entries]
    if len(set(names)) != len(names) or not set(replacements).issubset(names):
        raise FormatError('Resized DAR replacement is missing or ambiguous')
    # No offset directory exists in this DAR: each next record follows its
    # preceding payload plus the required separator and absolute alignment.
    # Preserve unknown header contents by refusing nonzero alignment padding;
    # never normalize unknown bytes during a resized experimental build.
    for entry in archive.entries:
        name_end = len(entry.name.encode('ascii')) + 1
        size_at = entry.size_offset-entry.record_offset
        if any(entry.header[name_end:size_at]) or any(entry.header[size_at+4:]):
            raise FormatError(f'{entry.name}: nonzero DAR header padding prevents safe resizing')
    cnf = next((entry.data for entry in archive.entries if entry.name=='data.cnf'), None)
    if cnf is None or not all(name.encode('ascii') in cnf.splitlines() for name in replacements):
        raise FormatError('Resized members must have explicit name-based data.cnf owners')
    output = bytearray(data[:4])
    layout = []
    for entry in archive.entries:
        payload = replacements.get(entry.name,entry.data)
        if len(payload) > 0xffffffff:
            raise FormatError(f'{entry.name}: resized member exceeds u32')
        record_offset = len(output)
        output.extend(entry.name.encode('ascii')+b'\0')
        output.extend(bytes(align(len(output),4)-len(output)))
        output.extend(struct.pack('<I',len(payload)))
        output.extend(bytes(align(len(output),16)-len(output)))
        payload_offset = len(output)
        output.extend(payload)
        output.extend(entry.separator)
        layout.append(dict(name=entry.name, old_size=entry.size,new_size=len(payload),
                           old_record_offset=entry.record_offset,new_record_offset=record_offset,
                           old_payload_offset=entry.payload_offset,new_payload_offset=payload_offset,
                           offset_delta=payload_offset-entry.payload_offset,
                           payload_modified=payload != entry.data,
                           payload_sha256=sha256(payload)))
    result = bytes(output)
    reread = parse_dar(result)
    for old,new in zip(archive.entries,reread.entries):
        if old.name != new.name or new.data != replacements.get(old.name,old.data):
            raise FormatError('Resized DAR member readback mismatch')
    return result, layout


def replacement_path_resized(data: bytes, member_path: tuple[str, ...], payload: bytes) -> tuple[bytes, list[dict]]:
    if len(member_path) != 1:
        raise FormatError('Nested DAR relocation is not verified; resizing accepts one top-level member only')
    return rebuild_resized(data,{member_path[0]:payload})


# Keep the spelling parallel to replace_path for callers that prefer it.
replace_path_resized = replacement_path_resized


def safe_child(directory: Path, name: str) -> Path:
    path = PurePosixPath(name.replace('\\', '/'))
    if path.is_absolute() or any(part in ('..', '') or ':' in part for part in path.parts):
        raise FormatError(f'Unsafe extraction path {name!r}')
    target = directory.joinpath(*path.parts)
    if not target.resolve().is_relative_to(directory.resolve()):
        raise FormatError(f'Extraction escaped target: {name!r}')
    return target


def write_immutable(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise FormatError(f'Existing file differs; refusing overwrite: {path}')
    else:
        path.write_bytes(data)


def nested_archives(data: bytes, label: str, depth: int = 0):
    if depth > 8:
        raise FormatError('Nested DAR depth exceeds limit')
    archive = parse_dar(data)
    yield label, archive
    for entry in archive.entries:
        if entry.name.lower().endswith('.dar'):
            yield from nested_archives(entry.data, label + '::' + entry.name, depth + 1)


def extract_all(source: Path, target: Path):
    sources = sorted(source.glob('*/_zar'))
    if not sources:
        raise FormatError(f'No ZAR inputs found in {source}')
    count = 0
    members = 0
    for path in sources:
        unpacked = decode_zar(path.read_bytes())
        for label, archive in nested_archives(unpacked, path.parent.name):
            # Keep raw top-level .dar files apart from their extraction folders.
            parts = label.split('::')
            directory = target.joinpath(*parts) if len(parts) > 1 else target / parts[0] / '_top'
            for entry in archive.entries:
                write_immutable(safe_child(directory, entry.name), entry.data)
                members += 1
            count += 1
    print(json.dumps(dict(stages=len(sources), dar_archives=count, extracted_members=members,
                          target=str(target.resolve())), ensure_ascii=False))


def verify_all(source: Path, report_path: Path, sample_stages: list[str] | None = None):
    all_sources = sorted(source.glob('*/_zar'))
    if not all_sources:
        raise FormatError(f'No ZAR inputs found in {source}')
    if sample_stages:
        if len(set(sample_stages)) != len(sample_stages):
            raise FormatError('Duplicate representative stages')
        actual = {path.parent.name:path for path in all_sources}
        if set(sample_stages)-actual.keys():
            raise FormatError('Unknown representative stage')
        sources = [actual[name] for name in sample_stages]
    else:
        sources = all_sources
    result = dict(expected=len(sources), scanned=0, skipped=0, failed=0,
                  zlib_runtime=zlib.ZLIB_RUNTIME_VERSION, zar=[], dar=[],
                  limitation='Offline container/layout verification only; no emulator or real-device execution.')
    for path in sources:
        row = dict(stage=path.parent.name)
        try:
            original = path.read_bytes()
            unpacked = decode_zar(original)
            repacked = encode_zar(unpacked)
            # The complete decoded byte stream must match; compression may differ.
            check = decode_zar(repacked)
            if check != unpacked:
                raise FormatError('Recompressed ZAR changes uncompressed bytes')
            if zlib.decompress(repacked[4:]) != unpacked or struct.unpack_from('<I',repacked)[0] != len(unpacked):
                raise FormatError('Independent zlib/header check differs')
            row.update(source_size=len(original), unpacked_size=len(unpacked),
                       repacked_size=len(repacked), source_sha256=sha256(original),
                       unpacked_sha256=sha256(unpacked), repacked_sha256=sha256(repacked),
                       compressed_identical=original == repacked,
                       decoded_identical=True, eof_and_no_trailing_bytes=True)
            for label, archive in nested_archives(unpacked, path.parent.name):
                rebuilt = archive.rebuild()
                if rebuilt != archive.raw:
                    raise FormatError(f'{label}: raw DAR rebuild differs')
                reread = parse_dar(rebuilt)
                if [(e.name,e.payload_offset,e.data) for e in reread.entries] != [(e.name,e.payload_offset,e.data) for e in archive.entries]:
                    raise FormatError(f'{label}: DAR reread differs')
                result['dar'].append(dict(path=label, size=len(archive.raw), members=len(archive.entries),
                                           sha256=sha256(archive.raw),
                                           byte_identical_rebuild=True, full_consumption=True,
                                           padding_nonzero_bytes=sum(
                                               sum(x != 0 for x in e.header[len(e.name)+1:e.size_offset-e.record_offset])
                                               + sum(x != 0 for x in e.header[e.size_offset-e.record_offset+4:])
                                               for e in archive.entries)))
            row['passed'] = True
        except (FormatError, OSError) as exc:
            row['passed'] = False
            row['error'] = str(exc)
            result['failed'] += 1
        result['zar'].append(row)
        result['scanned'] += 1
    # Negative checks bind the builder's fail-closed behavior to a real member.
    probe_data = decode_zar(sources[0].read_bytes())
    probe_archive = parse_dar(probe_data)
    entry = probe_archive.entries[0]
    failures = {}
    for label, replacement in [('too_short',entry.data[:-1]), ('too_long',entry.data+b'X')]:
        try:
            probe_archive.rebuild({entry.name:replacement})
            failures[label] = False
        except FormatError:
            failures[label] = True
    mutated = bytes([entry.data[0] ^ 1]) + entry.data[1:]
    patch = probe_archive.rebuild({entry.name:mutated})
    outside = patch[:entry.payload_offset] == probe_data[:entry.payload_offset] and patch[entry.payload_offset+entry.size:] == probe_data[entry.payload_offset+entry.size:]
    changed = parse_dar(patch).entries[0].data == mutated
    failures.update(fixed_member_change_reread=changed, all_non_target_bytes_identical=outside)
    gcx_entry = next(entry for entry in probe_archive.entries if entry.name=='scenerio.gcx')
    resized,resized_layout = rebuild_resized(probe_data,{'scenerio.gcx':gcx_entry.data+b'\0'*16})
    resized_archive = parse_dar(resized)
    failures['resized_nonzero_offset_delta'] = any(row['offset_delta'] != 0 for row in resized_layout)
    failures['resized_non_target_payloads_identical'] = all(
        old.name == new.name and (old.name=='scenerio.gcx' or old.data==new.data)
        for old,new in zip(probe_archive.entries,resized_archive.entries))
    fcx_entry = next(entry for entry in probe_archive.entries if entry.name=='localfont.fcx')
    fcx_resized, fcx_layout = rebuild_resized(probe_data,{'localfont.fcx':fcx_entry.data+b'\0'*32})
    fcx_reread = parse_dar(fcx_resized)
    failures['localfont_resize_nonzero_delta'] = any(row['offset_delta'] != 0 for row in fcx_layout)
    failures['localfont_resize_opaque_payload_readback'] = next(e.data for e in fcx_reread.entries if e.name=='localfont.fcx') == fcx_entry.data+b'\0'*32
    failures['localfont_resize_non_target_payloads_identical'] = all(
        old.name==new.name and (old.name=='localfont.fcx' or old.data==new.data)
        for old,new in zip(probe_archive.entries,fcx_reread.entries))
    try:
        rebuild_resized(probe_data,{'cache.qar':b'X'})
        failures['resized_qar_rejected'] = False
    except FormatError:
        failures['resized_qar_rejected'] = True
    try:
        replacement_path_resized(probe_data,('cache.dar','anything'),b'X')
        failures['resized_nested_dar_rejected'] = False
    except FormatError:
        failures['resized_nested_dar_rejected'] = True
    for label, invalid in [('trailing_zar',sources[0].read_bytes()+b'\0'), ('truncated_zar',sources[0].read_bytes()[:-1]), ('trailing_dar',probe_data+b'\0')]:
        try:
            (parse_dar if label.endswith('dar') else decode_zar)(invalid)
            failures[label+'_rejected'] = False
        except FormatError:
            failures[label+'_rejected'] = True
    result['guard_checks'] = failures
    result['source_population'] = dict(expected=len(all_sources),scanned=len(sources),
        skipped=len(all_sources)-len(sources),failed=result['failed'],
        skipped_reason='Representative compression/regression sample; every DAR already checked by inventory scan' if sample_stages else None)
    result['sample_stages'] = [p.parent.name for p in sources]
    result['resize_test_limitation'] = 'Synthetic byte append tests exercise DAR relocation only; appended payloads are not claimed to be valid GCX/FCX or runnable game resources.'
    result['passed'] = result['failed'] == 0 and all(failures.values())
    result['summary'] = dict(zar_count=len(result['zar']), dar_count=len(result['dar']),
                             dar_members=sum(r['members'] for r in result['dar']),
                             zar_compressed_identical=sum(r.get('compressed_identical',False) for r in result['zar']))
    write_immutable(report_path,(json.dumps(result,ensure_ascii=False,indent=2)+'\n').encode('utf-8'))
    print(json.dumps({k:v for k,v in result.items() if k not in ('zar','dar')},ensure_ascii=False,indent=2))
    if not result['passed']:
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('extract','verify'):
        item = sub.add_parser(name)
        item.add_argument('--source',type=Path,required=True)
        if name == 'extract':
            item.add_argument('--out',type=Path,required=True)
        else:
            item.add_argument('--report',type=Path,required=True)
            item.add_argument('--sample-stages',help='Comma-separated representative stage names; omitted means all inputs')
    patch = sub.add_parser('patch',help='Replace an exact-size member; nested names separated by ::')
    patch.add_argument('--source',type=Path,required=True)
    patch.add_argument('--format',choices=('dar','zar'),required=True)
    patch.add_argument('--member',required=True)
    patch.add_argument('--replacement',type=Path,required=True)
    patch.add_argument('--out',type=Path,required=True)
    patch.add_argument('--allow-member-resize',action='store_true',help='Explicit top-level scenerio.gcx/localfont.fcx relocation experiment; does not certify runtime behavior')
    args = parser.parse_args()
    if args.command == 'extract':
        extract_all(args.source,args.out)
    elif args.command == 'verify':
        verify_all(args.source,args.report,args.sample_stages.split(',') if args.sample_stages else None)
    else:
        if args.source.resolve() == args.out.resolve():
            raise FormatError('Output must be a separate working copy')
        raw = args.source.read_bytes()
        unpacked = decode_zar(raw) if args.format == 'zar' else raw
        if args.allow_member_resize:
            changed,layout = replace_path_resized(unpacked,tuple(args.member.split('::')),args.replacement.read_bytes())
        else:
            changed = replace_path(unpacked,tuple(args.member.split('::')),args.replacement.read_bytes())
        output = encode_zar(changed) if args.format == 'zar' else changed
        if args.format == 'zar' and decode_zar(output) != changed:
            raise FormatError('Output ZAR readback failed')
        write_immutable(args.out,output)
        print(json.dumps(dict(output=str(args.out.resolve()),size=len(output),sha256=sha256(output))))


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        main()
    except (FormatError,OSError) as exc:
        raise SystemExit(str(exc))
