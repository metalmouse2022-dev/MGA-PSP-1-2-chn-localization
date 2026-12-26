"""Explicit ULJM05001 ZAR-at-EOF ISO layout; fixed builder stays unchanged.

Only named stage/_zar files may relocate. Old extents remain byte-exact.
This module validates structure/content, not possible hard-coded runtime LBAs.
Production use defaults to source-bound probe evidence. The specifically named
user runtime waiver is a separate explicit path, never a passed runtime test.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import sys
import time

import pycdlib
from acd1_archives import decode_zar, parse_dar
from acd1_build_iso import (EXPECTED_SOURCE_SHA256, CHUNK, file_hash,
                           inspect_growth_layout, read_file_hash, check_interval)

ROOT=Path(__file__).resolve().parents[1]
SECTOR=2048
STAGE_ZAR=re.compile(r'/PSP_GAME/USRDIR/stage/[A-Za-z0-9_]+/_zar')
PROBE_PATHS={f'/PSP_GAME/USRDIR/stage/{stage}/_zar' for stage in ['com','title','prologue','st00']}
NAMED_RUNTIME_WAIVER=ROOT/'reports/iso-relocation-runtime-waiver-v001.json'


class RelocationError(ValueError):
    pass


def require(condition,message):
    if not condition:raise RelocationError(message)


def align(value):return (value+SECTOR-1)//SECTOR*SECTOR
def sha(data):return hashlib.sha256(data).hexdigest()
def read_json(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def target_record_owners(path,entry,identifier,records,occupied):
    """Refuse ambiguous ownership, shared data, extended or multi-extent files."""
    start=entry['lba']*SECTOR;end=start+entry['size']
    require(entry['size']>0,'Zero-sized ZAR source relocation is unsupported')
    for span in occupied:
        if span['kind']=='file' and span['path']==path:continue
        require(not(start<span['end'] and span['start']<end),f'{path}: source extent overlaps another owner/structure')
    owners=[r for r in records if not r['flags']&2 and r['extent']==entry['lba']]
    require(owners,f'{path}: raw file directory owner missing')
    expected_parent=str(PurePosixPath(path).parent)
    require(all(r['identifier']==identifier and r['directory']==expected_parent for r in owners),
            f'{path}: unknown shared extent or filename alias')
    require(len({r['offset'] for r in owners})==len(owners),'Repeated raw directory owner')
    for owner in owners:
        require(owner['size']==entry['size'] and not owner['flags']&128 and
                not(owner['xattr'] or owner['unit'] or owner['gap']),
                f'{path}: unsupported multi-extent/interleaved/extended owner')
    return owners


def production_runtime_proof(path):
    """Require a successful run of the exact unchanged-payload four-ZAR probe."""
    require(path is not None and Path(path).is_file(),'Production relocation requires --runtime-proof from the unchanged-payload layout probe')
    path=Path(path).resolve();proof=read_json(path)
    require(proof.get('schema')=='acd1-iso-relocation-runtime-v1' and
            proof.get('source_iso_sha256')==EXPECTED_SOURCE_SHA256 and proof.get('passed') is True,
            'Unexpected/unpassed relocation runtime proof')
    for key in ['cold_boot','normal_new_game','prologue_reached','tutorial_or_first_battle_reached']:
        require(proof.get(key) is True,f'Relocation runtime proof is missing {key}')
    static_path=Path(proof['probe_iso_report_path'])
    if not static_path.is_absolute():static_path=ROOT/static_path
    static_path=static_path.resolve();static=read_json(static_path)
    require(file_hash(static_path)==proof['probe_iso_report_sha256'],'Probe static report hash differs from runtime evidence')
    require(static.get('schema')=='acd1-iso-append-layout-v1' and static.get('purpose')=='layout_probe'
            and static.get('source_sha256')==EXPECTED_SOURCE_SHA256 and static.get('passed') is True,
            'Runtime proof does not identify a passed original-payload layout probe')
    require(static.get('output_sha256')==proof['probe_iso_sha256'],'Runtime proof identifies a different probe ISO')
    relocated=static['relocations']
    require({r['iso_path'] for r in relocated}==PROBE_PATHS and all(r['original_sha256']==r['replacement_sha256'] for r in relocated),
            'Runtime gate requires exactly four unchanged original ZAR payloads')
    require(static['checks'].get('source_unchanged') is True and static['checks'].get('all_files_pycdlib_readback') is True
            and static['checks'].get('source_prefix_outside_allowed_fields_identical') is True,
            'Probe static report lacks complete source/readback checks')
    return dict(path=str(path),sha256=file_hash(path),probe_iso_sha256=proof['probe_iso_sha256'],
                probe_static_report=str(static_path),probe_static_report_sha256=file_hash(static_path),
                authorization_type='bounded_runtime_evidence',user_waived=False,
                runtime_passed=True,runtime_validation='bounded_original_payload_probe_completed',
                limitation='Cold boot/prologue/tutorial probe is bounded runtime evidence, not proof of all possible LBA consumers')


def production_runtime_waiver(path):
    """Honor this project's named user instruction without inventing a pass."""
    require(path is not None and Path(path).is_file(),'Explicit named runtime waiver file required')
    path=Path(path).resolve()
    require(path==NAMED_RUNTIME_WAIVER.resolve(),'Only the specifically named project runtime waiver is authorized')
    waiver=read_json(path)
    require(waiver.get('schema')=='acd1-iso-relocation-runtime-waiver-v1' and
            waiver.get('user_instruction')=='不用测试，直接推进' and
            waiver.get('authorized_continue_without_runtime_test') is True,
            'Runtime waiver lacks the exact explicit user authorization')
    require(waiver.get('source_iso_sha256')==EXPECTED_SOURCE_SHA256 and
            waiver.get('runtime_validation')=='not_completed_user_requested_skip' and
            waiver.get('runtime_passed') is False and waiver.get('passed') is not True,
            'Runtime waiver must remain source-bound and explicitly unpassed')
    static_path=Path(waiver['probe_iso_report_path'])
    if not static_path.is_absolute():static_path=ROOT/static_path
    static_path=static_path.resolve();static=read_json(static_path)
    require(static_path==(ROOT/'reports/iso-relocation-probe-v001.json').resolve(),
            'Runtime waiver is for another layout probe')
    require(file_hash(static_path)==waiver['probe_iso_report_sha256'] and
            static.get('schema')=='acd1-iso-append-layout-v1' and static.get('purpose')=='layout_probe' and
            static.get('source_sha256')==EXPECTED_SOURCE_SHA256 and static.get('passed') is True,
            'Runtime waiver does not match the passed static integrity report')
    require(static.get('output_sha256')==waiver['probe_iso_sha256'] and
            {r['iso_path'] for r in static['relocations']}==PROBE_PATHS and
            all(r['original_sha256']==r['replacement_sha256'] for r in static['relocations']),
            'Runtime waiver does not identify the unchanged-payload four-ZAR probe')
    require(static['checks'].get('source_unchanged') is True and static['checks'].get('all_files_pycdlib_readback') is True
            and static['checks'].get('source_prefix_outside_allowed_fields_identical') is True,
            'Runtime waiver cannot bypass static data integrity requirements')
    return dict(authorization_type='named_user_runtime_waiver',user_waived=True,
        waiver_path=str(path),waiver_sha256=file_hash(path),user_instruction=waiver['user_instruction'],
        authorized_continue_without_runtime_test=True,runtime_passed=False,
        runtime_validation='not_completed_user_requested_skip',
        probe_iso_sha256=waiver['probe_iso_sha256'],probe_static_report=str(static_path),
        probe_static_report_sha256=file_hash(static_path),partial_observation=waiver.get('partial_observation'),
        limitation='Runtime validation was not completed. The user explicitly requested no further runtime testing; static build-integrity checks remain required.')


def production_runtime_authorization(runtime_proof=None,runtime_waiver=None):
    return production_runtime_waiver(runtime_waiver) if runtime_waiver is not None else production_runtime_proof(runtime_proof)


def prepare(inventory_path,manifest_path,*,relocate_paths=None,purpose='layout_probe',runtime_proof=None,runtime_waiver=None):
    inventory_path=Path(inventory_path).resolve();manifest_path=Path(manifest_path).resolve()
    inv=read_json(inventory_path);manifest=read_json(manifest_path)
    require(inv.get('schema')=='acd1-source-inventory-v1' and inv.get('source_sha256')==EXPECTED_SOURCE_SHA256
            and inv.get('metadata',{}).get('DISC_ID')=='ULJM05001' and inv.get('metadata',{}).get('DISC_VERSION')=='1.02',
            'Relocation is bound to the verified ULJM05001/1.02 inventory')
    require(manifest.get('source_sha256')==EXPECTED_SOURCE_SHA256,'Manifest source hash differs')
    require(inv.get('sector_size')==SECTOR and inv['source_size']%SECTOR==0,'Only verified2048-sector aligned source supported')
    source=Path(inv['source']).resolve()
    require(source.stat().st_size==inv['source_size'] and file_hash(source)==EXPECTED_SOURCE_SHA256,'Source ISO size/hash differs')
    specs=manifest.get('replacements')
    require(isinstance(specs,dict) and specs,'Nonempty explicit replacement manifest required')
    require(all(STAGE_ZAR.fullmatch(p) for p in specs),'Only stage/_zar replacements may use this layout path')
    relocated=set(specs) if relocate_paths is None else set(relocate_paths)
    require(relocated and relocated<=set(specs),'Explicit relocation paths must be a nonempty subset of replacements')
    require(purpose in ['layout_probe','production'],'Unexpected build purpose')
    proof=production_runtime_authorization(runtime_proof,runtime_waiver) if purpose=='production' else None
    require(purpose=='production' or runtime_waiver is None,'The named waiver authorizes production continuation, not another runtime probe')
    if purpose=='layout_probe':require(set(specs)==relocated==PROBE_PATHS,'Layout probe must relocate exactly com/title/prologue/st00')
    entries={r['path']:r for r in inv['files']}
    require(len(entries)==len(inv['files'])==283 and set(specs)<=set(entries),'Inventory file set/target membership differs')
    iso=pycdlib.PyCdlib();items=[];pvd_update=None
    try:
        iso.open(str(source));occupied,records=inspect_growth_layout(source,iso)
        require(all(s['end']<=inv['source_size'] for s in occupied),'Source occupied structure outside physical ISO')
        # Reject unknown tree ownership before allowing any directory rewrite.
        for r in records:
            if not r['flags']&2:
                require(not r['flags']&128 and not(r['xattr'] or r['unit'] or r['gap']),
                        'Source tree has unsupported multi-extent/interleaved/extended file records')
        source_files=sorted((s for s in occupied if s['kind']=='file'),key=lambda s:s['start'])
        for a,b in zip(source_files,source_files[1:]):require(a['end']<=b['start'],'Source has overlapping/shared file extents')
        pvd=[]
        with source.open('rb') as raw:
            for span in occupied:
                if span['kind']!='descriptor':continue
                raw.seek(span['start']);data=raw.read(SECTOR)
                if data[0]==1:
                    le=struct.unpack_from('<I',data,80)[0];be=struct.unpack_from('>I',data,84)[0]
                    require(le==be,'Source PVD volume-space LE/BE differ')
                    pvd.append(dict(offset=span['start']+80,old_sectors=le,original_hex=data[80:88].hex()))
        require(len(pvd)==1,'Exactly one primary ISO9660 tree/volume descriptor required')
        cursor=inv['source_size']
        for path,spec in sorted(specs.items()):
            require(isinstance(spec,dict) and isinstance(spec.get('path'),str),'Bounded replacement object with path required')
            replacement=Path(spec['path'])
            if not replacement.is_absolute():replacement=manifest_path.parent/replacement
            replacement=replacement.resolve();payload=replacement.read_bytes();entry=entries[path]
            require(replacement!=source and not os.path.samefile(replacement,source),'Replacement cannot be source ISO')
            require(spec.get('new_size')==len(payload) and isinstance(spec.get('max_size'),int)
                    and len(payload)<=spec['max_size'],'Replacement new_size/max_size differs or is unbounded')
            require(0<len(payload)<=0xffffffff,'Replacement length outside ISO9660 u32')
            parse_dar(decode_zar(payload))
            record=iso.get_record(iso_path=path)
            require(record.extent_location()==entry['lba'] and record.data_length==entry['size'],'Source file LBA/length differs from inventory')
            original_hash,count=read_file_hash(iso,path)
            require(original_hash==entry['sha256'] and count==entry['size'],'Source member hash differs from inventory')
            owners=target_record_owners(path,entry,record.file_identifier(),records,occupied)
            start=entry['lba']*SECTOR;end=start+entry['size'];updates=[]
            if path in relocated:
                offset=align(cursor);new_lba=offset//SECTOR;cursor=align(offset+len(payload))
                require(new_lba<=0xffffffff,'Appended file LBA exceeds u32')
                layout='append_eof';capacity=None
                if purpose=='layout_probe':require(sha(payload)==original_hash and len(payload)==entry['size'],'Layout probe payload must remain byte-identical to original ZAR')
            else:
                offset=start;new_lba=entry['lba'];layout='inplace';capacity=entry['size']
                if len(payload)>entry['size']:
                    candidates=[s['start'] for s in occupied if s['start']>=end]
                    capacity=min(candidates,default=inv['source_size'])-start
                    with source.open('rb') as raw:raw.seek(end);gap=raw.read(len(payload)-entry['size'])
                    require(len(gap)==len(payload)-entry['size'] and not any(gap),'Inplace growth needs verified zero unused padding')
                require(len(payload)<=capacity and spec['max_size']<=capacity,'Inplace replacement exceeds bounded original capacity')
                require(offset+len(payload)<=inv['source_size'],'Inplace target crosses original EOF')
            for owner in owners:
                if path in relocated:
                    field_offset=owner['offset']+2
                    before=struct.pack('<I',entry['lba'])+struct.pack('>I',entry['lba'])+struct.pack('<I',entry['size'])+struct.pack('>I',entry['size'])
                    after=struct.pack('<I',new_lba)+struct.pack('>I',new_lba)+struct.pack('<I',len(payload))+struct.pack('>I',len(payload))
                elif len(payload)!=entry['size']:
                    field_offset=owner['offset']+10
                    before=struct.pack('<I',entry['size'])+struct.pack('>I',entry['size'])
                    after=struct.pack('<I',len(payload))+struct.pack('>I',len(payload))
                else:continue
                updates.append(dict(offset=field_offset,original_hex=before.hex(),replacement_hex=after.hex(),directory=owner['directory']))
            items.append(dict(iso_path=path,layout=layout,replacement=str(replacement),size=len(payload),
                original_lba=entry['lba'],new_lba=new_lba,offset=offset,original_size=entry['size'],
                original_sha256=original_hash,replacement_sha256=sha(payload),declared_max_size=spec['max_size'],
                inplace_capacity=capacity,append_end=offset+len(payload) if layout=='append_eof' else None,
                aligned_end=align(offset+len(payload)) if layout=='append_eof' else None,directory_updates=updates))
        new_size=align(cursor);require(new_size>inv['source_size'] and new_size//SECTOR<=0xffffffff,'Appended volume size invalid')
        pvd_update=dict(pvd[0],new_sectors=new_size//SECTOR,
            replacement_hex=(struct.pack('<I',new_size//SECTOR)+struct.pack('>I',new_size//SECTOR)).hex())
        return source,inv,items,pvd_update,new_size,proof
    finally:iso.close()


def build(inventory_path,manifest_path,output,report_path,*,relocate_paths=None,purpose='layout_probe',runtime_proof=None,runtime_waiver=None,check_only=False):
    started=time.monotonic();inventory_path=Path(inventory_path).resolve();manifest_path=Path(manifest_path).resolve()
    source,inv,items,pvd,new_size,proof=prepare(inventory_path,manifest_path,relocate_paths=relocate_paths,purpose=purpose,runtime_proof=runtime_proof,runtime_waiver=runtime_waiver)
    waived=bool(proof and proof.get('user_waived'))
    report=dict(schema='acd1-iso-append-layout-v1',purpose=purpose,source=str(source),source_sha256=EXPECTED_SOURCE_SHA256,
        source_size=inv['source_size'],output_size=new_size,inventory_sha256=file_hash(inventory_path),manifest_sha256=file_hash(manifest_path),
        relocations=[i for i in items if i['layout']=='append_eof'],inplace_replacements=[i for i in items if i['layout']=='inplace'],
        pvd_update=pvd,runtime_authorization=proof,
        runtime_proof=proof if proof and not waived else None,runtime_waiver=proof if waived else None,
        user_waived=waived,runtime_passed=False,
        runtime_validation='not_completed_user_requested_skip' if waived else 'not_run_by_this_offline_builder',
        passed_scope='offline_ISO_structure_and_content_integrity_only',
        limitation='ISO9660 structure/content checks only; output runtime is unverified, including possible undocumented LBA consumers')
    if check_only:
        report.update(preflight_passed=True,iso_generated=False)
        return report
    require(output is not None and report_path is not None,'New output/report paths required')
    output=Path(output).resolve();report_path=Path(report_path).resolve();partial=output.with_name(output.name+'.partial')
    for path in [output,partial,report_path]:
        require(path.is_relative_to(ROOT),'Generated output must stay in this project')
        require(not path.exists(),f'Output already exists; refusing overwrite: {path}')
        require(path not in [source,inventory_path,manifest_path] and path not in [Path(i['replacement']) for i in items],
                'Output collides with source/input')
    require(len({output,partial,report_path})==3,'Output/partial/report paths collide')
    output.parent.mkdir(parents=True,exist_ok=True);report_path.parent.mkdir(parents=True,exist_ok=True)
    with source.open('rb') as reader,partial.open('xb') as writer:shutil.copyfileobj(reader,writer,CHUNK)
    with partial.open('r+b') as target:
        for item in items:
            replacement=Path(item['replacement'])
            require(replacement.stat().st_size==item['size'] and file_hash(replacement)==item['replacement_sha256'],'Replacement changed after preflight')
            if item['layout']=='append_eof':
                target.seek(0,2);cursor=target.tell();require(cursor<=item['offset'],'Append target order/offset overlaps')
                target.write(bytes(item['offset']-cursor))
            else:target.seek(item['offset'])
            with replacement.open('rb') as reader:shutil.copyfileobj(reader,target,CHUNK)
            if item['layout']=='append_eof':target.write(bytes(item['aligned_end']-(item['offset']+item['size'])))
        target.seek(0,2);require(target.tell()==new_size,'Final appended size differs')
        for update in [u for item in items for u in item['directory_updates']]+[pvd]:
            before=bytes.fromhex(update['original_hex']);after=bytes.fromhex(update['replacement_hex'])
            target.seek(update['offset']);require(target.read(len(before))==before,'Source metadata changed before update')
            target.seek(update['offset']);target.write(after)
        target.flush();os.fsync(target.fileno())
    require(partial.stat().st_size==new_size,'Output physical size differs')
    updates=[u for item in items for u in item['directory_updates']]+[pvd]
    with partial.open('rb') as raw:
        for update in updates:
            raw.seek(update['offset']);require(raw.read(len(bytes.fromhex(update['replacement_hex'])))==bytes.fromhex(update['replacement_hex']),'Extent/length/PVD metadata readback differs')
    allowed=[(u['offset'],u['offset']+len(bytes.fromhex(u['replacement_hex']))) for u in updates]
    allowed += [(i['offset'],i['offset']+i['size']) for i in items if i['layout']=='inplace']
    allowed.sort();merged=[]
    for start,end in allowed:
        require(0<=start<=end<=inv['source_size'],'Allowed source-prefix range outside original ISO')
        if merged and start<=merged[-1][1]:merged[-1]=(merged[-1][0],max(end,merged[-1][1]))
        else:merged.append((start,end))
    scanned=0
    with source.open('rb') as a,partial.open('rb') as b:
        cursor=0
        for start,end in merged:check_interval(a,b,cursor,start);scanned+=start-cursor;cursor=end
        check_interval(a,b,cursor,inv['source_size']);scanned+=inv['source_size']-cursor
    appended=[]
    with partial.open('rb') as raw:
        cursor=inv['source_size']
        for item in report['relocations']:
            raw.seek(cursor);gap=raw.read(item['offset']-cursor);require(not any(gap),'Nonzero leading append padding')
            raw.seek(item['offset']);payload=raw.read(item['size']);require(len(payload)==item['size'] and sha(payload)==item['replacement_sha256'],'Appended payload differs')
            padding=raw.read(item['aligned_end']-(item['offset']+item['size']));require(not any(padding),'Nonzero appended alignment padding')
            raw.seek(item['original_lba']*SECTOR);old=raw.read(item['original_size']);require(sha(old)==item['original_sha256'],'Old relocated extent data changed')
            appended.append(dict(iso_path=item['iso_path'],payload_sha256=sha(payload),leading_zero_bytes=len(gap),trailing_zero_bytes=len(padding),old_extent_preserved=True))
            cursor=item['aligned_end']
        require(cursor==new_size,'Unexplained appended area outside target payloads/zero alignment')
    patches={i['iso_path']:i for i in items};files=[];iso=pycdlib.PyCdlib()
    try:
        iso.open(str(partial))
        actual_paths={d.rstrip('/')+'/'+name for d,_,names in iso.walk(iso_path='/') for name in names}
        require(actual_paths=={r['path'] for r in inv['files']},'Output ISO file set changed')
        occupied,_=inspect_growth_layout(partial,iso)
        require(all(s['end']<=new_size for s in occupied),'Output occupied structure outside physical EOF')
        for entry in inv['files']:
            path=entry['path'];item=patches.get(path);record=iso.get_record(iso_path=path)
            expected_lba=item['new_lba'] if item else entry['lba'];expected_size=item['size'] if item else entry['size'];expected_sha=item['replacement_sha256'] if item else entry['sha256']
            require(record.extent_location()==expected_lba and record.data_length==expected_size,'Output file extent/size differs')
            actual_sha,size=read_file_hash(iso,path);require(size==expected_size and actual_sha==expected_sha,f'{path}: independent output readback differs')
            files.append(dict(path=path,lba=expected_lba,size=size,sha256=actual_sha,layout=item['layout'] if item else 'unchanged'))
    finally:iso.close()
    require(file_hash(source)==EXPECTED_SOURCE_SHA256,'Source ISO changed during relocation build')
    report.update(output=str(output),output_sha256=file_hash(partial),source_sha256_after=EXPECTED_SOURCE_SHA256,
        passed=True,iso_generated=True,files=files,append_checks=appended,allowed_source_prefix_regions=merged,
        checks=dict(expected=283,scanned=len(files),skipped=0,failed=0,all_files_pycdlib_readback=True,
            source_prefix_outside_allowed_fields_identical=True,source_prefix_bytes_compared=scanned,
            all_relocated_old_extents_preserved=True,appended_area_only_target_payloads_and_zero_alignment=True,
            directory_extent_and_length_both_endian_verified=True,pvd_volume_space_both_endian_matches_physical_size=True,
            directory_and_path_table_positions_unchanged=True,source_unchanged=True),elapsed_seconds=round(time.monotonic()-started,2))
    partial.rename(output)
    with report_path.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2);stream.write('\n')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--inventory',type=Path,required=True);p.add_argument('--replacements',type=Path,required=True)
    p.add_argument('--out',type=Path);p.add_argument('--report',type=Path);p.add_argument('--purpose',choices=['layout_probe','production'],required=True)
    p.add_argument('--relocate',action='append',help='Repeated explicit ISO path; omitted relocates every replacement')
    p.add_argument('--runtime-proof',type=Path)
    p.add_argument('--runtime-waiver',type=Path,help='Explicit named user waiver; runtime remains not completed and unpassed')
    p.add_argument('--check-only',action='store_true');a=p.parse_args()
    try:
        result=build(a.inventory,a.replacements,a.out,a.report,relocate_paths=a.relocate,purpose=a.purpose,runtime_proof=a.runtime_proof,runtime_waiver=a.runtime_waiver,check_only=a.check_only)
        print(json.dumps({k:result.get(k) for k in ['output','output_sha256','output_size','passed','preflight_passed','iso_generated','checks']},ensure_ascii=False))
    except (OSError,KeyError,TypeError,ValueError) as error:raise SystemExit(f'Append-layout build refused: {error}')


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');sys.stderr.reconfigure(encoding='utf-8');main()
