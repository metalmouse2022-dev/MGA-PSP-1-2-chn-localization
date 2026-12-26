"""The single explicitly approved correction to the frozen initial manual map."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REPORT='reports/source-context-independent-pixel-review-v006.json'
REPORT_SHA='fa43b415ea0f80164750ff05f035ccee3edc3de7bcd57ca3ac113cfe3dcc9558'
CATALOG='work/translation-prep-v001/catalog/glyphs.json'
CATALOG_SHA='ed2f0bb1e81f566533f33deca7e5b3e0cc9ed4bf2ab08b44995c735c5f07fb53'
INITIAL='reports/codec-original-glyph-maps.json'
INITIAL_SHA='8a60a06be62a7886f695880c085468fbe95022c13448a62bf77277b95573a933'
GLYPH_ID='g24_ec23e4d06a332b76'
POINT_SHA='ec23e4d06a332b76e2fe1e7330be7b78a9ae48343f268a2b3bfad11249e43248'
OLD='間'
NEW='簡'


def sha(data):return hashlib.sha256(data).hexdigest()


def pinned(path,expected):
    raw=(ROOT/path).read_bytes()
    if sha(raw)!=expected:raise ValueError('Initial-manual correction evidence pin differs: '+path)
    return json.loads(raw.decode('utf-8'))


@lru_cache(maxsize=1)
def approved_proof():
    doc=pinned(REPORT,REPORT_SHA);catalog=pinned(CATALOG,CATALOG_SHA);initial=pinned(INITIAL,INITIAL_SHA)
    glyph=next(g for g in catalog['glyphs'] if g['glyph_id']==GLYPH_ID)
    matches=[(i,r) for i,r in enumerate(doc['reviews']) if r['glyph_id']==GLYPH_ID]
    if len(matches)!=1:raise ValueError('Unique initial-manual correction record missing')
    index,record=matches[0];edge=record['supersedes_initial_manual']
    expected=dict(report=INITIAL,revision=2,glyph_id=GLYPH_ID,expected_old_label=OLD,actual_manual_unicode=NEW,
                  source_sha256=POINT_SHA,expected_catalog_unicode=OLD,catalog_sha256=CATALOG_SHA,
                  initial_report_sha256=INITIAL_SHA,expected_initial_manual_stage='title',expected_initial_manual_index=81)
    if any(edge.get(k)!=v for k,v in expected.items()):raise ValueError('Initial-manual correction boundary differs')
    if initial['revision']!=2 or glyph['unicode']!=OLD or glyph['sha256']!=POINT_SHA:raise ValueError('Frozen initial point/label differs')
    packed=bytes.fromhex(glyph['packed_hex'])
    if len(packed)!=144 or sha(packed)!=POINT_SHA or edge['source_packed_hex']!=glyph['packed_hex'] or record['source_packed_hex']!=glyph['packed_hex']:
        raise ValueError('Initial-manual correction original 144 bytes differ')
    if record['manual_unicode']!=NEW or record['previous_readable_label']!=OLD or record['source_sha256']!=POINT_SHA:raise ValueError('Correction old/new point tuple differs')
    sources=[dict(list_index=i,stage=r['stage'],index=r['index'],unicode=r['unicode'],glyph_sha256=r['glyph_sha256'])
             for i,r in enumerate(initial['manual_sources']) if r['glyph_sha256']==POINT_SHA]
    if sources!=edge['matching_initial_manual_sources'] or len(sources)!=1 or sources[0]['stage']!='title' or sources[0]['index']!=81 or sources[0]['unicode']!=OLD:
        raise ValueError('Initial title81 manual-source binding differs')
    claims=[]
    for origin in glyph['origins']:
        stage=origin['stage'];local=origin['local_index']
        if initial['stages'][stage]['mapping'].get(str(local))!=OLD:raise ValueError('Initial stage-map label differs')
        claims.append(dict(stage=stage,index=local,expected_old_label=OLD))
    if len(claims)!=41 or claims!=edge['matching_initial_stage_map_claims']:raise ValueError('Initial 41-stage claim binding differs')
    return dict(report=REPORT,report_sha256=REPORT_SHA,field='reviews',index=index,supersedes_initial_manual=edge,
                original_initial_manual_unicode=OLD,corrected_readable_unicode=NEW,
                original_point_bytes_unchanged=True,initial_manual_claim_count=len(claims))


def validate_initial_correction(gid,old,new,point_sha,packed_hex,proof):
    # This is deliberately one fixed exception, not a general approval switch.
    if (gid,old,new,point_sha)!=(GLYPH_ID,OLD,NEW,POINT_SHA):raise ValueError('Unapproved initial-manual correction tuple')
    expected=approved_proof()
    if proof!=expected or packed_hex!=expected['supersedes_initial_manual']['source_packed_hex']:
        raise ValueError('Initial-manual correction proof differs from exact pinned decision')
    if sha(bytes.fromhex(packed_hex))!=POINT_SHA:raise ValueError('Initial-manual correction packed point SHA differs')
    return deepcopy(expected)


def selftest(output):
    proof=deepcopy(approved_proof());packed=proof['supersedes_initial_manual']['source_packed_hex'];checks=[]
    def check(name,operation,fail=False):
        try:operation()
        except (ValueError,KeyError,TypeError):
            if not fail:raise
        else:
            if fail:raise AssertionError(name)
        checks.append(dict(name=name,passed=True))
    def run(**changes):
        args=dict(gid=GLYPH_ID,old=OLD,new=NEW,point_sha=POINT_SHA,packed_hex=packed,proof=proof);args.update(changes)
        return validate_initial_correction(**args)
    check('exact pinned one-glyph correction accepted',run)
    check('other initial glyph cannot use exception',lambda:run(gid='g24_e53d613ad1e2f366'),True)
    check('different old label refused',lambda:run(old='門'),True)
    check('different new label refused',lambda:run(new='間'),True)
    check('different point hash refused',lambda:run(point_sha='0'*64),True)
    check('different packed point bytes refused',lambda:run(packed_hex='00'*144),True)
    bad=deepcopy(proof);bad['report_sha256']='0'*64
    check('changed review pin refused',lambda:run(proof=bad),True)
    bad=deepcopy(proof);bad['supersedes_initial_manual']['matching_initial_stage_map_claims'].pop()
    check('partial initial stage claims refused',lambda:run(proof=bad),True)
    bad=deepcopy(proof);bad['supersedes_initial_manual']['expected_initial_manual_index']=82
    check('different title manual source refused',lambda:run(proof=bad),True)
    check('missing proof refused',lambda:run(proof=None),True)
    from acd1_translation_contract import write_json
    result=dict(schema='acd1-initial-manual-correction-selftest-v1',API_called=False,TEST_ONLY=True,passed=len(checks),checks=checks)
    write_json(Path(output),result);return result


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--selftest-out',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(selftest(args.selftest_out),ensure_ascii=True))
