"""Reviewed-only, source-bound ULJM05001 full text assembly; never calls an API.

Fixed resource slots, protected raw spans, original English/symbols and opaque
tails are preserved.  --check-only may budget an incomplete reviewed set, but
it never creates game resources or an ISO and never claims full coverage.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import struct
import sys

from acd1_archives import decode_zar, encode_zar, parse_dar, rebuild_resized
from acd1_build_iso import build as build_iso, EXPECTED_SOURCE_SHA256, file_hash
from acd1_codec import pad_resource_text, resource_text_layout, local_index, tokenize
from acd1_font_budget import encode_local_index
from acd1_fonts import font_model, NoFontError, DEFAULT_FONTS
from acd1_gcx_resources import GcxResources
from acd1_translation_contract import (ContractError, validate, encoded_sizes,
                                       encoding_plan, TOKEN_RE)

ROOT = Path(__file__).resolve().parents[1]


class FullBuildError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise FullBuildError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def read_jsonl(path):
    values = []
    with Path(path).open(encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            if not line.strip():
                continue
            value = json.loads(line)
            require(isinstance(value, dict), f'{path}:{number}: JSON object required')
            values.append(value)
    return values


def write_new(path, data):
    path = Path(path)
    require(path.resolve().is_relative_to(ROOT), 'Generated output must stay within this project')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(data)


def write_json(path, value):
    write_new(path, (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode('utf-8'))


def load_inputs(rows_path):
    """Bind the complete production rows/preserve partition to frozen prep."""
    rows_path = Path(rows_path).resolve()
    summary_path = rows_path.parent/'summary.json'
    summary = read_json(summary_path)
    require(summary.get('schema') == 'acd1-translation-input-summary-v1', 'Unexpected input summary schema')
    require(summary.get('TEST_ONLY') is False, 'TEST_ONLY preparation cannot make a full build')
    require(sha(rows_path.read_bytes()) == summary['input_sha256'], 'Frozen input.jsonl SHA-256 differs')
    prep = Path(summary['prep_dir'])
    if not prep.is_absolute():
        prep = ROOT/prep
    prep = prep.resolve()
    prep_summary = read_json(prep/'summary.json')
    require(prep_summary.get('source_iso_sha256') == EXPECTED_SOURCE_SHA256, 'Preparation belongs to another ISO')
    require(not prep_summary.get('pending_ocr_unique'), 'Production source OCR is incomplete')
    records_path = prep/'source-records.jsonl'
    require(sha(records_path.read_bytes()) == prep_summary['source_records_sha256'], 'Frozen source records SHA-256 differs')
    records_list = read_jsonl(records_path)
    records = {r['record_id']: r for r in records_list}
    require(len(records) == len(records_list) == summary['source_slots'] == 60420, 'Source record coverage/cardinality differs')
    rows_list = read_jsonl(rows_path)
    rows = {r['unit_id']: r for r in rows_list}
    require(len(rows) == len(rows_list) == summary['counts']['input_units'], 'Input unit IDs/count differ')
    preserved = read_jsonl(rows_path.parent/'preserve-original.jsonl')
    blocked = read_jsonl(rows_path.parent/'blocked.jsonl')
    seen = set()
    for row in rows_list:
        require(row.get('TEST_ONLY') is False, 'TEST_ONLY row cannot enter production assembly')
        require(sha(row['source_text'].encode('utf-8')) == row['source_text_sha256'], 'Row source Unicode hash differs')
        # Validating the frozen source-shaped text verifies its integrity hash
        # without pretending it is a translated response (kana are permitted
        # only for the source, so the normal validator runs on reviewed output).
        canonical = {k:v for k,v in row.items() if k != 'contract_sha256'}
        require(sha(json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode('utf-8')) == row['contract_sha256'], 'Frozen row contract SHA-256 differs')
        for ref in row['references']:
            rid = ref['record_id']
            require(rid in records and rid not in seen, f'Missing/duplicate target reference {rid}')
            original = records[rid]
            require(original['unit_id'] == row['unit_id'] and original['source_text'] == row['source_text'], f'Unit/source reference differs: {rid}')
            require(original['original_sha256'] == ref['original_sha256'], f'Original slot hash contract differs: {rid}')
            seen.add(rid)
    target_refs = len(seen)
    for bucket, label in [(preserved,'preserved'), (blocked,'blocked')]:
        for value in bucket:
            require(value.get('TEST_ONLY') is False, f'TEST_ONLY {label} entry')
            for rid in value['source_record_ids']:
                require(rid in records and rid not in seen, f'Missing/overlapping {label} reference: {rid}')
                require(records[rid]['unit_id'] == value['unit_id'], f'{label} unit/source mismatch')
                seen.add(rid)
    require(seen == set(records), 'Rows/preserved/blocked do not cover every source record exactly once')
    require(target_refs == summary['counts']['input_references'], 'Target reference count differs from frozen summary')
    return rows, records, preserved, blocked, dict(rows_path=str(rows_path), rows_sha256=sha(rows_path.read_bytes()),
        summary_path=str(summary_path), summary_sha256=sha(summary_path.read_bytes()),
        prep_dir=str(prep), prep_summary_sha256=sha((prep/'summary.json').read_bytes()),
        source_records_sha256=sha(records_path.read_bytes()),
        source_slots=len(records), target_units=len(rows), target_references=target_refs)


def same_cjk(char):
    return isinstance(char,str) and len(char)==1 and (0x3400<=ord(char)<=0x4dbf or 0x4e00<=ord(char)<=0x9fff)


def validate_readable_catalog(catalog, readable):
    """The chosen complete map must agree with this prep's pinned point labels."""
    require(catalog.get('schema')=='acd1-original-glyph-catalog-v1' and
            readable.get('schema')=='acd1-glyph-map-merged-v1', 'Unexpected original catalog/readable map schema')
    require(catalog.get('source_iso_sha256')==readable.get('source_iso_sha256')==EXPECTED_SOURCE_SHA256,
            'Original catalog/readable map belongs to another ISO')
    require(not readable.get('pending_glyph_ids') and not readable.get('true_semantic_unknowns'),
            'Original readable map is incomplete')
    glyphs={g['glyph_id']:g for g in catalog['glyphs']}
    require(len(glyphs)==len(catalog['glyphs'])==catalog['unique_glyphs'], 'Catalog glyph IDs/count differ')
    mapping=readable['mapping'];provenance=readable['provenance']
    require(set(mapping)==set(provenance)==set(glyphs), 'Readable map/provenance must cover every catalog glyph')
    for gid,glyph in glyphs.items():
        packed=bytes.fromhex(glyph['packed_hex'])
        require(glyph.get('side')==24 and glyph.get('bit_depth')==2 and len(packed)==144,
                'Original semantic catalog must contain 24x24/2bpp points')
        require(sha(packed)==glyph['sha256']==provenance[gid]['original_2bpp_sha256'],
                'Original point bytes/catalog/readable provenance hash differ')
        char=mapping[gid]
        require(isinstance(char,str) and len(char)==1 and not 0xd800<=ord(char)<=0xdfff,
                'Original readable map must assign exactly one valid scalar per glyph')
        require(char==glyph['unicode']==provenance[gid]['unicode'],
                f'Original readable Unicode differs from frozen prep catalog: {gid}')
    return glyphs


def load_original_maps(input_info, original_map_path=None):
    """Construct complete per-stage maps from pinned 24px points, not OCR guesses.

    Small fonts inherit the paired same-index semantics, but each map is bound
    to its actual 10px body SHA. No existing glyph is released or reassigned.
    """
    prep=Path(input_info['prep_dir'])
    summary=read_json(prep/'summary.json')
    require(sha((prep/'summary.json').read_bytes())==input_info['prep_summary_sha256'],
            'Preparation summary changed while constructing original font maps')
    catalog_path=prep/'catalog/glyphs.json';catalog_raw=catalog_path.read_bytes()
    require(sha(catalog_raw)==summary['catalog_sha256'], 'Frozen preparation catalog SHA-256 differs')
    catalog=json.loads(catalog_raw)
    chosen=Path(original_map_path if original_map_path is not None else catalog['merged_map'])
    if not chosen.is_absolute():chosen=ROOT/chosen
    chosen=chosen.resolve();readable_raw=chosen.read_bytes();readable=json.loads(readable_raw)
    glyphs=validate_readable_catalog(catalog,readable)
    mapping=readable['mapping']
    stage_inputs={s['stage']:s for s in summary['source_inputs']}
    require(len(stage_inputs)==len(summary['source_inputs'])==43, 'Original source stage map coverage differs')
    maps,stage_audits={},[]
    for stage,source in sorted(stage_inputs.items()):
        raw={}
        models={}
        for name,side,field in [('scenerio.gcx',24,'gcx_sha256'),('localfont.fcx',10,'fcx_sha256')]:
            path=ROOT/'work/source/stage'/stage/name;data=path.read_bytes()
            require(sha(data)==source[field], f'{stage}/{name}: original map source file hash differs')
            raw[name]=data
            try:models[name]=font_model(data,side)
            except NoFontError:models[name]=None
        gids=source['local_index_to_glyph_id']
        if models['scenerio.gcx'] is None or models['localfont.fcx'] is None:
            require(models['scenerio.gcx'] is None and models['localfont.fcx'] is None and not gids
                    and source.get('gcx_font_count') in (None,0) and source.get('resource_count')==0
                    and stage=='suspsave', 'Only the documented empty-font pair may lack a semantic map')
            stage_audits.append(dict(stage=stage,special_no_font=True,indices=0))
            continue
        large,small=models['scenerio.gcx'],models['localfont.fcx']
        require(large['count']==small['count']==source['gcx_font_count']==len(gids),
                f'{stage}: original GCX/FCX/count/index map differs')
        g,f=GcxResources(raw['scenerio.gcx']),GcxResources(raw['localfont.fcx'])
        require(g.table==f.table and g.plain==f.plain, 'Paired original semantic owners do not have identical resources')
        local={};protected=[]
        for index,gid in enumerate(gids):
            require(gid in glyphs, f'Original index missing from pinned catalog: {stage}/{index}')
            glyph=glyphs[gid]
            cell=raw['scenerio.gcx'][large['start']+index*144:large['start']+(index+1)*144]
            require(cell==bytes.fromhex(glyph['packed_hex']), f'24px source cell/catalog points differ: {stage}/{index}')
            require(any(o['stage']==stage and o['local_index']==index for o in glyph['origins']),
                    'Catalog source origin/index differs')
            local[str(index)]=mapping[gid]
            if glyph.get('preserve_original_packed_glyph') or glyph.get('manual_visual_symbol_carrier') or not same_cjk(mapping[gid]):
                protected.append(index)
        per_file={}
        for name,model in models.items():
            body=raw[name][model['start']:model['start']+model['size']]
            per_file[name]=dict(complete=True,source_font_sha256=sha(body),mapping=dict(local),
                source_file_sha256=sha(raw[name]),catalog_sha256=sha(catalog_raw),readable_map_sha256=sha(readable_raw),
                semantic_source='24px source point catalog; paired 10px inherits identical-index semantics')
        per_file['protected_original_indices']=protected
        maps[stage]=per_file
        stage_audits.append(dict(stage=stage,indices=large['count'],protected_original_indices=protected,
            large_source_sha256=sha(raw['scenerio.gcx']),small_source_sha256=sha(raw['localfont.fcx']),
            large_font_body_sha256=per_file['scenerio.gcx']['source_font_sha256'],
            small_font_body_sha256=per_file['localfont.fcx']['source_font_sha256'],
            small_semantics='same index as paired24px; bound to actual10px body SHA'))
    require(len(maps)==42, 'Complete original semantic maps must cover42 normal font pairs')
    return maps,dict(original_map_path=str(chosen),original_map_sha256=sha(readable_raw),
        catalog_path=str(catalog_path),catalog_sha256=sha(catalog_raw),normal_pairs=42,special_no_font_pairs=1,
        source_map_policy='Pinned exact Unicode only; no normalization, simplification, different-character reuse or released cell',
        stages=stage_audits)


def audit_prepared_font(original, grown, side, characters, ledger, *,
                        reuse_same_unicode=False, original_unicode_map=None, protected_indices=()):
    """Independent cell-by-cell gate around the font preparation module."""
    from acd1_full_font import render_character, SETTINGS
    before=font_model(original,side);after=font_model(grown,side)
    mapping=ledger['zero_based_index'];chars=set(characters)
    require(set(mapping)==chars and len(set(mapping.values()))==len(mapping), 'Incomplete/aliased font allocation')
    require(all(isinstance(i,int) and 0<=i<2040 for i in mapping.values()), 'Font allocation outside verified0..2039')
    old_body=original[before['start']:before['start']+before['size']]
    require(ledger.get('source_hash')==sha(original) and ledger.get('original_font_sha256')==sha(old_body),
            'Prepared font ledger source file/body hash differs')
    require(ledger.get('font_source_sha256')==sha(DEFAULT_FONTS[side].read_bytes()) and ledger.get('settings')==SETTINGS[side]
            and ledger.get('single_source') is True and ledger.get('fallback') is False,
            'Prepared font is not bound to the fixed single-source class')
    permitted=ledger['allowed_modified_original_indices']
    require(len(set(permitted))==len(permitted) and all(isinstance(i,int) and 0<=i<before['count'] for i in permitted),
            'Invalid permitted original-cell ledger')
    reused={index:char for char,index in mapping.items() if index<before['count']}
    require(set(permitted)==set(reused) and not(set(permitted)&set(protected_indices)),
            'Original-cell permission differs from same-Unicode allocation or changes protected graphics')
    original_labels=None
    if reuse_same_unicode:
        require(isinstance(original_unicode_map,dict) and original_unicode_map.get('complete') is True,
                'Explicit reuse requires complete original Unicode map')
        require(original_unicode_map.get('source_font_sha256')==sha(old_body), 'Original Unicode map font SHA differs')
        original_labels={int(i):c for i,c in original_unicode_map['mapping'].items()}
        require(set(original_labels)==set(range(before['count'])), 'Original Unicode map does not cover every old index')
    else:
        require(not permitted and not reused, 'Append-only build refuses any original-cell redraw/reuse')
    records={r['index']:r for r in ledger['allowed_modified_old_glyphs']}
    require(len(records)==len(ledger['allowed_modified_old_glyphs']) and set(records)==set(permitted),
            'Allowed old-cell detail records differ')
    expected_glyphs={char:render_character(char,side) for char in chars}
    for index,char in reused.items():
        require(same_cjk(char) and original_labels[index]==char, 'An old cell was reassigned to a different Unicode character')
        record=records[index]
        start=index*before['stride'];old=old_body[start:start+before['stride']]
        require(record.get('unicode')==char and record.get('same_unicode') is True and
                record.get('expected_original_sha256')==sha(old) and
                record.get('replacement_sha256')==sha(expected_glyphs[char]) and
                record.get('proof_source_font_sha256')==sha(old_body), 'Old-cell redraw record Unicode/point SHA proof differs')
    changed=[]
    for index in range(before['count']):
        start=index*before['stride'];old=old_body[start:start+before['stride']]
        actual=grown[after['start']+start:after['start']+start+before['stride']]
        expected=expected_glyphs[reused[index]] if index in reused else old
        require(actual==expected, f'Unapproved or incorrect old-cell bytes: index{index}, side{side}')
        if actual!=old:changed.append(index)
    appended={char:index for char,index in mapping.items() if index>=before['count']}
    require(set(appended.values())==set(range(before['count'],before['count']+len(appended))),
            'Appended indices have a gap or unexpectedly release old cells')
    require(after['count']==before['count']+len(appended)<=2040, 'Final font count does not match bounded append/reuse allocation')
    for char,index in mapping.items():
        actual=grown[after['start']+index*after['stride']:after['start']+(index+1)*after['stride']]
        require(actual==expected_glyphs[char] and ledger['glyph_sha256'].get(char)==sha(expected_glyphs[char]),
                'A Chinese target glyph differs from the sole class source')
    require(grown[:before['block']]==original[:before['block']] and
            grown[before['block']+4:before['start']-4]==original[before['block']+4:before['start']-4],
            'Font preparation changed original prefix/pool/table or non-length block fields')
    require(grown[after['block']+after['proc']:] == original[before['block']+before['proc']:],
            'Font preparation changed procedure suffix')
    return dict(old_cells_expected=before['count'],old_cells_scanned=before['count'],old_cells_skipped=0,old_cells_failed=0,
        permitted_original_indices=permitted,actually_changed_original_indices=changed,
        unchanged_old_cells=before['count']-len(changed),original_font_bytes_unchanged=not changed,
        reused_same_unicode=len(reused),appended=len(appended),single_source_targets_checked=len(chars),
        protected_original_indices=list(protected_indices),protected_original_cells_unchanged=True)


def load_reviewed(path, rows, *, check_only):
    reviewed, rejected = {}, []
    if path is None:
        require(check_only, '--translations is required for an actual build')
        return reviewed, rejected
    seen = set()
    for value in read_jsonl(path):
        uid = value.get('unit_id')
        require(uid in rows and uid not in seen, f'Unknown/duplicate translation unit ID: {uid}')
        seen.add(uid)
        if value.get('status') != 'reviewed':
            rejected.append(dict(unit_id=uid, status=value.get('status'), reason='reviewed_status_required'))
            continue
        require(not value.get('TEST_ONLY'), f'TEST_ONLY translation: {uid}')
        row = rows[uid]
        require(value.get('contract_sha256') == row['contract_sha256'], f'Reviewed contract hash differs: {uid}')
        require(value.get('source_text_sha256') == row['source_text_sha256'], f'Reviewed source text hash differs: {uid}')
        restored = validate(row, value['zh_masked'])
        if 'zh' in value:
            require(value['zh'] == restored, f'Reviewed restored text differs: {uid}')
        reviewed[uid] = value
    return reviewed, rejected


def plan_references(rows, reviewed):
    stages = defaultdict(dict)
    characters = defaultdict(set)
    for uid, translated in reviewed.items():
        row = rows[uid]
        validate(row, translated['zh_masked'])
        sizes = {s['record_id']:s for s in encoded_sizes(row, translated['zh_masked'])}
        for ref in row['references']:
            stage, index = ref['stage'], ref['index']
            require(isinstance(index,int) and index >= 0 and re.fullmatch(r'[A-Za-z0-9_]+',stage), 'Invalid source stage/index')
            require(index not in stages[stage], f'Duplicate target stage/index: {stage}/{index}')
            parts = encoding_plan(row, translated['zh_masked'], ref['record_id'])
            for part in parts:
                if part['kind'] == 'text':
                    characters[stage].update(c for c in part['text'] if ord(c)>127)
                else:
                    require(part['kind'] == 'raw', 'Unknown encoding-plan block kind')
                    bytes.fromhex(part['raw_hex'])
            stages[stage][index] = dict(unit_id=uid, ref=ref, parts=parts, size=sizes[ref['record_id']])
    return dict(stages), {stage:''.join(sorted(chars)) for stage,chars in characters.items()}


def encode_parts(parts, mapping):
    """Only editable text gets new bytes; raw source blocks stay byte-exact."""
    output, raw_checks = bytearray(), []
    for part in parts:
        if part['kind'] == 'raw':
            raw = bytes.fromhex(part['raw_hex'])
            start = len(output)
            output.extend(raw)
            require(output[start:] == raw, 'Protected raw block changed')
            raw_checks.append(dict(mask_id=part['mask_id'], offset=start, bytes=len(raw), sha256=sha(raw)))
        else:
            for char in part['text']:
                value = ord(char)
                if value < 128:
                    require(value != 0, 'New text cannot contain NUL')
                    output.append(value)
                else:
                    require(char in mapping, f'No allocated single-source Chinese glyph U+{value:04X}')
                    code = encode_local_index(mapping[char], capacity=2040)
                    require(local_index(code) == mapping[char], 'Canonical two-bank code inverse differs')
                    output.extend(code.to_bytes(2,'big'))
    return bytes(output)+b'\0', raw_checks


def runtime_boundary_proof(path):
    proof = read_json(path)
    require(proof.get('passed') is True and proof.get('probe',{}).get('zero_based_indices') == [1019,1020,2039], 'Missing valid two-bank runtime proof')
    observations = proof.get('observations',[])
    require(any(o.get('passed') and '24x24' in o.get('consumer','') for o in observations)
            and any(o.get('passed') and '10x10' in o.get('consumer','') for o in observations), 'Runtime proof must cover large and small consumers')
    return dict(path=str(Path(path).resolve()), sha256=sha(Path(path).read_bytes()),
                limitation='Boundary consumers verified; not every glyph or all scene consumers')


def assemble_stage(stage, plans, characters, source_info, records, *, use_zopfli=False,
                   reuse_same_unicode=False, original_maps=None):
    from acd1_full_font import prepare_font
    source_zar_path = ROOT/'work/source/iso'/source_info['path'].lstrip('/')
    source_zar = source_zar_path.read_bytes()
    require(sha(source_zar) == source_info['source_sha256'], f'{stage}: source container SHA-256 differs')
    source_dar = decode_zar(source_zar)
    original_archive = parse_dar(source_dar)
    original_members = {e.name:e.data for e in original_archive.entries}
    require(len(original_members) == len(original_archive.entries), 'Duplicate top-level DAR names')
    replacements, file_audits, ledgers = {}, [], {}
    common_mapping = None
    for name, side in [('scenerio.gcx',24), ('localfont.fcx',10)]:
        original = original_members[name]
        extracted = ROOT/'work/source/stage'/stage/name
        require(extracted.read_bytes() == original, f'{stage}/{name}: extracted source differs from original container')
        before = GcxResources(original)
        model = font_model(original,side)
        original_map=None if original_maps is None else original_maps[name]
        protected=() if original_maps is None else original_maps['protected_original_indices']
        grown, ledger = prepare_font(original, characters, side, max_glyphs=2040,
            original_unicode_map=original_map,reuse_same_unicode=reuse_same_unicode)
        mapping = ledger['zero_based_index']
        font_audit=audit_prepared_font(original,grown,side,characters,ledger,
            reuse_same_unicode=reuse_same_unicode,original_unicode_map=original_map,protected_indices=protected)
        after_font = GcxResources(grown)
        after_model = font_model(grown,side)
        require(grown[after_font.block_start+after_font.proc_offset:] == original[before.block_start+before.proc_offset:], 'Font append changed the procedure suffix')
        require(before.table == after_font.table and before.plain == after_font.plain and before.procs == after_font.procs, 'Font preparation changed resources/procedure table')
        require(after_model['count'] <= 2040, 'Final font exceeds verified two-bank budget')
        if common_mapping is None:
            common_mapping = mapping
        else:
            require(mapping == common_mapping, f'{stage}: GCX/FCX glyph allocation differs')
        patches, slot_audits = [], []
        for index, plan in sorted(plans.items()):
            ref = plan['ref'];old = before.resource(index)
            record = records[ref['record_id']]
            require(record['stage'] == stage and record['index'] == index, 'Source record stage/index differs')
            require(sha(old) == ref['original_sha256'] == record['original_sha256'], f'{stage}/{index}: original slot SHA-256 differs')
            require(old.hex() == record['original_hex'], 'Frozen original slot bytes differ')
            require(len(old) == ref['slot_bytes'] and before.table[index]>>24 == ref['table_flags'], 'Original slot size/table flags differ')
            layout = resource_text_layout(old)
            require(layout['max_bytes'] == ref['text_budget'] and layout['preserved_tail_offset'] == ref['opaque_tail_offset'] and layout['preserved_tail_hex'] == ref['opaque_tail_hex'], 'Reference opaque-tail/budget contract differs')
            encoded, raw_checks = encode_parts(plan['parts'],mapping)
            require(len(encoded) == plan['size']['encoded_bytes'], 'Encoded byte length differs from per-reference contract')
            replacement = pad_resource_text(old,encoded)
            require(len(replacement) == len(old), 'Fixed source slot length changed')
            boundary = layout['preserved_tail_offset']
            require(replacement[boundary:] == old[boundary:], 'Opaque slot tail moved or changed')
            patches.append(dict(index=index,expected_hex=old.hex(),replacement_hex=replacement.hex()))
            slot_audits.append(dict(record_id=ref['record_id'],unit_id=plan['unit_id'],index=index,
                original_sha256=sha(old),replacement_sha256=sha(replacement),slot_bytes=len(old),encoded_bytes=len(encoded),
                remaining=plan['size']['remaining'],opaque_tail_offset=boundary,opaque_tail_hex=old[boundary:].hex(),
                raw_blocks=raw_checks,protected_raw_exact=True))
        result = after_font.rebuild(patches)
        final = GcxResources(result)
        targets = {p['index']:bytes.fromhex(p['replacement_hex']) for p in patches}
        for index in range(len(before.table)):
            require(final.resource(index) == targets.get(index,before.resource(index)), 'Final target/non-target resource readback differs')
        require(final.table == before.table and final.procs == before.procs, 'Final table/procedure indices changed')
        require(result[final.block_start+final.proc_offset:] == original[before.block_start+before.proc_offset:], 'Final procedure suffix changed')
        replacements[name] = result
        ledgers[name] = ledger
        file_audits.append(dict(name=name,source_sha256=sha(original),output_sha256=sha(result),
            original_glyphs=model['count'],final_glyphs=after_model['count'],appended_glyphs=font_audit['appended'],
            reused_same_unicode=font_audit['reused_same_unicode'],
            expected_slots=len(before.table),scanned_slots=len(before.table),skipped_slots=0,failed_slots=0,
            non_target_slots_unchanged=True,resource_table_unchanged=True,procedure_suffix_unchanged=True,
            original_font_bytes_unchanged=font_audit['original_font_bytes_unchanged'],font_cell_audit=font_audit,
            slot_audits=slot_audits))
    require(GcxResources(replacements['scenerio.gcx']).plain == GcxResources(replacements['localfont.fcx']).plain, 'Final GCX/FCX resource areas differ')
    dar, layout = rebuild_resized(source_dar,replacements)
    method = 'zlib9'
    packed = encode_zar(dar,level=9)
    capacity = source_info['contiguous_capacity']
    zlib_size = len(packed)
    if len(packed)>capacity and use_zopfli:
        try:
            import zopfli.zlib
        except ImportError as error:
            raise FullBuildError('Zopfli requested but local zopfli package unavailable') from error
        optimized = struct.pack('<I',len(dar))+zopfli.zlib.compress(dar,numiterations=15)
        require(decode_zar(optimized) == dar, 'Zopfli altered decoded content')
        if len(optimized)<len(packed):
            packed=optimized;method='zopfli-zlib15'
    require(decode_zar(packed) == dar, 'Final ZAR decoded payload differs')
    # This re-parses the output, while ISO construction independently reads all
    # complete files and checks every byte outside the allowed replacement.
    new_archive = parse_dar(decode_zar(packed))
    require([e.name for e in new_archive.entries] == [e.name for e in original_archive.entries], 'DAR member names/order changed')
    for old,new in zip(original_archive.entries,new_archive.entries):
        require(new.data == replacements.get(old.name,old.data), 'DAR target/non-target member readback differs')
    audit = dict(stage=stage,source_zar_sha256=sha(source_zar),output_zar_sha256=sha(packed),
        logical_target_slots=len(plans),physical_target_slots=2*len(plans),new_characters=characters,new_character_count=len(characters),
        original_zar_size=len(source_zar),zlib9_size=zlib_size,compressed_size=len(packed),contiguous_capacity=capacity,
        remaining_capacity=capacity-len(packed),fits_contiguous_capacity=len(packed)<=capacity,compression=method,
        non_target_members_unchanged=True,resource_pairs_identical=True,dar_layout=layout,files=file_audits,
        font_ledgers=ledgers,scope='single_player_candidate_reachability_unverified' if stage in ['a01','a02','a03'] else 'included_single_player_or_shared')
    return packed,replacements,audit


def run(args):
    require(re.fullmatch(r'v[0-9]{3}[a-z0-9]*',args.version), 'Invalid version')
    version=args.version
    check_path=ROOT/f'reports/full-check-{version}.json'
    coverage_path=ROOT/f'reports/full-coverage-{version}.json'
    audit_path=ROOT/f'reports/full-build-{version}.json'
    manifest_path=ROOT/f'reports/full-manifest-{version}.json'
    iso_suffix='_relocated' if args.relocate_grown else ''
    iso_path=ROOT/f'output/MGACID_ULJM05001_zhCN_full_{version}{iso_suffix}.iso'
    iso_report=ROOT/f'reports/full-iso-{version}.json'
    completion_path=ROOT/f'reports/full-completion-{version}.json'
    outdir=ROOT/f'work/full-build-{version}'
    paths=[check_path] if args.check_only else [coverage_path,audit_path,manifest_path,iso_path,iso_report,completion_path,outdir]
    require(not any(p.exists() for p in paths), 'Version output/report already exists; select a new immutable version')
    rows,records,preserved,blocked,input_info=load_inputs(args.rows)
    require(args.runtime_waiver is None or args.relocate_grown, '--runtime-waiver requires explicit --relocate-grown')
    require(args.reuse_same_unicode or args.original_map is None, '--original-map is only used with explicit --reuse-same-unicode')
    original_maps,map_audit=(load_original_maps(input_info,args.original_map) if args.reuse_same_unicode else ({},None))
    reviewed,rejected=load_reviewed(args.translations,rows,check_only=args.check_only)
    missing=sorted(set(rows)-set(reviewed))
    stage_plans,stage_characters=plan_references(rows,reviewed)
    inventory_path=ROOT/'reports/inventory-source.json'
    inventory=read_json(inventory_path)
    require(inventory['source_sha256'] == EXPECTED_SOURCE_SHA256 and file_hash(Path(inventory['source'])) == EXPECTED_SOURCE_SHA256, 'Original source ISO hash differs')
    resource_info=read_json(ROOT/'reports/inventory-resources.json')
    require(resource_info['source_sha256'] == EXPECTED_SOURCE_SHA256, 'Resource inventory source hash differs')
    containers={c['stage']:c for c in resource_info['containers']}
    require(len(containers)==43 and set(stage_plans)<=set(containers), 'Source stage set differs')
    boundary=runtime_boundary_proof(args.bank_proof)
    relocation_proof=None;relocation_waiver=None;relocation_authorization=None;relocation_gate_error=None
    if args.relocate_grown:
        from acd1_build_iso_relocated import production_runtime_authorization
        try:
            relocation_authorization=production_runtime_authorization(args.relocation_proof,args.runtime_waiver)
            if relocation_authorization.get('user_waived'):relocation_waiver=relocation_authorization
            else:relocation_proof=relocation_authorization
        except (OSError,KeyError,TypeError,ValueError) as error:relocation_gate_error=str(error)
    user_waived=relocation_waiver is not None
    output_runtime_status='not_completed_user_requested_skip' if user_waived else 'not_executed_by_offline_builder'
    coverage=dict(schema='acd1-full-coverage-v1',version=version,inputs=input_info,
        translations=None if args.translations is None else dict(path=str(Path(args.translations).resolve()),sha256=sha(Path(args.translations).read_bytes())),
        expected_target_units=len(rows),reviewed_units=len(reviewed),missing_reviewed_units=missing,rejected_unreviewed=rejected,
        expected_target_references=input_info['target_references'],reviewed_target_references=sum(len(p) for p in stage_plans.values()),
        preserve_original_units=len(preserved),preserve_original_references=sum(len(u['source_record_ids']) for u in preserved),
        explicitly_preserved=[dict(unit_id=u['unit_id'],reason=u.get('reason',u.get('text_kind')),references=u['source_record_ids']) for u in preserved],
        blocked_units=[dict(unit_id=u['unit_id'],reason=u.get('reason',u.get('error'))) for u in blocked],
        scope_policy=dict(a01_a02_a03='included_as_single_player_candidates; reachability_unverified',
                          mgs3_link='include_Japanese_single_person_USB_link_resources',password='include_single_player_related_unlock_text',
                          original_english_and_controls='raw_preserved',videos='excluded',image_Japanese='inventory_only'),
        source_slots_accounted=input_info['source_slots'],boundary_runtime_proof=boundary,
        original_unicode_map_proof=map_audit,
        iso_layout_policy='explicit_append_EOF_only_when_verified_contiguous_capacity_exceeded' if args.relocate_grown else 'fixed_LBA_only',
        relocation_runtime_proof=relocation_proof,relocation_runtime_gate_error=relocation_gate_error,
        relocation_runtime_waiver=relocation_waiver,relocation_runtime_authorization=relocation_authorization,
        user_waived=user_waived,runtime_passed=False,runtime_validation=output_runtime_status,
        font_policy='single_source_per_Chinese_class; same_CJK_Unicode_redraw_only; no_reassignment_or_fallback' if args.reuse_same_unicode else 'single_source_per_Chinese_class; append_only; no_fallback',
        expected_target_stages=len({ref['stage'] for row in rows.values() for ref in row['references']}),
        reviewed_target_stages=len(stage_plans),
        full_text_coverage_ready=not(missing or rejected or blocked),game_runtime_status=output_runtime_status)
    if not args.check_only and (not coverage['full_text_coverage_ready'] or relocation_gate_error):
        write_json(coverage_path,coverage)
        raise FullBuildError(f'Full build refused: {len(missing)} missing reviewed, {len(rejected)} non-reviewed, {len(blocked)} blocked, relocation_runtime_gate={relocation_gate_error}; see {coverage_path}')
    outputs,stage_audits,stage_failures,relocated_stages={},[],[],[]
    for stage,plans in sorted(stage_plans.items()):
        try:
            packed,members,audit=assemble_stage(stage,plans,stage_characters.get(stage,''),containers[stage],records,
                use_zopfli=args.zopfli,reuse_same_unicode=args.reuse_same_unicode,
                original_maps=original_maps.get(stage))
            stage_audits.append(audit)
            if audit['fits_contiguous_capacity']:
                audit.update(iso_layout_plan='inplace_fixed_LBA',requires_iso_relocation=False)
                if not args.check_only:outputs[stage]=(packed,members)
            elif args.relocate_grown:
                audit.update(iso_layout_plan='append_eof',requires_iso_relocation=True,
                    relocation_note='Explicit option; no old extent overwrite, no font/text/slot budget relaxation')
                relocated_stages.append(stage)
                if not args.check_only:outputs[stage]=(packed,members)
            else:
                stage_failures.append(dict(stage=stage,code='compressed_capacity',compressed=audit['compressed_size'],capacity=audit['contiguous_capacity'],excess=-audit['remaining_capacity'],action='No LBA movement or filler; retry explicit same-format Zopfli or resolve content/font strategy'))
        except (ValueError,KeyError,ImportError) as error:
            diagnostic=error.diagnostic() if isinstance(error,ContractError) else dict(message=str(error),type=type(error).__name__)
            stage_failures.append(dict(stage=stage,code='stage_assembly',error=diagnostic))
    coverage.update(stages_assembled=len(stage_audits),stage_failures=stage_failures,relocated_stages=relocated_stages,
                    stage_scan=dict(expected=coverage['expected_target_stages'],scanned=len(stage_audits),
                                    skipped=coverage['expected_target_stages']-len(stage_audits),failed=len(stage_failures),
                                    skipped_reason='Missing reviewed input or explicit recorded stage failure; not a passed full scan' if len(stage_audits)<coverage['expected_target_stages'] else None),
                    source_and_target_checks_passed=bool(stage_plans) and len(stage_audits)==len(stage_plans) and not stage_failures,
                    ready_for_full_build=coverage['full_text_coverage_ready'] and not stage_failures and not relocation_gate_error)
    if args.check_only:
        write_json(check_path,dict(schema='acd1-full-check-v1',coverage=coverage,stages=stage_audits,
            game_files_written=False,iso_generated=False,partial_budget_only=bool(missing or rejected or blocked),
            limitation='Only reviewed supplied units are budgeted; missing/draft units are never fabricated or used'))
        print(json.dumps(dict(report=str(check_path),reviewed=len(reviewed),missing=len(missing),ready_for_full_build=coverage['ready_for_full_build'],iso_generated=False)))
        return
    write_json(coverage_path,coverage)
    write_json(audit_path,dict(schema='acd1-full-build-audit-v1',version=version,inputs=input_info,
        stages=stage_audits,stage_failures=stage_failures,boundary_runtime_proof=boundary,
        font_policy=coverage['font_policy'],original_unicode_map_proof=map_audit,
        iso_layout_policy=coverage['iso_layout_policy'],relocation_runtime_proof=relocation_proof,
        relocation_runtime_waiver=relocation_waiver,user_waived=user_waived,runtime_passed=False,
        runtime_validation=output_runtime_status,iso_generated=False,runtime_status=output_runtime_status))
    require(not stage_failures, f'{len(stage_failures)} stage assembly/capacity failures; see {coverage_path}')
    manifest=dict(schema='acd1-replacements-v1',source_sha256=EXPECTED_SOURCE_SHA256,replacements={})
    for stage,(packed,members) in sorted(outputs.items()):
        for name,data in members.items():write_new(outdir/stage/name,data)
        zar_path=outdir/stage/'_zar';write_new(zar_path,packed)
        old_size=containers[stage]['source_size'];capacity=containers[stage]['contiguous_capacity']
        manifest['replacements'][containers[stage]['path']]=dict(path=str(zar_path),new_size=len(packed),
            max_size=len(packed) if stage in relocated_stages else capacity if len(packed)>old_size else old_size,
            layout='append_eof' if stage in relocated_stages else 'inplace')
    write_json(manifest_path,manifest)
    if relocated_stages:
        from acd1_build_iso_relocated import build as build_relocated_iso
        result=build_relocated_iso(inventory_path,manifest_path,iso_path,iso_report,
            relocate_paths={containers[stage]['path'] for stage in relocated_stages},purpose='production',
            runtime_proof=args.relocation_proof,runtime_waiver=args.runtime_waiver)
    else:result=build_iso(inventory_path,manifest_path,iso_path,iso_report,allow_file_growth=True)
    # A separate immutable completion record distinguishes pre-ISO audits from
    # a completed independently read-back ISO without rewriting either report.
    write_json(completion_path,dict(schema='acd1-full-completion-v1',
        output=str(iso_path),sha256=result['output_sha256'],coverage=str(coverage_path),audit=str(audit_path),
        manifest=str(manifest_path),iso_report=str(iso_report),iso_generated=True,offline_checks_passed=True,
        iso_layout_policy=coverage['iso_layout_policy'],relocated_stages=relocated_stages,relocation_runtime_proof=relocation_proof,
        relocation_runtime_waiver=relocation_waiver,user_waived=user_waived,runtime_passed=False,
        runtime_validation=output_runtime_status,runtime_status=output_runtime_status))
    print(json.dumps(dict(output=str(iso_path),sha256=result['output_sha256'],reviewed_units=len(reviewed),
        logical_references=coverage['reviewed_target_references'],stages=len(outputs),runtime_tested=False),ensure_ascii=False))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rows',type=Path,required=True)
    parser.add_argument('--translations',type=Path,help='Final reviewed JSONL; no api_draft accepted')
    parser.add_argument('--version',default='v001')
    parser.add_argument('--check-only',action='store_true',help='Budget reviewed subset, explicitly report missing; no game files/ISO')
    parser.add_argument('--zopfli',action='store_true',help='Only over-budget packages: explicit local same-zlib-format optimization')
    parser.add_argument('--reuse-same-unicode',action='store_true',help='Explicit same-CJK-Unicode old-cell redraw using complete pinned source maps; default append-only')
    parser.add_argument('--original-map',type=Path,help='Configurable complete readable map; default derives from this rows prep catalog merged_map')
    parser.add_argument('--bank-proof',type=Path,default=ROOT/'reports/font-boundary-runtime-v001.json')
    parser.add_argument('--relocate-grown',action='store_true',help='Explicit EOF append for ZARs exceeding original contiguous capacity; production defaults to runtime proof, named user waiver is separate')
    parser.add_argument('--relocation-proof',type=Path,default=ROOT/'reports/iso-relocation-runtime-v001.json')
    parser.add_argument('--runtime-waiver',type=Path,help='Explicit named user authorization to continue with runtime not completed; never marks runtime passed')
    args=parser.parse_args()
    try:
        run(args)
    except (FullBuildError,ContractError,OSError,KeyError,TypeError,ValueError) as error:
        raise SystemExit(f'Full assembly refused: {error}')


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
    main()
