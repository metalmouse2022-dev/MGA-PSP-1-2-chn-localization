"""Prepare lossless source records, stable glyph IDs and offline OCR inputs.

No network/API or secret configuration is used.  Inputs are the frozen original
GCX/FCX pairs, never the accepted Chinese sample build.  Unknown OCR stays explicit.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct

from PIL import Image, ImageDraw, ImageFont, ImageOps

from acd1_codec import decode_token, protected_markup, resource_text_layout, tokenize, rebuild_tokens
from acd1_gcx_resources import GcxResources

ROOT = Path(__file__).resolve().parents[1]
SOURCE_ISO_SHA256 = 'f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475'


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_json(path: Path, value) -> str:
    data = (json.dumps(value, ensure_ascii=False, indent=2)+'\n').encode('utf-8')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(data)
    return sha(data)


def relative(path: Path) -> str:
    return path.resolve().relative_to(ROOT).as_posix()


def font_payload(gcx: GcxResources, side: int) -> bytes | None:
    if not gcx.table and gcx.proc_offset == gcx.font_offset+4:
        return None
    start = gcx.block_start+gcx.font_offset
    size = struct.unpack_from('<I', gcx.original, start)[0]
    stride = side*side//4
    if gcx.font_offset+4+size != gcx.proc_offset or size % stride:
        raise ValueError('font size/stride/procedure contract mismatch')
    return gcx.original[start+4:start+4+size]


def open_sources():
    inventory = json.loads((ROOT/'reports/inventory-source.json').read_text(encoding='utf-8'))
    if inventory['source_sha256'] != SOURCE_ISO_SHA256:
        raise ValueError('source ISO identity mismatch')
    resource_inventory=json.loads((ROOT/'reports/inventory-resources.json').read_text(encoding='utf-8'))
    if resource_inventory['source_sha256'] != SOURCE_ISO_SHA256:
        raise ValueError('resource inventory source identity mismatch')
    expected={(c['stage'],m['name']):m['sha256'] for c in resource_inventory['containers']
              for m in c['members'] if m['archive']==c['stage'] and m['name'] in ('scenerio.gcx','localfont.fcx')}
    pairs = []
    for directory in sorted((ROOT/'work/source/stage').iterdir()):
        if not directory.is_dir():
            continue
        a, b = directory/'scenerio.gcx', directory/'localfont.fcx'
        if not (a.is_file() and b.is_file()):
            raise ValueError(f'incomplete original resource pair: {directory}')
        ga, gb = GcxResources(a.read_bytes()), GcxResources(b.read_bytes())
        if sha(ga.original)!=expected[(directory.name,a.name)] or sha(gb.original)!=expected[(directory.name,b.name)]:
            raise ValueError(f'extracted source differs from frozen resource inventory: {directory.name}')
        if ga.table != gb.table or ga.plain != gb.plain:
            raise ValueError(f'GCX/FCX resource pair differs: {directory.name}')
        fa, fb = font_payload(ga,24), font_payload(gb,10)
        if (fa is None) != (fb is None) or (fa is not None and len(fa)//144 != len(fb)//25):
            raise ValueError(f'paired font cardinality differs: {directory.name}')
        pairs.append(dict(stage=directory.name, gcx=ga, fcx=gb, font=fa,
                          gcx_path=a,fcx_path=b))
    if len(pairs) != 43 or sum(len(p['gcx'].table) for p in pairs) != 60420:
        raise ValueError('source pair/resource count differs from frozen baseline')
    return pairs


def known_original_glyphs(pairs):
    document = json.loads((ROOT/'reports/codec-original-glyph-maps.json').read_text(encoding='utf-8'))
    if document.get('revision') != 2:
        raise ValueError('manual original map revision must be explicitly reviewed')
    stages = {p['stage']:p for p in pairs}
    known = {}
    for record in document['manual_sources']:
        font = stages[record['stage']]['font']
        start = record['index']*144
        glyph = font[start:start+144]
        if sha(glyph) != record['glyph_sha256']:
            raise ValueError('manual map source glyph hash mismatch')
        char = record['unicode']
        if len(char) != 1:
            raise ValueError('manual glyph must be one Unicode scalar')
        previous = known.setdefault(record['glyph_sha256'],char)
        if previous != char:
            raise ValueError('contradictory known glyph label')
    return known, document


def parse_merged_glyph_map(path: Path | None) -> dict:
    if path is None:
        return {}
    document = json.loads(path.read_text(encoding='utf-8'))
    if document.get('schema') != 'acd1-glyph-map-merged-v1' or document.get('source_iso_sha256') != SOURCE_ISO_SHA256:
        raise ValueError('unexpected merged glyph-map identity')
    for gid,proof in document.get('provenance',{}).items():
        if 'initial_manual_correction' in proof:
            from acd1_original_map_policy import REPORT,REPORT_SHA,validate_initial_correction
            correction=proof['initial_manual_correction']
            if not any(item.get('path')==REPORT and item.get('sha256')==REPORT_SHA for item in document.get('input_files',[])):
                raise ValueError('Initial-manual correction report pin missing from merged-map input audit')
            validate_initial_correction(gid,correction['original_initial_manual_unicode'],document['mapping'][gid],
                                        proof['original_2bpp_sha256'],correction['supersedes_initial_manual']['source_packed_hex'],correction)
    return document['mapping']


def glyph_catalog(pairs,known,extra,extra_provenance=None):
    extra_provenance=extra_provenance or {}
    glyphs, ids, by_stage = {}, {}, {}
    for pair in pairs:
        stage = pair['stage']; font = pair['font']; indexed = []
        for index in range(len(font or b'')//144):
            packed = font[index*144:(index+1)*144]
            digest = sha(packed); glyph_id = 'g24_'+digest[:16]
            if glyph_id in ids and ids[glyph_id] != digest:
                raise ValueError('stable glyph-ID prefix collision')
            ids[glyph_id] = digest
            if glyph_id not in glyphs:
                char = known.get(digest)
                if glyph_id in extra:
                    if char is not None and extra[glyph_id] != char:
                        from acd1_original_map_policy import validate_initial_correction
                        proof=extra_provenance.get(glyph_id,{}).get('initial_manual_correction')
                        if proof is None:raise ValueError('OCR contradicts known manual glyph without exact pinned initial correction')
                        validate_initial_correction(glyph_id,char,extra[glyph_id],digest,packed.hex(),proof)
                    char = extra[glyph_id]
                glyphs[glyph_id] = dict(glyph_id=glyph_id,sha256=digest,packed_hex=packed.hex(),
                                        side=24,bit_depth=2,packing='MSB-first; four pixels per byte',
                                        unicode=char,reading_source='manual_original_map' if digest in known else ('ocr_merged' if char is not None else None),
                                        origins=[],occurrences_total=0,occurrences_by_stage={},examples=[],
                                        blank=not any(packed),initial_manual_known=digest in known)
                if glyph_id in extra_provenance:
                    proof=extra_provenance[glyph_id]
                    if proof['original_2bpp_sha256']!=digest or proof['unicode']!=char:
                        raise ValueError('final-map provenance does not match original point data/label')
                    glyphs[glyph_id].update(reading_source=proof['reading_source'],
                                            source_unicode_proven=proof.get('source_unicode_proven',False),
                                            unicode_aliases=proof.get('unicode_aliases',[]),
                                            manual_visual_symbol_carrier=proof.get('manual_visual_symbol_carrier',False),
                                            preserve_original_2byte_encoding=proof.get('preserve_original_2byte_encoding',False),
                                            preserve_original_packed_glyph=proof.get('preserve_original_packed_glyph',False),
                                            may_reencode_original_from_carrier=proof.get('may_reencode_original_from_carrier'),
                                            reading_decision_sources=proof.get('decision_sources',[]))
                    if 'initial_manual_correction' in proof:
                        glyphs[glyph_id]['initial_manual_correction']=proof['initial_manual_correction']
            glyphs[glyph_id]['origins'].append(dict(stage=stage,local_index=index))
            indexed.append(glyph_id)
        by_stage[stage] = indexed
    if set(extra)-set(glyphs):
        raise ValueError('merged map contains glyph IDs outside original font catalog')
    return glyphs,by_stage


def decoded_resource(raw: bytes,indexed: list[str],glyphs: dict):
    parsed = tokenize(raw)
    if not parsed['terminated'] or rebuild_tokens(parsed) != raw:
        raise ValueError('resource token roundtrip/terminator failure')
    text,refs,unknown = [],[],[]
    for token in parsed['tokens']:
        if 'local_glyph_index' not in token:
            text.append(token['display'])
            continue
        index = token['local_glyph_index']
        if not 0 <= index < len(indexed):
            raise ValueError('local glyph reference outside stage font')
        glyph_id = indexed[index]; glyph=glyphs[glyph_id]
        refs.append([token['offset'],index])
        if glyph['unicode'] is None:
            text.append('<GLYPH:'+glyph_id+'>')
            if glyph_id not in unknown:
                unknown.append(glyph_id)
        else:
            text.append(glyph['unicode'])
    return ''.join(text),refs,unknown,parsed


def ocr_images(output: Path,glyphs: dict,catalog_sha256: str):
    pending = sorted((g for g in glyphs.values() if g['unicode'] is None),
                     key=lambda g:(-g['occurrences_total'],g['glyph_id']))
    page_dir=output/'ocr/pages';page_dir.mkdir(parents=True,exist_ok=True)
    pages=[];inputs=[];cols=8;rows=8;cw=168;ch=156;header=48;scale=4
    label=ImageFont.load_default(size=12)
    for start in range(0,len(pending),cols*rows):
        group=pending[start:start+cols*rows];page_no=len(pages)+1
        image=Image.new('RGB',(cols*cw,header+rows*ch),'white');draw=ImageDraw.Draw(image)
        draw.text((8,5),f'ULJM05001 original glyph OCR | page {page_no:03d} | 24x24 source, nearest x4',font=label,fill='black')
        draw.text((8,25),'Read original Japanese forms; do not translate or normalize. Uncertain readings must abstain.',font=label,fill='black')
        cells=[]
        for cell,glyph in enumerate(group):
            x=cell%cols*cw;y=header+cell//cols*ch;number=start+cell+1
            values=[((byte >> shift)&3)*85 for byte in bytes.fromhex(glyph['packed_hex']) for shift in (6,4,2,0)]
            bitmap=Image.new('L',(24,24));bitmap.putdata(values)
            bitmap=ImageOps.invert(bitmap).resize((24*scale,24*scale),Image.Resampling.NEAREST)
            draw.rectangle((x,y,x+cw-1,y+ch-1),outline='#b0b0b0')
            draw.text((x+5,y+3),f'{number:04d} | freq {glyph["occurrences_total"]}',font=label,fill='black')
            draw.text((x+5,y+22),glyph['glyph_id'],font=label,fill='black')
            image.paste(bitmap,(x+(cw-24*scale)//2,y+48))
            cells.append(dict(number=number,glyph_id=glyph['glyph_id'],cell_box=[x,y,x+cw,y+ch],
                              glyph_box=[x+(cw-96)//2,y+48,x+(cw-96)//2+96,y+144]))
            inputs.append(dict(number=number,glyph_id=glyph['glyph_id'],glyph_sha256=glyph['sha256'],
                               occurrences=glyph['occurrences_total'],page=f'pages/page-{page_no:03d}.png',
                               examples=glyph['examples']))
        path=page_dir/f'page-{page_no:03d}.png';image.save(path)
        pages.append(dict(page=page_no,path=f'pages/{path.name}',sha256=sha(path.read_bytes()),cells=cells))
    manifest=dict(schema='acd1-glyph-ocr-input-v1',source_iso_sha256=SOURCE_ISO_SHA256,
                  catalog_sha256=catalog_sha256,pending_glyphs=len(pending),pages=pages,glyphs=inputs)
    write_json(output/'ocr/input-manifest.json',manifest)
    contract=dict(schema='acd1-glyph-ocr-output-contract-v1',
                  required_document_schema='acd1-glyph-ocr-v1',catalog_sha256=catalog_sha256,
                  rules=[
                      'Only read the original glyph; do not translate Japanese forms to simplified Chinese.',
                      'Return the stable glyph_id printed in its cell; numbers are display aids only.',
                      'Each readable glyph must have exactly one Unicode scalar. Do not apply NFC/NFKC or other normalization.',
                      'For ambiguous/unreadable glyphs set unicode=null and status=uncertain/unreadable; candidates may hold at most four one-character alternatives.',
                      'Do not infer a missing glyph, silently omit an expected cell, or substitute a question mark.',
                      'A page response may contain only that page. Its expected IDs must be checked by the caller before retrying or merging.',
                      'OCR readability is machine evidence; it is not user acceptance or an independent accuracy guarantee.',
                  ],
                  example_response=dict(schema='acd1-glyph-ocr-v1',catalog_sha256=catalog_sha256,
                                        glyphs=[dict(glyph_id=pending[0]['glyph_id'] if pending else 'g24_...',unicode=None,
                                                     status='uncertain',candidates=['漢','漢'],note='Describe the visible ambiguous stroke; do not guess.')]),
                  json_schema={'type':'object','required':['schema','catalog_sha256','glyphs'],
                               'properties':{'schema':{'const':'acd1-glyph-ocr-v1'},'catalog_sha256':{'const':catalog_sha256},
                                             'glyphs':{'type':'array','items':{'type':'object','required':['glyph_id','unicode','status'],
                                                                                'properties':{'glyph_id':{'type':'string','pattern':'^g24_[0-9a-f]{16}$'},
                                                                                              'unicode':{'type':['string','null'],'minLength':1,'maxLength':1},
                                                                                              'status':{'enum':['readable','uncertain','unreadable']},
                                                                                              'candidates':{'type':'array','maxItems':4,'items':{'type':'string','minLength':1,'maxLength':1}},
                                                                                              'note':{'type':'string'}}}}}})
    write_json(output/'ocr/output-contract.json',contract)
    return manifest


def prepare(output: Path,glyph_map: Path | None):
    if output.exists():
        raise FileExistsError('Choose a new preparation directory; existing evidence is never overwritten')
    pairs=open_sources();known,manual=known_original_glyphs(pairs)
    extra=parse_merged_glyph_map(glyph_map)
    extra_provenance=json.loads(glyph_map.read_text(encoding='utf-8')).get('provenance',{}) if glyph_map else {}
    glyphs,indexed=glyph_catalog(pairs,known,extra,extra_provenance)
    # All source validation above occurs before creating a new output directory.
    output.mkdir(parents=True)
    source_manifest=[];units={};statistics=Counter();raw_path=output/'source-records.jsonl'
    with raw_path.open('x',encoding='utf-8',newline='\n') as stream:
        for pair in pairs:
            stage=pair['stage'];a=pair['gcx'];b=pair['fcx'];font_refs=Counter()
            source_manifest.append(dict(stage=stage,gcx=relative(pair['gcx_path']),fcx=relative(pair['fcx_path']),
                                        gcx_sha256=sha(a.original),fcx_sha256=sha(b.original),
                                        resource_count=len(a.table),resource_pairs_equal=True,
                                        gcx_font_count=len(indexed[stage]),local_index_to_glyph_id=indexed[stage]))
            for index,table in enumerate(a.table):
                raw=a.resource(index);text,refs,unknown,parsed=decoded_resource(raw,indexed[stage],glyphs)
                record_id=f'ULJM05001:{stage}:{index}'
                # Equality of the paired pools was checked before deduplicating them.
                if b.resource(index) != raw:
                    raise ValueError('paired resource byte mismatch')
                has_kana=any(0x3040<=ord(c)<=0x30ff for c in text)
                visible=re.sub(r'<[^>]*>','',text).strip()
                kind='japanese_candidate' if refs or has_kana else ('control_only' if not visible else 'international_or_ascii')
                unit_digest=sha(text.encode('utf-8'));unit_id='u_'+unit_digest[:20]
                if unit_id in units and units[unit_id]['source_text'] != text:
                    raise ValueError('translation unit-ID prefix collision')
                if unit_id not in units:
                    units[unit_id]=dict(unit_id=unit_id,source_text=text,source_text_sha256=unit_digest,
                                        text_kind=kind,unknown_glyph_ids=unknown,
                                        dedup_candidate_only=True,source_record_ids=[])
                units[unit_id]['source_record_ids'].append(record_id)
                tags=protected_markup(raw);layout=resource_text_layout(raw)
                record=dict(record_id=record_id,stage=stage,index=index,unit_id=unit_id,
                            table_flags=table>>24,relative_offset=a.ranges[index][0],slot_bytes=len(raw),
                            gcx_file_offset=a.absolute_start+a.ranges[index][0],
                            fcx_file_offset=b.absolute_start+b.ranges[index][0],
                            original_sha256=sha(raw),original_hex=raw.hex(),source_text=text,
                            unknown_glyph_ids=unknown,local_glyph_refs=refs,
                            protected_tags_hex=tags,layout=layout,text_kind=kind,
                            previous_record_id=f'ULJM05001:{stage}:{index-1}' if index else None,
                            next_record_id=f'ULJM05001:{stage}:{index+1}' if index+1<len(a.table) else None,
                            style_bits_by_offset=[[t['offset'],t['style_bits']] for t in parsed['tokens'] if t['style_bits']],
                            paired_resources=['scenerio.gcx','localfont.fcx'])
                stream.write(json.dumps(record,ensure_ascii=False,separators=(',',':'))+'\n')
                statistics['records']+=1;statistics[kind]+=1
                statistics['records_with_unknown_glyphs']+=bool(unknown)
                for offset,local in refs:
                    glyph=glyphs[indexed[stage][local]];glyph['occurrences_total']+=1
                    glyph['occurrences_by_stage'][stage]=glyph['occurrences_by_stage'].get(stage,0)+1
                    font_refs[local]+=1
                    if len(glyph['examples'])<3 and record_id not in glyph['examples']:
                        glyph['examples'].append(record_id)
            source_manifest[-1]['local_index_occurrences']={str(k):v for k,v in sorted(font_refs.items())}
    catalog=dict(schema='acd1-original-glyph-catalog-v1',source_iso_sha256=SOURCE_ISO_SHA256,
                  manual_map_revision=manual['revision'],manual_source_entries=len(manual['manual_sources']),
                  merged_map=relative(glyph_map) if glyph_map else None,
                  unique_glyphs=len(glyphs),glyphs=[glyphs[k] for k in sorted(glyphs)])
    catalog_sha=write_json(output/'catalog/glyphs.json',catalog)
    write_json(output/'catalog/stage-fonts.json',dict(schema='acd1-stage-font-reference-v1',stages=source_manifest))
    units_path=output/'translation-units.jsonl'
    with units_path.open('x',encoding='utf-8',newline='\n') as stream:
        for key in sorted(units):
            unit=units[key];unit['reference_count']=len(unit['source_record_ids'])
            stream.write(json.dumps(unit,ensure_ascii=False,separators=(',',':'))+'\n')
    manifest=ocr_images(output,glyphs,catalog_sha)
    summary=dict(schema='acd1-translation-preparation-v1',source_iso_sha256=SOURCE_ISO_SHA256,
                  expected_pairs=43,scanned_pairs=len(pairs),regular_font_pairs=sum(p['font'] is not None for p in pairs),
                  expected_source_slots=60420,scanned_source_slots=statistics['records'],failed=0,skipped=0,
                  paired_physical_slots=statistics['records']*2,
                  physical_24px_glyphs=sum(len(p['font'] or b'')//144 for p in pairs),
                  unique_24px_glyphs=len(glyphs),manual_known_unique=sum(g['initial_manual_known'] for g in glyphs.values()),
                  resolved_unique=sum(g['unicode'] is not None for g in glyphs.values()),pending_ocr_unique=manifest['pending_glyphs'],
                  local_glyph_occurrences=sum(g['occurrences_total'] for g in glyphs.values()),
                  source_kind_counts=dict(statistics),dedup_candidate_units=len(units),
                  fully_readable_units=sum(not u['unknown_glyph_ids'] for u in units.values()),
                  ocr_pending_units=sum(bool(u['unknown_glyph_ids']) for u in units.values()),
                  catalog_sha256=catalog_sha,source_records_sha256=sha(raw_path.read_bytes()),
                  translation_units_sha256=sha(units_path.read_bytes()),ocr_pages=len(manifest['pages']),
                  source_inputs=source_manifest,
                  limits=['Point-identical glyphs are deduplicated; Unicode homographs and distinct point patterns are not silently merged.',
                          'Translation units are candidates, not permission to broadcast across different contexts.',
                          'Source fonts/indices stay unchanged; this tool does not allocate Chinese glyphs or build a disc.',
                          'Every paired source slot is exported. Actual single-player scope and image/BOOT text coverage remain separate work.',
                          'Unresolved glyphs remain stable GLYPH tokens. Do not start translating affected units by guessing.'])
    write_json(output/'summary.json',summary)
    return {k:summary[k] for k in ['scanned_source_slots','unique_24px_glyphs','manual_known_unique','pending_ocr_unique','dedup_candidate_units','fully_readable_units','ocr_pages']}


def valid_scalar(char):
    return isinstance(char,str) and len(char)==1 and not 0xd800<=ord(char)<=0xdfff and ord(char)>=0x20 and char not in '<>\x7f'


def verify_preparation(directory: Path):
    summary=json.loads((directory/'summary.json').read_text(encoding='utf-8'))
    catalog_raw=(directory/'catalog/glyphs.json').read_bytes();catalog=json.loads(catalog_raw.decode('utf-8'))
    glyphs={g['glyph_id']:g for g in catalog['glyphs']}
    if sha(catalog_raw)!=summary['catalog_sha256']:
        raise ValueError('catalog hash mismatch')
    for name,key in [('source-records.jsonl','source_records_sha256'),('translation-units.jsonl','translation_units_sha256')]:
        if sha((directory/name).read_bytes())!=summary[key]:
            raise ValueError(f'{name} hash mismatch')
    pairs=open_sources();by_stage={p['stage']:p for p in pairs}
    stage_map=json.loads((directory/'catalog/stage-fonts.json').read_text(encoding='utf-8'))['stages']
    indexed={s['stage']:s['local_index_to_glyph_id'] for s in stage_map}
    origin_count=0
    for stage,ids in indexed.items():
        font=by_stage[stage]['font'] or b''
        if len(ids)*144!=len(font):
            raise ValueError('font-index cardinality mismatch')
        for index,glyph_id in enumerate(ids):
            if sha(font[index*144:(index+1)*144])!=glyphs[glyph_id]['sha256']:
                raise ValueError('catalog glyph differs from original font')
            origin_count+=1
    records={};frequency=Counter()
    with (directory/'source-records.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            record=json.loads(line);rid=record['record_id'];raw=bytes.fromhex(record['original_hex'])
            if rid in records or sha(raw)!=record['original_sha256'] or len(raw)!=record['slot_bytes']:
                raise ValueError('duplicate source ID or corrupt raw slot')
            pair=by_stage[record['stage']]
            # Verify exported bytes using absolute raw-file slicing, independently of resource().
            for key,offset_key in [('gcx','gcx_file_offset'),('fcx','fcx_file_offset')]:
                start=record[offset_key]
                if pair[key].original[start:start+len(raw)]!=raw:
                    raise ValueError('export differs from original file at its recorded byte offset')
            layout=record['layout'];boundary=layout['preserved_tail_offset']
            if raw[boundary:].hex()!=layout['preserved_tail_hex']:
                raise ValueError('opaque tail export mismatch')
            for offset,index in record['local_glyph_refs']:
                if not 0<=offset<len(raw)-1 or not 0<=index<len(indexed[record['stage']]):
                    raise ValueError('exported glyph reference outside original boundaries')
                frequency[indexed[record['stage']][index]]+=1
            records[rid]=(record['unit_id'],record['source_text'])
    unit_refs=set();unit_count=0
    with (directory/'translation-units.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            unit=json.loads(line);unit_count+=1
            if sha(unit['source_text'].encode('utf-8'))!=unit['source_text_sha256']:
                raise ValueError('unit source-text hash mismatch')
            for rid in unit['source_record_ids']:
                if rid in unit_refs or records.get(rid)!=(unit['unit_id'],unit['source_text']):
                    raise ValueError('unit source reference lost, duplicated or mismatched')
                unit_refs.add(rid)
    if unit_refs!=set(records) or len(records)!=60420:
        raise ValueError('unit/reference coverage mismatch')
    for glyph_id,glyph in glyphs.items():
        if frequency[glyph_id]!=glyph['occurrences_total']:
            raise ValueError('glyph frequency accounting mismatch')
    manifest=json.loads((directory/'ocr/input-manifest.json').read_text(encoding='utf-8'))
    if manifest['catalog_sha256']!=sha(catalog_raw):
        raise ValueError('OCR/catalog binding mismatch')
    expected={k for k,g in glyphs.items() if g['unicode'] is None};seen=set();pixels=0
    for page in manifest['pages']:
        path=directory/'ocr'/page['path']
        if sha(path.read_bytes())!=page['sha256']:
            raise ValueError('OCR page image hash mismatch')
        image=Image.open(path).convert('L')
        for cell in page['cells']:
            gid=cell['glyph_id']
            if gid in seen or gid not in expected:
                raise ValueError('OCR cell duplicated or unexpected')
            packed=bytes.fromhex(glyphs[gid]['packed_hex'])
            values=[255-((byte>>shift)&3)*85 for byte in packed for shift in (6,4,2,0)]
            reference=Image.new('L',(24,24));reference.putdata(values)
            reference=reference.resize((96,96),Image.Resampling.NEAREST)
            if image.crop(cell['glyph_box']).tobytes()!=reference.tobytes():
                raise ValueError('OCR glyph pixels do not equal original point data')
            seen.add(gid);pixels+=96*96
    if seen!=expected:
        raise ValueError('OCR unknown-glyph coverage mismatch')
    result=dict(schema='acd1-preparation-verification-v1',source_iso_sha256=SOURCE_ISO_SHA256,
                source_files_checked=86,font_origins_checked=origin_count,source_slots_checked=len(records),
                source_bytes_independent_slicing=True,units_checked=unit_count,all_source_references_exactly_once=True,
                glyph_frequencies_checked=len(glyphs),ocr_cells_checked=len(seen),ocr_pixels_checked=pixels,
                failed=0,skipped=0,catalog_sha256=sha(catalog_raw))
    write_json(directory/'verification.json',result)
    return result


def readable_views(directory: Path):
    records={}
    with (directory/'source-records.jsonl').open(encoding='utf-8') as stream:
        for line in stream:
            r=json.loads(line);records[r['record_id']]=r
    view_dir=directory/'views'
    if view_dir.exists():
        raise FileExistsError('readable views already exist; choose a new preparation output')
    view_dir.mkdir();streams={};counts=Counter();units_count=0
    names={'japanese_candidate':'readable-japanese-candidates.jsonl',
           'international_or_ascii':'preserve-international-or-ascii.jsonl',
           'control_only':'preserve-controls.jsonl'}
    try:
        streams={key:(view_dir/name).open('x',encoding='utf-8',newline='\n') for key,name in names.items()}
        with (directory/'translation-units.jsonl').open(encoding='utf-8') as source:
            for line in source:
                unit=json.loads(line)
                if unit['unknown_glyph_ids']:
                    continue
                refs=[];contexts=[]
                for rid in unit['source_record_ids']:
                    r=records[rid]
                    refs.append(dict(record_id=rid,stage=r['stage'],index=r['index'],
                                     original_sha256=r['original_sha256'],slot_bytes=r['slot_bytes'],
                                     text_budget=r['layout']['max_bytes'],opaque_tail=r['layout']['preserved_tail_hex'],
                                     table_flags=r['table_flags'],protected_tags_hex=r['protected_tags_hex']))
                    if len(contexts)<3:
                        def nearby(key):
                            other=records.get(r[key])
                            return dict(record_id=other['record_id'],source_text=other['source_text']) if other else None
                        contexts.append(dict(record_id=rid,previous=nearby('previous_record_id'),next=nearby('next_record_id')))
                kind=unit['text_kind'];out=dict(unit)
                out.update(workflow_state='ready_for_scope_review' if kind=='japanese_candidate' else 'preserve_original',
                           references=refs,representative_contexts=contexts,
                           format_placeholders=re.findall(r'%(?:\d+\$)?[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlLzjt]*[diuoxXfFeEgGaAcsp%]',unit['source_text']),
                           numeric_literals=re.findall(r'\d+(?:\.\d+)?',unit['source_text']),
                           context_category='unclassified; source locations are evidence, not mode attribution',
                           translation_contract='Translate Japanese only. Preserve original English, control identifiers, placeholders, numbers and raw per-slot contract. Do not broadcast without every reference check.')
                streams[kind].write(json.dumps(out,ensure_ascii=False,separators=(',',':'))+'\n')
                counts[kind]+=1;counts[kind+'_source_references']+=len(refs);units_count+=1
    finally:
        for stream in streams.values():stream.close()
    result=dict(schema='acd1-readable-work-views-v1',readable_units=units_count,counts=dict(counts),
                files=names,ocr_pending_units_excluded=True,
                note='Language/control categories only. Single-player scope, semantic context splitting and final translation acceptance remain separate checks.')
    write_json(view_dir/'summary.json',result)
    return result


def merge_ocr(catalog_path: Path,input_paths: list[Path],output: Path):
    raw=catalog_path.read_bytes();catalog=json.loads(raw.decode('utf-8'));catalog_hash=sha(raw)
    if catalog.get('source_iso_sha256') != SOURCE_ISO_SHA256:
        raise ValueError('catalog source identity mismatch')
    by_id={g['glyph_id']:g for g in catalog['glyphs']}
    mapping={g['glyph_id']:g['unicode'] for g in by_id.values() if g['unicode'] is not None}
    responses={};inputs=[]
    for path in input_paths:
        document=json.loads(path.read_text(encoding='utf-8'))
        if document.get('schema') != 'acd1-glyph-ocr-v1' or document.get('catalog_sha256') != catalog_hash:
            raise ValueError(f'OCR input schema/catalog mismatch: {path}')
        inputs.append(dict(path=relative(path),sha256=sha(path.read_bytes())))
        for result in document['glyphs']:
            glyph_id=result['glyph_id'];char=result['unicode'];status=result['status']
            if glyph_id not in by_id or status not in ('readable','uncertain','unreadable'):
                raise ValueError('unknown glyph ID or OCR status')
            candidates=result.get('candidates',[])
            if len(candidates)>4 or any(not valid_scalar(c) for c in candidates):
                raise ValueError('invalid OCR alternatives')
            if status=='readable':
                if not valid_scalar(char):
                    raise ValueError('readable OCR requires exactly one printable Unicode scalar')
                if glyph_id in mapping and mapping[glyph_id]!=char:
                    raise ValueError(f'OCR contradicts accepted/manual mapping: {glyph_id}')
                mapping[glyph_id]=char
            elif char is not None:
                raise ValueError('uncertain/unreadable OCR must keep unicode=null')
            if glyph_id in responses and responses[glyph_id]!=result:
                raise ValueError(f'conflicting duplicate OCR response: {glyph_id}')
            responses[glyph_id]=result
    pending=[glyph_id for glyph_id in sorted(by_id) if glyph_id not in mapping]
    result=dict(schema='acd1-glyph-map-merged-v1',source_iso_sha256=SOURCE_ISO_SHA256,
                source_catalog_sha256=catalog_hash,input_files=inputs,mapping=mapping,
                pending_glyph_ids=pending,ocr_responses=responses,
                note='Original Unicode labels only; no simplification/normalization applied. OCR evidence is not user acceptance.')
    write_json(output,result)
    return dict(mapping=len(mapping),pending=len(pending),ocr_responses=len(responses),output=str(output))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare');p.add_argument('--output',type=Path,required=True);p.add_argument('--glyph-map',type=Path)
    p=sub.add_parser('merge-ocr');p.add_argument('--catalog',type=Path,required=True);p.add_argument('--input',type=Path,action='append',required=True);p.add_argument('--output',type=Path,required=True)
    p=sub.add_parser('verify');p.add_argument('--input',type=Path,required=True)
    p=sub.add_parser('readable-views');p.add_argument('--input',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='prepare':result=prepare(args.output,args.glyph_map)
    elif args.command=='merge-ocr':result=merge_ocr(args.catalog,args.input,args.output)
    elif args.command=='verify':result=verify_preparation(args.input)
    else:result=readable_views(args.input)
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':
    main()
