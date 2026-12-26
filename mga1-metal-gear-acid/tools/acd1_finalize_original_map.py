"""Finalize original-readable labels from pinned OCR and pixel adjudications.

This is not a voting merge. Manual conflicts require an explicit supersedes
edge; unresolved OCR disagreements or unchecked duplicate-label peers fail.
No API, source font write or accepted-disc change occurs.
"""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
import hashlib
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[1]
BASE=ROOT/'work/translation-prep-v001'
CATALOG_SHA='ed2f0bb1e81f566533f33deca7e5b3e0cc9ed4bf2ab08b44995c735c5f07fb53'
ISO_SHA='f3c26f9ec04277b162aa41fa9a9a2685ebe6d29193faf0544ce4e99358912475'
APPROVED_REVIEWS={
    'reports/ocr-manual-review-v001.json':'fd744b354cede450d43315c7f59d3d8da172990fc8dfd789f30de17510f50a53',
    'reports/ocr-comparison-review-v001.json':'ebd86affa1fe02a14cf2f5757e3b4c027c232b2fd06f23659e00e59a184e6809',
    'reports/ocr-comparison-review-v002.json':'8045988ac3114d8aaf216df097631e2b7fd7a8652b7d6f13d5d826a3981a83a7',
    'reports/ocr-comparison-review-v003.json':'0c9f798611f8a1caec264d7b244dbe3df79a14972d5e357153d1cdcdad8a474a',
    'reports/ocr-collision-peer-review-v004.json':'41c270a4067e463db92bc404843c34ae330c530813253fdd2f48d0cee360a191',
}
GRAPHIC_CARRIERS={
    'g24_2529adf67d3778b6':'_', 'g24_cc1defa3f786d1e4':'～',
    'g24_eed814c8fe6dfb0b':'=', 'g24_79b35f894cac3df9':'○',
    'g24_cb725f26121e4255':'■',
}


def sha(data):return hashlib.sha256(data).hexdigest()
def norm(path):return str(path).replace('\\','/')
def scalar(char):return isinstance(char,str) and len(char)==1 and char.isprintable() and char not in '<>\x7f'
def read_json(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def load_pass(folder,manifest,pending):
    by_page={p['page']:p for p in manifest['pages']};seen_pages=set();all_rows={};inputs=[]
    for path in sorted(folder.glob('page-*.json')):
        match=re.fullmatch(r'page-(\d{3})(?:-manual)?\.json',path.name)
        if match is None:raise ValueError(f'Unexpected OCR result filename: {path}')
        page_no=int(match.group(1))
        if page_no in seen_pages or page_no not in by_page:raise ValueError('OCR page duplicated/unknown')
        seen_pages.add(page_no);page=by_page[page_no];raw=path.read_bytes();wrapper=json.loads(raw.decode('utf-8'));response=wrapper.get('response',wrapper)
        if response.get('schema')!='acd1-glyph-ocr-v1' or response.get('catalog_sha256')!=CATALOG_SHA:
            raise ValueError(f'OCR schema/catalog mismatch: {path}')
        binding=wrapper.get('input',{})
        if binding.get('catalog_sha256',CATALOG_SHA)!=CATALOG_SHA or binding.get('image_sha256',page['sha256'])!=page['sha256']:
            raise ValueError(f'OCR image/catalog input binding mismatch: {path}')
        expected={c['glyph_id'] for c in page['cells']};rows={}
        for result in response['glyphs']:
            gid=result['glyph_id'];char=result['unicode'];status=result['status']
            if gid in rows or gid not in expected or gid not in pending:raise ValueError('OCR glyph ID duplicated or wrong page')
            if status not in ('readable','uncertain','unreadable') or (status=='readable' and not scalar(char)) or (status!='readable' and char is not None):
                raise ValueError('Invalid OCR readability/Unicode contract')
            rows[gid]=dict(unicode=char,status=status,candidates=result.get('candidates',[]),note=result.get('note',''),
                           input_file=norm(path.relative_to(ROOT)),input_file_sha256=sha(raw),page=page_no)
        if set(rows)!=expected:raise ValueError(f'OCR page coverage incomplete: {path}')
        all_rows.update(rows);inputs.append(dict(path=norm(path.relative_to(ROOT)),sha256=sha(raw),page=page_no,count=len(rows)))
    if seen_pages!=set(by_page) or set(all_rows)!=pending:raise ValueError('OCR pass coverage differs from all pending glyphs')
    return all_rows,inputs


def load_reviews(glyphs,additional_pins):
    approved=dict(APPROVED_REVIEWS)
    for path,digest in additional_pins:
        name=norm(path)
        if name in approved and approved[name]!=digest:raise ValueError('Additional pin contradicts a frozen approved review')
        approved[name]=digest
    claims=defaultdict(list);inputs=[];supersedes=[];documents={}
    for name,expected_sha in sorted(approved.items()):
        path=ROOT/name;raw=path.read_bytes()
        if sha(raw)!=expected_sha:raise ValueError(f'Approved review hash changed: {name}')
        document=json.loads(raw.decode('utf-8'));documents[name]=document;inputs.append(dict(path=name,sha256=expected_sha))
        if document.get('skipped',0):raise ValueError('Approved review has skipped items')
        if document.get('catalog_sha256',CATALOG_SHA)!=CATALOG_SHA:raise ValueError('Review catalog mismatch')
        for field in ('reviews','symbol_carrier_decisions','supplemental_decisions'):
            for index,record in enumerate(document.get(field,[])):
                gid=record['glyph_id'];char=record.get('manual_unicode')
                if gid not in glyphs:raise ValueError('Review glyph outside original catalog')
                if record.get('source_sha256',glyphs[gid]['sha256'])!=glyphs[gid]['sha256']:raise ValueError('Review point-data hash mismatch')
                if record.get('source_packed_hex') is not None and sha(bytes.fromhex(record['source_packed_hex']))!=glyphs[gid]['sha256']:
                    raise ValueError('Review source point data changed')
                if char is not None and not scalar(char):raise ValueError('Review readable label is not one scalar')
                claim=dict(report=name,field=field,index=index,unicode=char,verdict=record.get('verdict'),
                           reason=record.get('reason',''),record=record)
                claims[gid].append(claim)
                edges=record.get('supersedes',[]);edges=[edges] if isinstance(edges,dict) else edges
                for edge in edges:
                    if edge['glyph_id']!=gid:raise ValueError('Supersedes edge targets a different glyph')
                    supersedes.append(dict(by_report=name,by_field=field,by_index=index,glyph_id=gid,
                                           report=norm(edge['report']),prior_manual_unicode=edge.get('prior_manual_unicode'),
                                           new_unicode=char,scope=edge.get('scope')))
    for edge in supersedes:
        targets=[c for c in claims[edge['glyph_id']] if c['report']==edge['report'] and c['unicode']==edge['prior_manual_unicode']]
        if not targets:raise ValueError(f'Supersedes edge has no matching original claim: {edge}')
    return claims,inputs,supersedes,documents


def finalize(output,additional_pins=None):
    output=Path(output)
    if output.exists():raise FileExistsError('Final original map already exists; preserve it and choose a new version')
    catalog_raw=(BASE/'catalog/glyphs.json').read_bytes()
    if sha(catalog_raw)!=CATALOG_SHA:raise ValueError('Frozen OCR source catalog hash mismatch')
    catalog=json.loads(catalog_raw.decode('utf-8'));glyphs={g['glyph_id']:g for g in catalog['glyphs']}
    pending={gid for gid,g in glyphs.items() if g['unicode'] is None};manifest=read_json(BASE/'ocr/input-manifest.json')
    if manifest['catalog_sha256']!=CATALOG_SHA or len(glyphs)!=1448 or len(pending)!=1277:raise ValueError('Original catalog cardinality/binding changed')
    first,first_inputs=load_pass(BASE/'ocr/results',manifest,pending)
    second,second_inputs=load_pass(BASE/'ocr/independent-results',manifest,pending)
    claims,review_inputs,edges,documents=load_reviews(glyphs,additional_pins or [])
    mapping={};provenance={};audit=[];unknown=[];manual_set=set()
    for gid,glyph in sorted(glyphs.items()):
        all_claims=claims.get(gid,[]);active=[];withdrawn=[]
        for claim in all_claims:
            matches=[e for e in edges if e['glyph_id']==gid and e['report']==claim['report'] and e['prior_manual_unicode']==claim['unicode']]
            if matches:withdrawn.append(dict(report=claim['report'],field=claim['field'],unicode=claim['unicode'],superseded_by=matches))
            elif claim['unicode'] is not None:active.append(claim)
        chars={c['unicode'] for c in active}
        if len(chars)>1:
            raise ValueError(f'Conflicting manual labels without supersedes: {gid} {[(c["report"],c["unicode"]) for c in active]}')
        sources=[];aliases=[];is_graphic=gid in GRAPHIC_CARRIERS
        if chars:
            char=next(iter(chars));manual_set.add(gid);method='manual_original_pixel_adjudication'
            if glyph['unicode'] is not None and glyph['unicode']!=char:
                from acd1_original_map_policy import approved_proof,validate_initial_correction
                candidates=[c for c in active if c['record'].get('supersedes_initial_manual') is not None]
                expected=approved_proof()
                if len(candidates)!=1:raise ValueError('Initial manual contradiction requires exactly one pinned correction')
                candidate=candidates[0]
                bound=dict(report=candidate['report'],report_sha256=next(x['sha256'] for x in review_inputs if x['path']==candidate['report']),
                           field=candidate['field'],index=candidate['index'],supersedes_initial_manual=candidate['record']['supersedes_initial_manual'],
                           original_initial_manual_unicode=glyph['unicode'],corrected_readable_unicode=char,
                           original_point_bytes_unchanged=True,initial_manual_claim_count=len(candidate['record']['supersedes_initial_manual']['matching_initial_stage_map_claims']))
                validate_initial_correction(gid,glyph['unicode'],char,glyph['sha256'],glyph['packed_hex'],bound)
            sources=[dict(report=c['report'],field=c['field'],index=c['index'],verdict=c['verdict'],reason=c['reason']) for c in active]
            for c in active:aliases.extend(c['record'].get('unicode_aliases',[]))
        elif glyph['unicode'] is not None:
            char=glyph['unicode'];method='manual_original_map';sources=[dict(report='reports/codec-original-glyph-maps.json',revision=2)]
        else:
            a,b=first[gid],second[gid]
            if a['status']=='readable' and b['status']=='readable' and a['unicode']==b['unicode']:
                char=a['unicode'];method='independent_ocr_agreement'
            else:
                unknown.append(dict(glyph_id=gid,first=a,second=b,manual_claims=all_claims));continue
        if not scalar(char):raise ValueError('Final label is invalid')
        if char in ('?','？') and gid not in manual_set and glyph['unicode'] is None:
            unknown.append(dict(glyph_id=gid,reason='Question-mark label requires explicit original-pixel acceptance'));continue
        if is_graphic:
            if char!=GRAPHIC_CARRIERS[gid]:raise ValueError('Graphic carrier disagrees with explicit approved carrier policy')
            if not all_claims:raise ValueError('Graphic carrier has no original-pixel evidence')
            method='manual_visual_symbol_carrier'
        aliases=list(dict.fromkeys(aliases))
        if gid=='g24_f61207a92f0cb97c':
            if char!='嘘' or '噓' not in aliases:raise ValueError('Explicit Japanese-readable variant carrier decision is incomplete')
            method='manual_readable_japanese_variant_carrier'
        mapping[gid]=char
        provenance[gid]=dict(glyph_id=gid,unicode=char,original_2bpp_sha256=glyph['sha256'],reading_source=method,
                             source_unicode_proven=False,source_format_is_unicode=False,
                             unicode_aliases=aliases,manual_visual_symbol_carrier=is_graphic,
                             preserve_original_2byte_encoding=is_graphic,preserve_original_packed_glyph=is_graphic,
                             may_reencode_original_from_carrier=False if is_graphic else None,
                             initial_manual_known=glyph['unicode'] is not None,
                             decision_sources=sources,original_point_bytes_unchanged=True)
        if glyph['unicode'] is not None and glyph['unicode']!=char:
            provenance[gid]['initial_manual_correction']=bound
        audit.append(dict(glyph_id=gid,final_unicode=char,reading_source=method,
                           first_pass=first.get(gid),second_pass=second.get(gid),initial_manual_unicode=glyph['unicode'],
                           manual_claims=[dict(report=c['report'],field=c['field'],index=c['index'],unicode=c['unicode'],verdict=c['verdict']) for c in all_claims],
                           superseded_claims=withdrawn,decision_sources=sources))
    if unknown:raise ValueError(f'True semantic/label unknowns remain: {json.dumps(unknown,ensure_ascii=False)}')
    duplicates=defaultdict(list)
    for gid,char in mapping.items():duplicates[char].append(gid)
    collisions=[]
    for char,ids in sorted(duplicates.items()):
        if len(ids)<2:continue
        unchecked=[gid for gid in ids if gid not in manual_set and glyphs[gid]['unicode'] is None]
        if unchecked:raise ValueError(f'Duplicate-label point peers lack pixel adjudication: {char} {unchecked}')
        collisions.append(dict(unicode=char,glyph_ids=ids,decision='All point peers have original-pixel/manual baseline evidence; distinct IDs and point bytes remain separate.'))
    if len(mapping)!=1448 or set(mapping)!=set(glyphs):raise ValueError('Final map coverage incomplete')
    counters=Counter(p['reading_source'] for p in provenance.values())
    disagreement_ids=[gid for gid in pending if first[gid]['unicode']!=second[gid]['unicode'] or first[gid]['status']!='readable' or second[gid]['status']!='readable']
    if any(gid not in manual_set for gid in disagreement_ids):raise ValueError('An OCR disagreement was accepted without original-pixel adjudication')
    result=dict(schema='acd1-glyph-map-merged-v1',source_iso_sha256=ISO_SHA,source_catalog_sha256=CATALOG_SHA,
                mapping=mapping,provenance=provenance,pending_glyph_ids=[],true_semantic_unknowns=[],
                input_files=first_inputs+second_inputs+review_inputs,
                audit=dict(expected_original_glyphs=1448,mapped_original_glyphs=len(mapping),first_pass_glyphs=len(first),second_pass_glyphs=len(second),
                           initial_manual_unique=171,manual_adjudicated_glyphs=len(manual_set),method_counts=dict(counters),
                           ocr_disagreements_or_uncertain=len(disagreement_ids),all_disagreements_have_pixel_decisions=True,
                           duplicate_label_groups=collisions,all_duplicate_label_peers_reviewed=True,
                           explicit_supersedes_edges=edges,glyph_decisions=audit),
                excluded_obsolete_suggestions=[dict(path='reports/ocr-variant-carrier-assessment.json',glyph_id='g24_2951db699320335e',withdrawn_label='覇/霸',replacement='靄',authority='reports/ocr-comparison-review-v003.json')],
                policy='Pinned original-pixel adjudications and explicit supersedes precede OCR. No majority vote, Unicode normalization, simplification or original glyph rewrite.',
                limitations='Independent agreement with targeted pixel checks makes a readable source map, not a claim of zero OCR or translation errors. Semantic review remains required.')
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2);stream.write('\n')
    return dict(output=str(output),glyphs=len(mapping),semantic_unknowns=0,disagreements=len(disagreement_ids),duplicate_label_groups=len(collisions),method_counts=dict(counters),sha256=sha(output.read_bytes()))


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--extra-review-pin',action='append',default=[],help='Explicit approved extra report pin: project-relative-path=full_sha256')
    args=parser.parse_args();additional=[]
    for value in args.extra_review_pin:
        path,digest=value.rsplit('=',1)
        if not re.fullmatch(r'[0-9a-f]{64}',digest):raise ValueError('Extra review pin requires a complete lowercase SHA256')
        additional.append((path,digest))
    print(json.dumps(finalize(args.output,additional),ensure_ascii=True))


if __name__=='__main__':main()
