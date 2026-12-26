"""Reproduce ULJM05001 codec evidence and scan every extracted resource pool."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import io
import json
from pathlib import Path
import struct

from acd1_codec import (encode_local_glyph, glyph_reference, local_index, normalize,
                        pad_resource_text, protected_markup, read_token, rebuild_tokens,
                        tokenize, validate_protected_markup)
from acd1_gcx_resources import GcxResources

ROOT = Path(__file__).resolve().parents[1]
MANUAL_ROWS = [
    '終了使用場合今向方敵格闘', '攻撃壁叩手札枚選択捨後開',
    '中断戻・太陽銃投白燐榴弾', '足止精神集中狙急所回反禁',
    '蹴刀高周波民主共和先制転', '倒付加倍行動増救援物資首',
    '単体腰再地雷探知機間易迷', '彩兵服赤青緑無線起爆装置',
    '血材箱雑誌暗黒包帯前面避', '背全応補給小復自己犠牲緊',
]
TITLE_MAP = {i: c for i, c in enumerate(''.join(MANUAL_ROWS))}
PROLOGUE_EXTRA_MAP = {
    124:'大',156:'備',174:'始',198:'見',218:'様',279:'状',303:'者',342:'警',
    353:'速',366:'領',499:'処',518:'説',519:'明',555:'困',558:'皆',583:'事',
    584:'件',625:'任',635:'言',647:'務',654:'担',655:'当',660:'序',695:'統',
    735:'助',738:'勝',796:'失',847:'況',893:'敗',894:'遅',895:'申',896:'訳',
    897:'沿',898:'揉',899:'互',900:'罰',901:'早',902:'招',
}
PROLOGUE_EXTRA_MAP[660] = '岸'
INIT_MAP = {i:c for i,c in enumerate('正差込以上必要確認空容量不足')}
DISASSEMBLY_RANGES = [
    (0x6b8e0, 0x6ba40), (0x6d0ec, 0x6d1dc),
    (0x6c6ec, 0x6c7a4), (0x6c7ec, 0x6ccb0),
    (0x6ccac, 0x6cd58), (0x6cd70, 0x6cde8),
]


def write_json_new(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2)+'\n'
    if path.exists():
        if path.read_text(encoding='utf-8') == text:
            return
        raise FileExistsError(f'Existing output differs: {path}; choose a new report path or preserve the previous evidence first')
    with path.open('x', encoding='utf-8') as f:
        f.write(text)


def font_count(gcx: GcxResources, side: int) -> int | None:
    if not gcx.table and gcx.proc_offset == gcx.font_offset+4:
        return None
    pos = gcx.block_start+gcx.font_offset
    size = struct.unpack_from('<I', gcx.original, pos)[0]
    if gcx.font_offset+4+size != gcx.proc_offset:
        raise ValueError('font size / procedure boundary mismatch')
    stride = side*side//4
    if size % stride:
        raise ValueError('font size / glyph stride mismatch')
    return size//stride


def tests() -> list[dict]:
    checks = []
    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(dict(name=name, passed=True))
    check('single ASCII read', read_token(b'A') == (0x8041, 1))
    check('escaped read', read_token(b'\x1f\x29') == (0x80a8, 2))
    check('both style bits clear', normalize(0xec01) == 0x8c01)
    check('styled local reference', local_index(0xec01) == 0)
    check('first glyph', glyph_reference(0x8c01) == ('bank2', 0))
    check('page transition', local_index(0x8d01) == 255)
    check('first bank last', local_index(0x8fff) == 1019)
    check('second bank static address', local_index(0x9401) == 1020)
    check('canonical inverse first bank', all(local_index(encode_local_glyph(i)) == i for i in range(1020)))
    for i, sample in enumerate([b'\x8d\x00A\0FON', b'\x8c\x08\x8d\x0a\0\0F', b'\x1f\x29\0', b'ABC\0\0FON']):
        check(f'raw token roundtrip {i}', rebuild_tokens(tokenize(sample)) == sample)
    check('short replacement preserves opaque tail', pad_resource_text(b'ABCD\0\0FON', b'X\0') == b'X\0\0\0\0\0FON')
    validate_protected_markup(b'<V=DW><R=\x8c\x01,\x81\x1f>\0', b'<V=DW><R=\x8c\x02,\x81\x1f>\0',
                              allow_ruby_reencode=True, original_map={0:'揉'}, replacement_map={1:'揉'})
    checks.append(dict(name='ruby identical-text reencode accepted', passed=True))
    old_ruby = b'<R=\x8c\x01,\x81\x1f>'
    new_ruby = b'<R=\x8c\x02\x8c\x03,zhengzhi>'
    validate_protected_markup(old_ruby+b'\0',new_ruby+b'\0',
                              ruby_edits=[dict(expected_hex=old_ruby.hex(),replacement_hex=new_ruby.hex())])
    checks.append(dict(name='explicit reviewed ruby replacement accepted',passed=True))
    for name, operation in [
        ('truncated token fails', lambda: tokenize(b'\x8c')),
        ('overflow fails', lambda: pad_resource_text(b'A\0FON', b'ABC\0')),
        ('upper-bank generation blocked', lambda: encode_local_glyph(1020)),
        ('ruby control change rejected', lambda: validate_protected_markup(b'<V=DW>\0', b'<V=UP>\0')),
        ('ruby semantic change rejected', lambda: validate_protected_markup(
            b'<R=\x8c\x01,\x81\x1f>\0', b'<R=\x8c\x02,\x81\x1f>\0',
            allow_ruby_reencode=True, original_map={0:'揉'}, replacement_map={1:'招'})),
    ]:
        try:
            operation()
        except ValueError:
            checks.append(dict(name=name, passed=True))
        else:
            raise AssertionError(name)
    return checks


def original_maps_and_candidates() -> dict:
    """Match manually read glyph bytes to every normal 24x24 local font."""
    manual_sources = {'title':TITLE_MAP, 'prologue':PROLOGUE_EXTRA_MAP, 'init':INIT_MAP}
    known, source_records = {}, []
    for stage, mapping in manual_sources.items():
        path = ROOT/f'work/source/stage/{stage}/scenerio.gcx'
        gcx = GcxResources(path.read_bytes())
        start = gcx.block_start+gcx.font_offset+4
        for index, char in mapping.items():
            glyph = gcx.original[start+index*144:start+(index+1)*144]
            if len(glyph) != 144:
                raise ValueError('manual glyph outside local font')
            digest = hashlib.sha256(glyph).hexdigest()
            known.setdefault(digest, set()).add(char)
            source_records.append(dict(stage=stage, index=index, unicode=char, glyph_sha256=digest))
    ambiguous = {digest:sorted(chars) for digest,chars in known.items() if len(chars)>1}
    stages = {}
    for path in sorted((ROOT/'work/source/stage').glob('*/scenerio.gcx')):
        gcx = GcxResources(path.read_bytes())
        count = font_count(gcx,24)
        mapping = {}
        start = gcx.block_start+gcx.font_offset+4
        for i in range(count or 0):
            digest = hashlib.sha256(gcx.original[start+i*144:start+(i+1)*144]).hexdigest()
            if digest in known and digest not in ambiguous:
                mapping[str(i)] = next(iter(known[digest]))
        stages[path.parent.name] = dict(font_count=count, mapping=mapping)
    result = dict(format='acd1-original-glyph-map-v1', revision=2,
                  corrections=['title43=急','title119=緊','prologue660=岸'],
                  method='Manual original glyph reading, then exact 144-byte SHA256 match; unknown glyphs remain explicit.',
                  manual_sources=source_records, ambiguous_hashes=ambiguous, stages=stages)
    write_json_new(ROOT/'reports/codec-original-glyph-maps.json',result)
    samples = []
    def add(stage,index,kind,notes=''):
        path=ROOT/f'work/source/stage/{stage}/scenerio.gcx';gcx=GcxResources(path.read_bytes())
        raw=gcx.resource(index);parsed=tokenize(raw,stages[stage]['mapping'])
        samples.append(dict(stage=stage,index=index,source_file=str(path.relative_to(ROOT)),
                            logical_pair=['scenerio.gcx','localfont.fcx'],original_text=parsed['text'],
                            original_hex=raw.hex(),protected_tags_hex=protected_markup(raw),
                            validation_kind=kind,notes=notes,slot_bytes=len(raw)))
    # Ten early dialogue slots, including named windows, line breaks and ruby.
    for index in [1320,1323,1324,1326,1328,1330,1332,1334,1336,1338]:
        add('prologue',index,'dialogue_large/window_control'+('/ruby' if index==1324 else ''),
            'Ruby tag local characters may be reencoded with validate_protected_markup allow_ruby_reencode and both semantic maps; control fields stay byte-exact.' if index==1324 else '')
    add('title',0,'turn_help/newline/numeric_COST')
    add('title',3,'long_help/newline/draw_and_discard_numbers')
    add('title',4,'system_menu_help')
    add('init',2,'save_notice/button_symbol/printf_placeholder/opaque_tail',
        'Keep literal Memory Stick Duo, %dKB, button symbol and final 46 tail byte; runtime path requires storage-error conditions.')
    card_ids=[]
    path=ROOT/'work/source/stage/st00/scenerio.gcx';gcx=GcxResources(path.read_bytes());mapping=stages['st00']['mapping']
    for i in range(len(gcx.table)):
        text=tokenize(gcx.resource(i),mapping)['text']
        if text.strip()=='レーション':
            card_ids.append((i,'ration_name_small'))
        if 'LIFE' in text and '150' in text:
            card_ids.append((i,'ration_effect_small/numeric_LIFE_150'))
    if not any(kind=='ration_name_small' for _,kind in card_ids):
        raise ValueError('ration name not found')
    selected=[]
    for kind in ['ration_name_small','ration_effect_small/numeric_LIFE_150']:
        matches=[i for i,k in card_ids if k==kind]
        if not matches:
            raise ValueError(f'{kind} not found')
        selected.append(matches[0]);add('st00',matches[0],kind,'Exact name/effect attribution should also be observed in-game; ASCII LIFE and 150 must remain unchanged.')
    output=dict(format='acd1-sample-candidates-v1',logical_samples=len(samples),samples=samples,
                note='GCX/FCX pair is one logical sample. These are original-text candidates, not translated/accepted results.',
                additional_ration_candidates=card_ids,checks=tests())
    write_json_new(ROOT/'reports/codec-sample-candidates.json',output)
    return dict(map_stages=len(stages),manual_read_glyphs=len(source_records),ambiguous=len(ambiguous),samples=len(samples),ration_slots=selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT/'reports/codec-token-scan.json')
    parser.add_argument('--glyph-maps-only',action='store_true')
    args = parser.parse_args()
    if args.glyph_maps_only:
        print(json.dumps(original_maps_and_candidates(),ensure_ascii=True))
        return
    files = sorted((ROOT/'work/source/stage').glob('*/*.gcx')) + sorted((ROOT/'work/source/stage').glob('*/*.fcx'))
    checks = tests()
    entries, failures, candidates = [], [], []
    aggregate = Counter()
    for path in files:
        gcx = GcxResources(path.read_bytes())
        count = font_count(gcx, 10 if path.suffix == '.fcx' else 24)
        refs, banks, style, tags = Counter(), Counter(), Counter(), Counter()
        unterminated, invalid_refs = [], []
        for index in range(len(gcx.table)):
            raw = gcx.resource(index)
            try:
                parsed = tokenize(raw, TITLE_MAP if path.parent.name == 'title' else None)
                if rebuild_tokens(parsed) != raw:
                    raise ValueError('raw token roundtrip mismatch')
            except ValueError as error:
                failures.append(dict(file=str(path.relative_to(ROOT)), index=index, error=str(error)))
                continue
            aggregate['resources_scanned'] += 1
            if not parsed['terminated']:
                unterminated.append(index)
            for token in parsed['tokens']:
                style[f"{token['style_bits']:04x}"] += 1
                if 'glyph_bank' in token:
                    banks[token['glyph_bank']] += 1
                if 'local_glyph_index' in token:
                    n = token['local_glyph_index']
                    refs[n] += 1
                    if count is None or not 0 <= n < count:
                        invalid_refs.append(dict(index=index, offset=token['offset'], code=f"{token['code']:04x}", glyph=n))
            # Candidate tags use exact raw ASCII delimiters, not placeholder text.
            token_raw = [bytes.fromhex(t['raw_hex']) for t in parsed['tokens']]
            for a in range(len(token_raw)):
                if token_raw[a] == b'<':
                    tag = bytearray()
                    for fragment in token_raw[a:]:
                        tag.extend(fragment)
                        if fragment == b'>':
                            prefix = bytes(tag).split(b'=', 1)[0].decode('ascii', 'backslashreplace')
                            tags[prefix] += 1
                            break
            if path.suffix == '.gcx' and path.parent.name in ('title', 'prologue', 'st00', 'init'):
                kinds = []
                if b'<R=' in raw:
                    kinds.append('ruby_or_R_tag')
                if any(normalize(t['code']) in range(0x8302, 0x8306) for t in parsed['tokens']):
                    kinds.append('button_symbol')
                if b'|' in token_raw:
                    kinds.append('pipe')
                if kinds and len(candidates) < 32:
                    candidates.append(dict(stage=path.parent.name, index=index, kinds=kinds,
                                           bytes=len(raw), text=parsed['text'], raw_hex=raw.hex()))
        entries.append(dict(source=str(path.relative_to(ROOT)), source_sha256=hashlib.sha256(gcx.original).hexdigest(),
                            resources=len(gcx.table), seed=gcx.seed, font_count=count,
                            local_references={str(k): v for k, v in sorted(refs.items())},
                            referenced_glyphs=len(refs), unreferenced_existing_glyphs=[i for i in range(count or 0) if i not in refs],
                            banks=dict(banks), style_counts=dict(style), markup_tags=dict(tags),
                            unterminated_resources=unterminated, invalid_local_references=invalid_refs))
    boot = (ROOT/'work/source/iso/PSP_GAME/SYSDIR/BOOT.BIN').read_bytes()
    from capstone import Cs, CS_ARCH_MIPS, CS_MODE_MIPS32, CS_MODE_LITTLE_ENDIAN
    from elftools.elf.elffile import ELFFile
    elf = ELFFile(io.BytesIO(boot))
    section = elf.get_section_by_name('.text')
    delta = section['sh_offset']-section['sh_addr']
    lines = [f'source=work/source/iso/PSP_GAME/SYSDIR/BOOT.BIN', f'sha256={hashlib.sha256(boot).hexdigest()}',
             f'ELF .text file offset = virtual address + 0x{delta:x}', 'Allegrex-specific undecoded words are marked .byte.']
    cs = Cs(CS_ARCH_MIPS, CS_MODE_MIPS32+CS_MODE_LITTLE_ENDIAN)
    cs.skipdata = True
    for start, end in DISASSEMBLY_RANGES:
        lines.append(f'\nRANGE 0x{start:x}..0x{end:x}')
        for instruction in cs.disasm(boot[start+delta:end+delta], start):
            lines.append(f'{instruction.address:08x}  {instruction.bytes.hex()}  {instruction.mnemonic:8s} {instruction.op_str}')
    disassembly = ROOT/'reports/codec-disassembly.txt'
    disassembly.parent.mkdir(parents=True, exist_ok=True)
    evidence = '\n'.join(lines)+'\n'
    if disassembly.exists():
        if disassembly.read_text(encoding='utf-8') != evidence:
            raise FileExistsError(f'Existing disassembly differs: {disassembly}')
    else:
        with disassembly.open('x', encoding='utf-8') as f:
            f.write(evidence)
    write_json_new(ROOT/'reports/codec-title-original-map120.json', TITLE_MAP)
    result = dict(format='acd1-token-scan-v1', expected_files=86, scanned_files=len(files), skipped_files=0,
                  expected_resources=sum(x['resources'] for x in entries), **aggregate,
                  failed_resources=len(failures), failures=failures, files=entries,
                  candidate_samples=candidates, checks=checks,
                  scope='Every resource pool in 86 extracted GCX/FCX files. Not an audit of arbitrary embedded BOOT/procedure strings.',
                  limits=['Unknown local glyphs retain explicit raw tokens.',
                          'Unreferenced existing glyphs are observations, not permission to overwrite.',
                          'First-bank generation only; bank4 address setup is static evidence without runtime capacity acceptance.'])
    write_json_new(args.report, result)
    print(json.dumps(dict(report=str(args.report), files=len(files), resources=aggregate['resources_scanned'],
                          failures=len(failures), invalid_reference_files=sum(bool(x['invalid_local_references']) for x in entries),
                          unterminated_files=sum(bool(x['unterminated_resources']) for x in entries),
                          checks_passed=len(checks)), ensure_ascii=True))


if __name__ == '__main__':
    main()
