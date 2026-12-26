"""Build a bounded Chinese engineering sample from source-locked resources."""
from __future__ import annotations
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from archives import decode_zar, encode_zar, parse_dar, rebuild_resized
from font_probe import append_glyphs, gcx_font_model, local_code, sha
from gcx_resources import GcxResources
from text_codec import FIXED, encode_plain, tokenize

ROOT=Path(__file__).resolve().parents[1]

def save_json(path, value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8') as f:
        json.dump(value,f,ensure_ascii=False,indent=2)
        f.write('\n')

def styled_encode(text, codes):
    # BOOT 0x9CA9C/0x9CB14 tests bit4000 for line-end kinsoku handling.
    # Preserve that policy on closing punctuation in the translation.
    # New Chinese comma uses the corresponding original Japanese comma policy.
    result=bytearray()
    for char in text:
        token=encode_plain(char,codes)
        if char in '。！？、，」』]〉》】”’' and len(token)==2:
            token=(int.from_bytes(token,'big')|0x4000).to_bytes(2,'big')
        result.extend(token)
    return bytes(result)

def raw_tags(data):
    """Only single-byte ASCII '<' and '>' delimit tags, never glyph low bytes."""
    result=[]
    start=None
    for token in tokenize(data)['tokens']:
        if token['raw_hex']=='3c':
            if start is not None:
                raise ValueError('Nested raw text tag')
            start=token['offset']
        elif token['raw_hex']=='3e' and start is not None:
            result.append(data[start:token['offset']+1])
            start=None
    if start is not None:
        raise ValueError('Unterminated raw text tag')
    return result

def encode_text(text,codes):
    # Inline ruby contains natural-language text; only its R= / comma / >
    # structure is code. Other commands must remain in the original raw prefix.
    output=bytearray()
    for part in re.split(r'(<[^<>\n]+>|\|)',text):
        if part == '<BYTE=1f29>':
            output.extend(bytes.fromhex('1f29'))
        elif part.startswith('<R=') and ',' in part:
            body,reading=part[3:-1].split(',',1)
            output.extend(b'<R='+styled_encode(body,codes)+b','+styled_encode(reading,codes)+b'>')
        elif part.startswith('<'):
            output.extend(part.encode('ascii'))
        elif part=='|':
            output.extend(b'|')
        else:
            output.extend(styled_encode(part,codes))
    return bytes(output)

def tags_equal(original,replacement,translate_ruby=False):
    a,b=raw_tags(original),raw_tags(replacement)
    if not translate_ruby:
        return a==b
    def shape(tag):
        if tag.startswith(b'<R=') and not re.fullmatch(br'<R=\d+>',tag):
            commas=sum(t['raw_hex']=='2c' for t in tokenize(tag+b'\0')['tokens'])
            if commas!=1: raise ValueError('Unsupported ruby structure')
            return b'<R=TEXT,TEXT>'
        return tag
    return [shape(t) for t in a]==[shape(t) for t in b]

def run(out,translations=None):
    if out.exists():
        raise ValueError(f'Output directory already exists: {out}')
    source_inventory=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'))
    entries=json.loads((translations or ROOT/'translations/sample-zh_CN.json').read_text(encoding='utf-8'))['entries']
    shared=json.loads((ROOT/'reports/title-help-references.json').read_text(encoding='utf-8'))
    assert shared['scanned']==71 and not shared['failed']
    shared_by_id={r['title_resource']:r for r in shared['targets']}
    plans=defaultdict(dict)
    for entry in entries:
        f=entry['file']
        if f=='title/scenerio.gcx':
            target=shared_by_id[entry['index']]
            refs=target['references']
        else:
            path=ROOT/'work/dar'/f
            data=path.read_bytes()
            g=GcxResources(data)
            # All identical FCX name/description slots are kept in sync.
            indices=[i for i in range(len(g.table)) if g.resource(i)==g.resource(entry['index'])] if f.endswith('.fcx') else [entry['index']]
            refs=[dict(path=str(path.relative_to(ROOT)),index=i,file_sha256=sha(data),original_hex=g.resource(i).hex()) for i in indices]
        for ref in refs:
            path=Path(ref['path'])
            if path.is_absolute():
                path=path.relative_to(ROOT)
            key=path.as_posix()
            index=ref['index']
            if index in plans[key] and plans[key][index]['entry']['zh']!=entry['zh']:
                raise ValueError(f'Conflicting translation {key}:{index}')
            plans[key][index]=dict(entry=entry,ref=ref)
    out.mkdir(parents=True)
    by_stage=defaultdict(dict)
    result=dict(status='TEST_ONLY',unique_entries=len(entries),files=[],slots=[],font_ledgers={},
                emulator_verified=False,user_accepted=False,
                source_sha256=source_inventory['source_sha256'])
    fixed=set(FIXED.values())
    all_previews=[]
    for key,patchplan in sorted(plans.items()):
        path=ROOT/key
        data=path.read_bytes()
        gcx=GcxResources(data)
        small=path.suffix=='.fcx'
        known=shared['glyph_maps'].get(str(path.relative_to(ROOT)),{}) if not small else {}
        reused={}
        for index,char in sorted(known.items(),key=lambda item:int(item[0])):
            if char not in reused:
                reused[char]=dict(index=int(index)+1,code=local_code(int(index)+1).hex())
        needed=list(dict.fromkeys(c for p in patchplan.values() for c in p['entry']['zh'] if ord(c)>127 and c not in fixed))
        reused={c:row for c,row in reused.items() if c in needed}
        chars=[c for c in needed if c not in reused]
        augmented,ledger=append_glyphs(data,chars,small=small)
        ledger['reused_original_glyphs']=reused
        combined={**reused,**ledger['mapping']}
        codes={c:int(row['code'],16) for c,row in combined.items()}
        localmap={row['index']-1:c for c,row in combined.items()}
        modified=GcxResources(augmented)
        patches=[]
        for index,plan in sorted(patchplan.items()):
            entry,ref=plan['entry'],plan['ref']
            assert sha(data)==ref['file_sha256']
            original=gcx.resource(index)
            assert original.hex()==ref['original_hex']
            parsed=tokenize(original)
            if not parsed['terminated'] or parsed['trailing_hex'].strip('0'):
                raise ValueError(f'Unrecognized resource terminator/tail {key}:{index}')
            prefix=b''
            if entry.get('keep_prefix'):
                prefix=re.match(rb'^(?:<[^>]+>)+\n',original).group()
            encoded=prefix+encode_text(entry['zh'],codes)+b'\0'
            if len(encoded)>len(original):
                raise ValueError(f'Overflow {key}:{index}: {len(encoded)} > {len(original)}')
            replacement=encoded+b'\0'*(len(original)-len(encoded))
            if not tags_equal(original,replacement,entry.get('translate_ruby',False)):
                raise ValueError(f'Markup changed {key}:{index}')
            def numeric_body(text):
                text=re.sub(r'<R=([^,<>]*),([^<>]*)>',r'\1 \2',text)
                return re.sub(r'<[^>]*>',' ',text)
            numeric_source=numeric_body(parsed['text'][len(prefix.decode('ascii')):])
            original_numbers=re.findall(r'\d+',numeric_source)
            if original_numbers!=re.findall(r'\d+',numeric_body(entry['zh'])):
                raise ValueError(f'Numeric sequence changed {key}:{index}')
            verified=tokenize(replacement,localmap)
            expected=prefix.decode('ascii')+entry['zh']
            if verified['unknown_tokens'] or verified['text']!=expected:
                raise ValueError(f'Encoding did not read back exactly: {key}:{index}')
            patches.append(dict(index=index,expected_hex=original.hex(),replacement_hex=replacement.hex()))
            row=dict(file=key,index=index,category=entry['category'],source_hex=original.hex(),
                     source_text=shared_by_id[entry['index']]['source_text'] if entry['file']=='title/scenerio.gcx' else entry.get('ja',parsed['text']),
                     translated_text=expected,capacity_bytes=len(original),used_bytes=len(encoded),
                     encoded_hex=replacement.hex(),controls_unchanged=True,numbers_unchanged=True,
                     encoded_readback=True)
            result['slots'].append(row)
            if entry['file']==str(path.relative_to(ROOT/'work/dar')).replace('\\','/') and index==entry['index']:
                all_previews.append((str(path.relative_to(ROOT/'work/dar')),index,replacement,augmented,small))
        changed=modified.rebuild(patches)
        final=GcxResources(changed)
        for index in range(len(gcx.table)):
            expected=next((bytes.fromhex(p['replacement_hex']) for p in patches if p['index']==index),gcx.resource(index))
            assert final.resource(index)==expected
        assert final.procs==gcx.procs and final.table==gcx.table
        # Old glyphs and the entire procedure section are preserved by append_glyphs.
        oldmodel=gcx_font_model(data,small)
        newmodel=gcx_font_model(changed,small)
        assert changed[newmodel['start']:newmodel['start']+oldmodel['size']]==data[oldmodel['start']:oldmodel['start']+oldmodel['size']]
        assert changed[newmodel['block']+newmodel['proc']:]==data[oldmodel['block']+oldmodel['proc']:]
        dest=out/'gcx'/path.parent.name/path.name
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(changed)
        by_stage[path.parent.name][path.name]=changed
        result['files'].append(dict(path=key,source_sha256=sha(data),output_sha256=sha(changed),
                                   old_size=len(data),new_size=len(changed),patched_slots=len(patches),
                                   glyphs_added=ledger['added'],old_glyphs_identical=True,procedures_identical=True))
        result['font_ledgers'][key]=ledger
    manifest=dict(source_sha256=source_inventory['source_sha256'],replacements={})
    result['archives']=[]
    for stage,replacements in sorted(by_stage.items()):
        original=(ROOT/'original/extracted/PSP_GAME/USRDIR/stage'/stage/'_zar').read_bytes()
        dar=decode_zar(original)
        newdar,layout=rebuild_resized(dar,replacements)
        packed=encode_zar(newdar)
        assert decode_zar(packed)==newdar
        reread=parse_dar(newdar)
        assert {e.name:e.data for e in reread.entries if e.name in replacements}==replacements
        dest=out/'zar'/stage/'_zar'
        dest.parent.mkdir(parents=True,exist_ok=True)
        dest.write_bytes(packed)
        iso_path=f'/PSP_GAME/USRDIR/stage/{stage}/_zar'
        manifest['replacements'][iso_path]=dict(path=dest.relative_to(out).as_posix(),new_size=len(packed),max_size=len(packed))
        result['archives'].append(dict(path=iso_path,old_size=len(original),new_size=len(packed),
                                       sha256=sha(packed),dar_layout=layout))
    result['summary']=dict(files=len(result['files']),patched_slots=len(result['slots']),
                           unique_entries=len(entries),archives=len(result['archives']),
                           zero_encoding_errors=True,zero_slot_overflows=True,
                           all_non_target_text_and_glyphs_identical=True,
                           all_procedures_identical=True,all_resource_tables_identical=True)
    save_json(out/'iso_manifest.json',manifest)
    save_json(out/'sample_validation.json',result)
    print(json.dumps(result['summary'],ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--translations',type=Path)
    a=p.parse_args()
    run(a.output.resolve(),a.translations)
