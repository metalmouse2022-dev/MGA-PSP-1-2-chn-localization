"""Offline, per-reference contract for ULJM05001 Japanese translation.

prepare(prep_dir, out_dir) writes source input only. validate(row, zh_masked)
returns restored Unicode after checks; it never translates or truncates text.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from acd1_codec import tokenize

TOKEN_RE=re.compile(r'⟦P\d{4,}⟧')
UNRESOLVED_RE=re.compile(r'<(?:GLYPH:|local:|glyph:|unknown:|control:)')
PRINTF_RE=re.compile(r'%(?:\d+\$)?[-+ #0]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlLzjt]*[diuoxXfFeEgGaAcspn%]')
BUTTONS=set('○△□×●▲■◆◇▽▼★☆◎◯〇▶◀↑↓←→↖↗↘↙⇒⇔⇧⇩⇦⇨')
MATH_SYMBOLS=set('＋−÷＝≠≥≤≧≦％‰℃°～')
GRAPH_SYMBOLS=BUTTONS|set('↑↓←→↖↗↘↙＋－┌┐└┘─│├┤┬┴┼╋◉•·_=')
CONTRACT_SCHEMA='acd1-translation-contract-v1'
# Six exact source tags have independently checked styled Japanese comma c308.
# Preserve each original delimiter; never generalize all single-field R tags.
NONSTANDARD_RUBY_SOURCE_TAGS={tag:'、' for tag in (
    '<R=祈、いの>','<R=研究棟、けんきゅとう>','<R=存、ぞん>',
    '<R=賢、かしこ>','<R=狙撃、そげき>','<R=復讐、ふくしゅう>')}


class ContractError(ValueError):
    def __init__(self, code, message, **details):
        super().__init__(message);self.code=code;self.details=details
    def diagnostic(self):
        return dict(code=self.code,message=str(self),details=self.details)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')


def kana(char):
    value=ord(char)
    return (0x3041<=value<=0x3096 or 0x309d<=value<=0x309f
            or 0x30a1<=value<=0x30fa or 0x30fc<=value<=0x30ff
            or 0xff66<=value<=0xff9f)


def _spans(source):
    """Return nonoverlapping protected source spans and editable ruby groups."""
    if UNRESOLVED_RE.search(source):
        raise ContractError('source_unresolved','Unknown source tokens cannot enter translation')
    if '⟦' in source or '⟧' in source:
        raise ContractError('source_reserved_marker','Source contains the reserved placeholder delimiter')
    if any((ord(c)<32 and c not in '\n\r\t') or ord(c)==127 for c in source):
        raise ContractError('source_control','Unsupported literal source control character')
    spans=[];ruby=[];occupied=[False]*len(source)
    def add(start,end,kind,standalone=False):
        if not 0<=start<end<=len(source) or any(occupied[start:end]):
            raise ContractError('source_overlap','Protected source spans overlap',start=start,end=end)
        spans.append(dict(start=start,end=end,kind=kind,literal=source[start:end],standalone_line=standalone))
        occupied[start:end]=[True]*(end-start)
        return spans[-1]
    # Consecutive range-grid rows become one exact block. Literal line breaks
    # inside the block remain protected, as do any inline color tags.
    offset=0;graphic=[]
    for line in source.splitlines(keepends=True):
        body=line.rstrip('\r\n');visible=re.sub(r'<[^>]*>','',body)
        shapes=[c for c in visible if not c.isspace()]
        if len(shapes)>=3 and all(c in GRAPH_SYMBOLS for c in shapes):
            graphic.append((offset,offset+len(body)))
        offset+=len(line)
    blocks=[]
    for start,end in graphic:
        if blocks and source[blocks[-1][1]:start] in ('\n','\r\n'):
            blocks[-1]=(blocks[-1][0],end)
        else:blocks.append((start,end))
    for start,end in blocks:add(start,end,'graphic_range_block',True)
    # [d:...] is a source-side dynamic value lookup, not display prose.
    # Its Japanese identifier is as immutable as its ASCII delimiters. Only
    # this evidenced prefix is recognized: visible [攻撃範囲] stays editable.
    for match in re.finditer(r'\[d:',source):
        start=match.start();close=source.find(']',match.end())
        if close<0 or close==match.end() or any(c in source[match.end():close] for c in '[]<>\r\n|~'):
            raise ContractError('source_dynamic_macro','Malformed/nested original dynamic macro',start=start)
        add(start,close+1,'dynamic_macro')
    position=0
    while position<len(source):
        if occupied[position] or source[position]!='<':
            position+=1;continue
        close=source.find('>',position+1)
        if close<0 or '<' in source[position+1:close]:
            raise ContractError('source_markup','Malformed/nested original renderer tag')
        tag=source[position:close+1]
        delimiter=',' if ',' in tag else NONSTANDARD_RUBY_SOURCE_TAGS.get(tag)
        if tag.startswith('<R=') and delimiter is not None:
            if tag.count(delimiter)!=1:
                raise ContractError('source_ruby','Ruby source must have exactly two fields')
            comma=source.index(delimiter,position+3,close)
            if comma==position+3 or comma==close-1:
                raise ContractError('source_ruby','Empty original ruby field')
            opened=add(position,position+3,'ruby_open')
            divider=add(comma,comma+1,'ruby_comma')
            closed=add(close,close+1,'ruby_close')
            ruby.append(dict(open=opened,comma=divider,close=closed,
                             source_body=source[position+3:comma],source_reading=source[comma+1:close]))
        else:
            add(position,close+1,'renderer_tag')
        position=close+1
    # A lone unmatched '>' cannot be introduced by a valid source renderer tag.
    for i,char in enumerate(source):
        if char=='>' and not occupied[i]:
            raise ContractError('source_markup','Unmatched original renderer close')
    for match in PRINTF_RE.finditer(source):
        if not any(occupied[match.start():match.end()]):add(match.start(),match.end(),'printf')
    i=0
    while i<len(source):
        if occupied[i]:i+=1;continue
        char=source[i]
        if char in '|~':
            start=source.rfind('\n',0,i)+1;end=source.find('\n',i)
            end=len(source) if end<0 else end
            alone=source[start:end].strip()==char
            add(i,i+1,'section_separator',alone);i+=1;continue
        if char in BUTTONS:
            add(i,i+1,'button_or_symbol');i+=1;continue
        if unicodedata.category(char) in ('Nd','Nl','No'):
            j=i+1
            while j<len(source) and not occupied[j] and unicodedata.category(source[j]) in ('Nd','Nl','No'):j+=1
            add(i,j,'unicode_numeric_literal');i=j;continue
        if ord(char)>127 and 'LATIN' in unicodedata.name(char,''):
            j=i+1
            while j<len(source) and not occupied[j] and 'LATIN' in unicodedata.name(source[j],''):j+=1
            add(i,j,'unicode_latin_literal');i=j;continue
        if char in MATH_SYMBOLS:
            add(i,i+1,'math_or_unit_symbol');i+=1;continue
        if char=='\t':
            add(i,i+1,'literal_tab');i+=1;continue
        if 0x20<=ord(char)<=0x7e:
            j=i+1
            while j<len(source) and not occupied[j] and 0x20<=ord(source[j])<=0x7e and source[j] not in '|~<>':j+=1
            add(i,j,'ascii_literal');i=j;continue
        i+=1
    spans.sort(key=lambda s:s['start'])
    for n,span in enumerate(spans):span['mask_id']=f'⟦P{n:04d}⟧'
    groups=[dict(open_id=g['open']['mask_id'],comma_id=g['comma']['mask_id'],close_id=g['close']['mask_id'],
                 source_body=g['source_body'],source_reading=g['source_reading']) for g in ruby]
    chunks=[];cursor=0
    for span in spans:chunks.extend([source[cursor:span['start']],span['mask_id']]);cursor=span['end']
    chunks.append(source[cursor:])
    return ''.join(chunks),spans,groups


def _raw_character_boundaries(record,source):
    raw=bytes.fromhex(record['original_hex']);parsed=tokenize(raw)
    visible=[t for t in parsed['tokens'] if t['raw_hex']!='00']
    if not parsed['terminated'] or len(visible)!=len(source):
        raise ContractError('source_character_contract','Source scalar/token boundary cardinality differs',record_id=record['record_id'])
    if digest(raw)!=record['original_sha256']:
        raise ContractError('source_slot_hash','Original slot hash differs',record_id=record['record_id'])
    boundaries=[t['offset'] for t in visible]+[parsed['tokens'][-1]['offset']]
    return raw,boundaries


def paragraph_layout(text):
    pieces=re.split(r'([|~])',text)
    segments=[]
    for index,value in enumerate(pieces[::2]):
        breaks=re.findall(r'\r\n|\r|\n',value)
        segments.append(dict(index=index,newline_count=value.count('\n'),line_break_count=len(breaks),
                             line_count=len(breaks)+1 if value else 0))
    suffix=re.search(r'(?:\r\n|\r|\n)+$',text)
    return dict(newline_count=text.count('\n'),line_break_count=len(re.findall(r'\r\n|\r|\n',text)),
                separator_sequence=pieces[1::2],segments=segments,
                trailing_newlines=suffix.group() if suffix else '',
                metric='CRLF/CR/LF count as one break; nonempty segment lines=breaks+1, empty segment lines=0')


def make_row(unit,records,test_only=False,allow_new_ascii_terms=None):
    source=unit['source_text']
    if digest(source.encode('utf-8'))!=unit['source_text_sha256']:
        raise ContractError('source_unit_hash','Unit Unicode source hash differs')
    masked,spans,ruby=_spans(source);refs=[];contexts=[]
    for rid in unit['source_record_ids']:
        record=records[rid]
        if record['source_text']!=source or record['unit_id']!=unit['unit_id']:
            raise ContractError('source_reference','Unit/reference source differs',record_id=rid)
        raw,bounds=_raw_character_boundaries(record,source)
        protected=[]
        for span in spans:
            packed=raw[bounds[span['start']]:bounds[span['end']]]
            protected.append(dict(mask_id=span['mask_id'],raw_hex=packed.hex(),bytes=len(packed)))
        refs.append(dict(record_id=rid,stage=record['stage'],index=record['index'],
                         original_sha256=record['original_sha256'],slot_bytes=record['slot_bytes'],
                         text_budget=record['layout']['max_bytes'],
                         opaque_tail_offset=record['layout']['preserved_tail_offset'],
                         opaque_tail_hex=record['layout']['preserved_tail_hex'],
                         protected_spans=protected,table_flags=record['table_flags']))
        if len(contexts)<3:
            def context(key):
                other=records.get(record[key]);return dict(record_id=other['record_id'],source_text=other['source_text']) if other else None
            contexts.append(dict(record_id=rid,previous=context('previous_record_id'),next=context('next_record_id')))
    if not refs:raise ContractError('source_reference','Unit has no source references')
    row=dict(schema=CONTRACT_SCHEMA,TEST_ONLY=bool(test_only),unit_id=unit['unit_id'],
             source_text=source,source_text_sha256=unit['source_text_sha256'],source_masked=masked,
             mask_spans=spans,mask_order=[s['mask_id'] for s in spans],ruby_groups=ruby,
             references=refs,reference_count=len(refs),
             minimum_text_budget=min(r['text_budget'] for r in refs),
             minimum_new_text_budget=min(r['text_budget']-1-sum(p['bytes'] for p in r['protected_spans']) for r in refs),
             representative_contexts=contexts,dedup_candidate_only=True,
             source_layout=paragraph_layout(source),
             layout_contract='Do not increase line count in any original |/~ segment. No screen-width claim; actual Noto/Fusion width and runtime checks remain required.',
             allow_new_ascii_terms=allow_new_ascii_terms or [],
             protected_japanese_exceptions=[dict(mask_id=s['mask_id'],literal=s['literal'],reason='Original protected renderer/graphic span; never accepted as newly translated kana') for s in spans if any(kana(c) for c in s['literal'])],
             budget_contract='Per source reference: new ASCII=1B, new non-ASCII glyph=2B, protected spans use original raw bytes, NUL=1B. Opaque tail stays at its original offset.',
             broadcast_contract='Same text is a candidate only. Every source reference must pass its own byte budget, controls and context checks.')
    row['contract_sha256']=digest(json.dumps(row,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8'))
    return row


def _checked_segments(row,zh_masked):
    if row.get('schema')!=CONTRACT_SCHEMA:raise ContractError('row_schema','Unexpected translation row schema')
    canonical={key:value for key,value in row.items() if key!='contract_sha256'}
    if digest(json.dumps(canonical,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8'))!=row.get('contract_sha256'):
        raise ContractError('row_integrity','Frozen translation row contract hash differs')
    if not isinstance(zh_masked,str) or not zh_masked.strip():raise ContractError('empty_translation','Translation must be a nonempty string')
    found=TOKEN_RE.findall(zh_masked);expected=row['mask_order']
    if Counter(found)!=Counter(expected):
        raise ContractError('placeholder_count','Missing, duplicated or invented placeholder',expected=expected,found=found)
    if found!=expected:raise ContractError('placeholder_order','Protected span order changed',expected=expected,found=found)
    stripped=TOKEN_RE.sub('',zh_masked)
    if '⟦' in stripped or '⟧' in stripped:raise ContractError('placeholder_syntax','Malformed or residual placeholder delimiters')
    for char in stripped:
        if kana(char):raise ContractError('residual_kana','Newly translated text still contains kana',character=char,codepoint=f'U+{ord(char):04X}')
        if char.isdecimal() or unicodedata.category(char) in ('Nd','Nl','No'):raise ContractError('new_number','New numeric literal outside a protected span',character=char)
        if char in '<>|~%' or char in BUTTONS or char in MATH_SYMBOLS:raise ContractError('new_control_or_symbol','New control/format/button symbol outside protection',character=char)
        if (ord(char)<32 and char not in '\n\r\t') or ord(char)==127 or 0xd800<=ord(char)<=0xdfff:
            raise ContractError('new_control','Unsupported control/surrogate in translation')
    spans={s['mask_id']:s for s in row['mask_spans']}
    for span in spans.values():
        if span['standalone_line']:
            pos=zh_masked.index(span['mask_id']);start=zh_masked.rfind('\n',0,pos)+1;end=zh_masked.find('\n',pos)
            end=len(zh_masked) if end<0 else end
            if zh_masked[start:end]!=span['mask_id']:
                raise ContractError('graphic_line','Protected graphic/separator must remain alone on its line',mask_id=span['mask_id'])
    reading_regions=[]
    for group in row['ruby_groups']:
        opened=zh_masked.index(group['open_id'])+len(group['open_id']);middle=zh_masked.index(group['comma_id']);closed=zh_masked.index(group['close_id'])
        body=zh_masked[opened:middle];reading=zh_masked[middle+len(group['comma_id']):closed]
        delimiter=spans[group['comma_id']]['literal']
        for field,name in [(body,'body'),(reading,'reading')]:
            if not field.strip() or any(c in field for c in ',<>\r\n'+delimiter):
                raise ContractError('ruby_field','Ruby fields must remain nonempty and delimiter-free',field=name)
        reading_regions.append((middle+len(group['comma_id']),closed))
    # New Latin words require an explicit project term whitelist, except the
    # editable ruby reading field where untoned pinyin is permitted.
    allowed=set(row.get('allow_new_ascii_terms',[]))
    plain=list(zh_masked)
    for match in TOKEN_RE.finditer(zh_masked):plain[match.start():match.end()]=[' ']*(match.end()-match.start())
    for start,end in reading_regions:plain[start:end]=[' ']*(end-start)
    if any(ord(c)>127 and 'LATIN' in unicodedata.name(c,'') for c in plain):
        raise ContractError('new_ascii_term','New Latin character outside an approved ruby reading')
    for match in re.finditer(r'[A-Za-z]+(?:[._-][A-Za-z]+)*',''.join(plain)):
        if match.group() not in allowed:raise ContractError('new_ascii_term','New Latin term outside an approved ruby reading/term whitelist',term=match.group())
    segments=[];cursor=0
    for match in TOKEN_RE.finditer(zh_masked):
        if match.start()>cursor:segments.append(dict(kind='text',text=zh_masked[cursor:match.start()]))
        segments.append(dict(kind='protected',mask_id=match.group(),text=spans[match.group()]['literal']));cursor=match.end()
    if cursor<len(zh_masked):segments.append(dict(kind='text',text=zh_masked[cursor:]))
    return segments


def encoded_sizes(row,zh_masked):
    segments=_checked_segments(row,zh_masked)
    fresh=sum(sum(1 if ord(c)<128 else 2 for c in part['text']) for part in segments if part['kind']=='text')
    sizes=[]
    for ref in row['references']:
        mapping={p['mask_id']:p for p in ref['protected_spans']}
        if set(mapping)!=set(row['mask_order']):raise ContractError('row_reference_masks','Reference has incomplete protected raw spans',record_id=ref['record_id'])
        protected=sum(len(bytes.fromhex(mapping[p['mask_id']]['raw_hex'])) for p in segments if p['kind']=='protected')
        required=fresh+protected+1
        sizes.append(dict(record_id=ref['record_id'],encoded_bytes=required,budget=ref['text_budget'],remaining=ref['text_budget']-required))
    return sizes


def validate(row,zh_masked):
    segments=_checked_segments(row,zh_masked);sizes=encoded_sizes(row,zh_masked)
    failed=[s for s in sizes if s['remaining']<0]
    if failed:raise ContractError('byte_budget','Translation exceeds one or more real source-slot budgets; no truncation permitted',failed_references=failed)
    zh=''.join(part['text'] for part in segments)
    source=row.get('source_layout') or paragraph_layout(row['source_text']);target=paragraph_layout(zh)
    if source['separator_sequence']!=target['separator_sequence'] or len(source['segments'])!=len(target['segments']):
        raise ContractError('paragraph_separators','Original paragraph separator structure changed')
    added=[dict(segment=a['index'],source_lines=a['line_count'],translated_lines=b['line_count'])
           for a,b in zip(source['segments'],target['segments']) if b['line_count']>a['line_count']]
    if added:raise ContractError('paragraph_lines','Translation increases the original line count in a |/~ segment',segments=added)
    return zh


def repair_missing_trailing_newlines(row,zh_masked):
    """Explicit caller action only: append missing original trailing breaks.

    Returns (new_masked, diff). validate() never calls this helper or repairs.
    The caller must persist the returned diff with the original draft.
    """
    original_zh=validate(row,zh_masked)
    source=row.get('source_layout') or paragraph_layout(row['source_text']);before=paragraph_layout(original_zh)
    expected=re.findall(r'\r\n|\r|\n',source['trailing_newlines'])
    current=re.findall(r'\r\n|\r|\n',before['trailing_newlines'])
    if len(current)>=len(expected) or current!=expected[:len(current)]:return zh_masked,None
    missing=expected[len(current):]
    for index,(a,b) in enumerate(zip(source['segments'],before['segments'])):
        allowed=len(missing) if index==len(source['segments'])-1 else 0
        if a['line_break_count']-b['line_break_count']!=allowed:
            raise ContractError('trailing_repair_scope','Draft differs in additional paragraph line counts; trailing-only repair refused')
    repaired=zh_masked+''.join(missing);validate(row,repaired)
    return repaired,dict(operation='append_missing_original_trailing_newlines',before=zh_masked,after=repaired,
                         added=''.join(missing),added_breaks=len(missing),explicit_caller_action=True)


def encoding_plan(row,zh_masked,record_id):
    """A later allocator must encode text pieces and copy protected raw pieces."""
    validate(row,zh_masked);ref=next((r for r in row['references'] if r['record_id']==record_id),None)
    if ref is None:raise ContractError('reference_id','Reference is absent from this translation row')
    protected={p['mask_id']:p['raw_hex'] for p in ref['protected_spans']}
    return [dict(kind='raw',raw_hex=protected[p['mask_id']],mask_id=p['mask_id']) if p['kind']=='protected' else dict(kind='text',text=p['text']) for p in _checked_segments(row,zh_masked)]


def prepare(prep_dir,out_dir,*,test_only=False,allow_new_ascii_terms=None):
    prep_dir=Path(prep_dir);out_dir=Path(out_dir)
    if out_dir.exists():raise FileExistsError('Translation contract output already exists')
    summary=json.loads((prep_dir/'summary.json').read_text(encoding='utf-8'))
    if summary['pending_ocr_unique'] and not test_only:
        raise ContractError('prep_ocr_pending','Production contract preparation requires complete glyph reading; use --test-only for local contract checks',pending=summary['pending_ocr_unique'])
    if digest((prep_dir/'source-records.jsonl').read_bytes())!=summary['source_records_sha256'] or digest((prep_dir/'translation-units.jsonl').read_bytes())!=summary['translation_units_sha256']:
        raise ContractError('prep_hash','Preparation source/unit file hash differs')
    records={}
    for line in (prep_dir/'source-records.jsonl').open(encoding='utf-8'):
        r=json.loads(line)
        if r['record_id'] in records:raise ContractError('prep_duplicate','Duplicate source record ID')
        records[r['record_id']]=r
    out_dir.mkdir(parents=True);counts=Counter();seen_refs=set()
    with (out_dir/'input.jsonl').open('x',encoding='utf-8',newline='\n') as inputs,(out_dir/'blocked.jsonl').open('x',encoding='utf-8',newline='\n') as blocked,(out_dir/'preserve-original.jsonl').open('x',encoding='utf-8',newline='\n') as preserved:
        for line in (prep_dir/'translation-units.jsonl').open(encoding='utf-8'):
            unit=json.loads(line)
            for rid in unit['source_record_ids']:
                if rid in seen_refs or rid not in records:raise ContractError('prep_reference','Missing/duplicate unit reference')
                seen_refs.add(rid)
            if unit['text_kind']!='japanese_candidate':
                preserved.write(json.dumps(dict(unit,workflow_state='preserve_original',TEST_ONLY=test_only),ensure_ascii=False,separators=(',',':'))+'\n');counts['preserve_units']+=1;continue
            if unit['unknown_glyph_ids']:
                blocked.write(json.dumps(dict(unit,reason='unresolved_source_glyph',TEST_ONLY=test_only),ensure_ascii=False,separators=(',',':'))+'\n');counts['ocr_blocked_units']+=1;continue
            try:row=make_row(unit,records,test_only,allow_new_ascii_terms)
            except ContractError as error:
                blocked.write(json.dumps(dict(unit,error=error.diagnostic(),TEST_ONLY=test_only),ensure_ascii=False,separators=(',',':'))+'\n');counts['contract_blocked_units']+=1;continue
            if not TOKEN_RE.sub('',row['source_masked']).strip():
                preserved.write(json.dumps(dict(unit,workflow_state='preserve_original',reason='all_visible_content_protected',TEST_ONLY=test_only),ensure_ascii=False,separators=(',',':'))+'\n');counts['preserve_units']+=1;counts['all_protected_units']+=1;continue
            inputs.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n');counts['input_units']+=1;counts['input_references']+=len(row['references'])
    if seen_refs!=set(records):raise ContractError('prep_coverage','Source reference coverage incomplete')
    result=dict(schema='acd1-translation-input-summary-v1',TEST_ONLY=test_only,prep_dir=str(prep_dir),source_slots=len(records),counts=dict(counts),
                input_sha256=digest((out_dir/'input.jsonl').read_bytes()),
                rule='No translated drafts generated. Unknown/failed sources remain explicit in blocked.jsonl. Broadcast is never authorized by candidate deduplication alone.')
    write_json(out_dir/'summary.json',result);return result


def validate_file(rows_path,responses_path,output,failures):
    output=Path(output);failures=Path(failures)
    if output.exists() or failures.exists():raise FileExistsError('Validation output/failure evidence already exists')
    output.parent.mkdir(parents=True,exist_ok=True);failures.parent.mkdir(parents=True,exist_ok=True)
    rows={}
    for line in Path(rows_path).open(encoding='utf-8'):
        row=json.loads(line)
        if row['unit_id'] in rows:raise ContractError('caller_duplicate_id','Duplicate input row ID')
        rows[row['unit_id']]=row
    seen=set();counts=Counter()
    with output.open('x',encoding='utf-8',newline='\n') as accepted,failures.open('x',encoding='utf-8',newline='\n') as rejected:
        for number,line in enumerate(Path(responses_path).open(encoding='utf-8'),1):
            value=None
            try:
                value=json.loads(line);uid=value['unit_id'];draft=value['zh_masked']
                if uid not in rows or uid in seen:raise ContractError('caller_response_id','Unknown/duplicate response ID',unit_id=uid)
                seen.add(uid);row=rows[uid];zh=validate(row,draft)
                accepted.write(json.dumps(dict(unit_id=uid,source_text_sha256=row['source_text_sha256'],contract_sha256=row['contract_sha256'],
                                                zh_masked=draft,zh=zh,encoded_sizes=encoded_sizes(row,draft),TEST_ONLY=row['TEST_ONLY'],
                                                validation='format_and_byte_budget_only; semantic review and font coverage still required'),ensure_ascii=False,separators=(',',':'))+'\n');counts['accepted']+=1
            except (ContractError,KeyError,TypeError,ValueError) as error:
                detail=error.diagnostic() if isinstance(error,ContractError) else dict(code='response_parse',message=str(error))
                uid=value.get('unit_id') if isinstance(value,dict) else None;row=rows.get(uid)
                rejected.write(json.dumps(dict(line=number,original_response=line.rstrip('\n'),source_row=row,error=detail),ensure_ascii=False,separators=(',',':'))+'\n');counts['failed']+=1
    return dict(counts=counts,missing_response_ids=sorted(set(rows)-seen))


def selftest():
    checks=[]
    def row(source,budgets=(200,),allowed=None):
        # TEST_ONLY synthetic slot. Kana use this game's fixed mapping; Chinese
        # test scalars are represented by two-byte slots without font claims.
        from acd1_codec import FIXED
        rev={c:k for k,c in FIXED.items()};raw=bytearray()
        for c in source:
            if ord(c)<128:raw.append(ord(c))
            else:raw.extend(rev.get(c,0x8c01).to_bytes(2,'big'))
        raw.append(0);records={};ids=[]
        for i,budget in enumerate(budgets):
            rid=f'TEST_ONLY:test:{i}';ids.append(rid)
            data=bytes(raw)+b'\0'*max(0,budget-len(raw))
            records[rid]=dict(record_id=rid,stage='TEST_ONLY',index=i,unit_id='TEST_ONLY_unit',source_text=source,
                              original_hex=data.hex(),original_sha256=digest(data),slot_bytes=len(data),
                              layout=dict(max_bytes=budget,preserved_tail_offset=len(data),preserved_tail_hex=''),table_flags=0,
                              previous_record_id=None,next_record_id=None)
        unit=dict(unit_id='TEST_ONLY_unit',source_text=source,source_text_sha256=digest(source.encode('utf-8')),source_record_ids=ids)
        return make_row(unit,records,True,allowed)
    def check(name,condition):
        if not condition:raise AssertionError(name)
        checks.append(dict(name=name,passed=True))
    def fails(name,operation,code):
        try:operation()
        except ContractError as error:check(name,error.code==code)
        else:raise AssertionError(name)
    a=row('<V=DW>使用者のLIFE+150\n%dKB ○\n')
    translated=a['source_masked'].replace('使用者の','使用者')
    check('protected English numeric printf and button restored',validate(a,translated)=='<V=DW>使用者LIFE+150\n%dKB ○\n')
    first=a['mask_order'][0]
    fails('missing placeholder rejected',lambda:validate(a,translated.replace(first,'')),'placeholder_count')
    fails('duplicated placeholder rejected',lambda:validate(a,translated+first),'placeholder_count')
    if len(a['mask_order'])>1:
        b=a['mask_order'][1];changed=translated.replace(first,'TEMP').replace(b,first).replace('TEMP',b)
        fails('protected order rejected',lambda:validate(a,changed),'placeholder_order')
    fails('new number rejected',lambda:validate(a,translated+'200'),'new_number')
    fails('new renderer tag rejected',lambda:validate(a,translated+'<END>'),'new_control_or_symbol')
    fails('residual kana rejected',lambda:validate(a,translated+'です'),'residual_kana')
    fails('new English term requires whitelist',lambda:validate(a,translated+'COST'),'new_ascii_term')
    tight=row('使用者のLIFE+150\n',(200,17))
    draft=tight['source_masked'].replace('使用者の','使用者')
    check('each reference budget computed',len(encoded_sizes(tight,draft))==2)
    fails('smallest actual reference rejects overflow',lambda:validate(tight,draft+'很长中文'),'byte_budget')
    ruby=row('<R=ATK,こうげき>\n')
    rr=ruby['source_masked'].replace('こうげき','gongji')
    check('ruby English body preserved and pinyin allowed',validate(ruby,rr)=='<R=ATK,gongji>\n')
    fails('ruby comma injection rejected',lambda:validate(ruby,rr.replace('gongji','gong,ji')),'ruby_field')
    graphic=row('攻撃\n□ ■ □\n□ ▲ □\n|\n')
    gg=graphic['source_masked'].replace('攻撃','攻击')
    check('graphic block and separator restored',validate(graphic,gg)=='攻击\n□ ■ □\n□ ▲ □\n|\n')
    gm=next(s['mask_id'] for s in graphic['mask_spans'] if s['kind']=='graphic_range_block')
    fails('graphic placement remains standalone',lambda:validate(graphic,gg.replace(gm,'文字'+gm)),'graphic_line')
    check('raw encoding plan retains protected slices',any(p['kind']=='raw' for p in encoding_plan(a,translated,a['references'][0]['record_id'])))
    wide=row('ＡＴＫ＋１５０になる')
    ww=wide['source_masked'].replace('になる','变为')
    check('fullwidth Latin numeric operator protected',validate(wide,ww)=='ＡＴＫ＋１５０变为')
    tampered=json.loads(json.dumps(a));tampered['minimum_text_budget']+=1
    fails('frozen contract tampering rejected',lambda:validate(tampered,translated),'row_integrity')
    lines=row('使用者\n|\n回復\n\n')
    ll=lines['source_masked'].replace('使用者','使用者').replace('回復','回复')
    fails('new line inside original paragraph rejected',lambda:validate(lines,ll.replace('使用者','使用者\n')),'paragraph_lines')
    shortened=ll.rstrip('\n');check('validator does not silently restore final newline',validate(lines,shortened).endswith('回复'))
    fixed,diff=repair_missing_trailing_newlines(lines,shortened)
    check('explicit trailing repair returns retained diff',fixed==ll and diff['added_breaks']==2)
    carriers=row('範囲\n□ _ □\n□ = □\n')
    check('symbol carriers remain protected graphic grid',any(s['kind']=='graphic_range_block' for s in carriers['mask_spans']))
    carrier_raw=b'\x8c\x01\0';rid='TEST_ONLY:carrier:0'
    carrier_record=dict(record_id=rid,stage='TEST_ONLY',index=0,unit_id='TEST_ONLY_carrier',source_text='_',
                        original_hex=carrier_raw.hex(),original_sha256=digest(carrier_raw),slot_bytes=3,
                        layout=dict(max_bytes=3,preserved_tail_offset=3,preserved_tail_hex=''),
                        table_flags=0,previous_record_id=None,next_record_id=None)
    carrier_unit=dict(unit_id='TEST_ONLY_carrier',source_text='_',source_text_sha256=digest(b'_'),source_record_ids=[rid])
    carrier_row=make_row(carrier_unit,{rid:carrier_record},True)
    carrier_plan=encoding_plan(carrier_row,carrier_row['source_masked'],rid)
    check('ASCII symbol carrier retains original two-byte glyph',encoded_sizes(carrier_row,carrier_row['source_masked'])[0]['encoded_bytes']==3 and carrier_plan[0]['raw_hex']=='8c01')
    dynamic=row('ATK:[d:刀(マサムネ)_攻撃力]\n[攻撃範囲]\n')
    dm=next(s for s in dynamic['mask_spans'] if s['kind']=='dynamic_macro')
    check('complete dynamic macro is one immutable span',dm['literal']=='[d:刀(マサムネ)_攻撃力]' and 'マサムネ' not in dynamic['source_masked'])
    dd=dynamic['source_masked'].replace('攻撃範囲','攻击范围')
    check('visible bracket heading remains editable',validate(dynamic,dd)=='ATK:[d:刀(マサムネ)_攻撃力]\n[攻击范围]\n')
    dref=dynamic['references'][0];dplan=encoding_plan(dynamic,dd,dref['record_id'])
    check('dynamic Japanese identifier copies original raw bytes',next(p for p in dplan if p.get('mask_id')==dm['mask_id'])['raw_hex']==next(p for p in dref['protected_spans'] if p['mask_id']==dm['mask_id'])['raw_hex'])
    fails('translated dynamic identifier cannot replace its mask',lambda:validate(dynamic,dd.replace(dm['mask_id'],'攻击力')),'placeholder_count')
    fails('unterminated dynamic macro refuses source',lambda:row('[d:攻撃力\n'),'source_dynamic_macro')
    fails('nested dynamic macro refuses source',lambda:row('[d:刀[d:攻撃力]]'),'source_dynamic_macro')
    for tag in NONSTANDARD_RUBY_SOURCE_TAGS:
        original=row(tag+'\n');group=original['ruby_groups'][0]
        translated=original['source_masked'].replace(group['source_body'],'文字').replace(group['source_reading'],'wenzi')
        check('exact nonstandard ruby opens two fields '+tag,validate(original,translated)=='<R=文字、wenzi>\n')
        comma=next(s for s in original['mask_spans'] if s['mask_id']==group['comma_id'])
        ref=original['references'][0];packed=next(p for p in ref['protected_spans'] if p['mask_id']==comma['mask_id'])
        check('nonstandard delimiter copies its original two bytes '+tag,packed['bytes']==2 and any(p.get('mask_id')==comma['mask_id'] and p['raw_hex']==packed['raw_hex'] for p in encoding_plan(original,translated,ref['record_id'])))
    fails('nonstandard ruby delimiter injection rejected',lambda:validate(original,translated.replace('wenzi','wen、zi')),'ruby_field')
    check('numeric single-field R stays renderer parameter',not row('<R=73>\n')['ruby_groups'])
    check('unlisted Japanese-comma R stays opaque renderer tag',not row('<R=研究棟、けんきゅうとう>\n')['ruby_groups'])
    return dict(schema='acd1-translation-contract-selftest-v1',TEST_ONLY=True,checks=checks,passed=len(checks))


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    p=sub.add_parser('prepare');p.add_argument('--prep',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--test-only',action='store_true');p.add_argument('--allow-new-ascii-term',action='append',default=[])
    p=sub.add_parser('validate');p.add_argument('--rows',type=Path,required=True);p.add_argument('--responses',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--failures',type=Path,required=True)
    p=sub.add_parser('selftest');p.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.command=='prepare':result=prepare(args.prep,args.out,test_only=args.test_only,allow_new_ascii_terms=args.allow_new_ascii_term)
    elif args.command=='validate':result=validate_file(args.rows,args.responses,args.out,args.failures)
    else:
        result=selftest()
        if args.out:write_json(args.out,result)
    print(json.dumps(result,ensure_ascii=True))


if __name__=='__main__':main()
