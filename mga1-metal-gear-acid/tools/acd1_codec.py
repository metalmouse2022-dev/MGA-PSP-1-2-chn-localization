"""ULJM05001/1.02 token codec, bound to this project's BOOT evidence.

This module is a resource-string codec, not a GCL compiler.  Raw tokens and
opaque tails are always retained; unknown Unicode and truncated input fail.
See reports/codec-disassembly.txt and docs/文本编码.md for evidence limits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

STYLE_BITS = 0x6000
FIRST_LOCAL_CAPACITY = 1020  # Verified address range, not a total capacity claim.
HIRAGANA = ''.join(chr(c) for c in range(0x3041, 0x3094) if c not in (0x3090, 0x3091))
KATAKANA = ''.join(chr(c) for c in range(0x30A1, 0x30F7) if c not in (0x30F0, 0x30F1))
SYMBOLS = ' ○△□×！？、。」』]〉》】”’ー−…‥「『〈《[【“‘'
FIXED = {0x8101+i: c for i, c in enumerate(HIRAGANA)}
FIXED.update({0x8201+i: c for i, c in enumerate(KATAKANA)})
FIXED.update({0x8301+i: c for i, c in enumerate(SYMBOLS)})


def read_token(data: bytes, offset: int = 0) -> tuple[int, int]:
    if not 0 <= offset < len(data):
        raise ValueError('token offset outside input')
    first = data[offset]
    if first == 0x1f or first >= 0x80:
        if offset+1 >= len(data):
            raise ValueError(f'truncated two-byte token at {offset}')
        second = data[offset+1]
        return ((second+0x7f) | 0x8000 if first == 0x1f else first << 8 | second), offset+2
    return 0x8000 | first, offset+1


def normalize(code: int) -> int:
    if not 0 <= code <= 0xffff:
        raise ValueError('code outside u16')
    return code & ~STYLE_BITS


def glyph_reference(code: int) -> tuple[str, int] | None:
    """BOOT 0x6B980 / 0x6D118; raw low-byte 00 is not a terminator."""
    code = normalize(code)
    high = code >> 8
    if high == 0x81:
        return 'fixed', code-0x8101
    if high == 0x82:
        return 'fixed', code-0x81b0
    if high == 0x83:
        return 'fixed', code-0x825c
    if high >= 0x84:
        bank = int((code-0x8400)/0x400)
        index = code-bank*0x400-0x8401
        index -= int(index/256)  # MIPS signed truncation, not Python floor.
        return f'bank{bank}', index
    return None


def local_index(code: int) -> int | None:
    ref = glyph_reference(code)
    if ref is None or ref[0] not in ('bank2', 'bank4'):
        return None
    return ref[1] + (1020 if ref[0] == 'bank4' else 0)


def encode_local_glyph(index: int) -> int:
    """Conservative first-bank encoder; upper banks need a runtime test."""
    if not 0 <= index < FIRST_LOCAL_CAPACITY:
        raise ValueError('sample encoder only permits local indices 0..1019')
    page, within = divmod(index, 255)
    return 0x8c01 + page*256 + within


def decode_token(code: int, local_map: dict | None = None) -> str:
    normalized = normalize(code)
    if 0x8000 <= normalized <= 0x807f:
        value = normalized & 0xff
        if value == 0:
            return ''
        return chr(value) if value in (9, 10, 13) or value >= 0x20 else f'<control:{value:02x}>'
    if normalized in FIXED:
        return FIXED[normalized]
    index = local_index(code)
    if index is not None:
        value = (local_map or {}).get(index, (local_map or {}).get(str(index)))
        if value is not None:
            return value
        return f'<local:{index}>'
    reference = glyph_reference(code)
    if reference is not None:
        return f'<glyph:{reference[0]}:{reference[1]}>'
    return f'<unknown:{normalized:04x}>'


def tokenize(data: bytes, local_map: dict | None = None) -> dict:
    tokens = []
    cursor = 0
    terminated = False
    while cursor < len(data):
        start = cursor
        code, cursor = read_token(data, cursor)
        ref = glyph_reference(code)
        record = dict(offset=start, raw_hex=data[start:cursor].hex(), code=code,
                      normalized=normalize(code), style_bits=code & STYLE_BITS,
                      display=decode_token(code, local_map))
        if ref is not None:
            record.update(glyph_bank=ref[0], glyph_index=ref[1])
        index = local_index(code)
        if index is not None:
            record['local_glyph_index'] = index
        tokens.append(record)
        if data[start:cursor] == b'\0':
            terminated = True
            break
    return dict(text=''.join(t['display'] for t in tokens), tokens=tokens,
                terminated=terminated, trailing_hex=data[cursor:].hex())


def rebuild_tokens(parsed: dict) -> bytes:
    return b''.join(bytes.fromhex(t['raw_hex']) for t in parsed['tokens']) + bytes.fromhex(parsed['trailing_hex'])


def resource_text_layout(data: bytes) -> dict:
    parsed = tokenize(data)
    if not parsed['terminated']:
        raise ValueError('resource has no single-byte NUL terminator')
    end = parsed['tokens'][-1]['offset']+1
    tail = data[end:]
    first = next((i for i, v in enumerate(tail) if v), None)
    boundary = len(data) if first is None else end+first
    return dict(slot_bytes=len(data), max_bytes=boundary,
                preserved_tail_offset=boundary, preserved_tail_hex=data[boundary:].hex())


def pad_resource_text(original: bytes, encoded: bytes) -> bytes:
    layout = resource_text_layout(original)
    parsed = tokenize(encoded)
    if not encoded or not parsed['terminated'] or parsed['trailing_hex']:
        raise ValueError('encoded text must end at its single-byte NUL')
    if len(encoded) > layout['max_bytes']:
        raise ValueError(f"text {len(encoded)} bytes exceeds budget {layout['max_bytes']}")
    return encoded + b'\0'*(layout['max_bytes']-len(encoded)) + bytes.fromhex(layout['preserved_tail_hex'])


def encode_plain(text: str, local_codes: dict[str, int] | None = None) -> bytes:
    reverse = {char: code for code, char in FIXED.items()}
    reverse.update(local_codes or {})
    out = bytearray()
    for char in text:
        if char in '\0<|':
            raise ValueError('NUL/renderer markup needs explicit handling')
        if char in '\t\n\r' or 0x20 <= ord(char) <= 0x7e:
            out.append(ord(char))
        elif char in reverse:
            code = reverse[char]
            if local_index(code) is None and normalize(code) not in FIXED:
                raise ValueError(f'invalid glyph mapping for {char!r}')
            out.extend(code.to_bytes(2, 'big'))
        else:
            raise ValueError(f'no glyph for U+{ord(char):04X} {char!r}')
    return bytes(out)


def protected_markup(data: bytes) -> list[str]:
    """Return byte-exact renderer tags, rejecting incomplete/unknown brackets.

    This intentionally protects the complete ruby tag, including its text.
    To translate ruby content, use an explicit separately reviewed tag edit.
    """
    tokens = tokenize(data)['tokens']
    tags, active = [], None
    for token in tokens:
        raw = bytes.fromhex(token['raw_hex'])
        if raw == b'<':
            if active is not None:
                raise ValueError('nested renderer markup')
            active = bytearray(raw)
        elif active is not None:
            active.extend(raw)
            if raw == b'>':
                tags.append(bytes(active).hex())
                active = None
        elif raw == b'>':
            raise ValueError('unmatched renderer markup close')
    if active is not None:
        raise ValueError('unterminated renderer markup')
    return tags


def validate_protected_markup(original: bytes, replacement: bytes, *,
                              allow_ruby_reencode: bool = False,
                              original_map: dict | None = None,
                              replacement_map: dict | None = None,
                              ruby_edits: list[dict] | None = None) -> None:
    """Keep controls byte-exact; optionally reencode identical ruby text.

    The opt-in exception requires the same Unicode character in each local
    glyph token, unchanged style bits, and every nonlocal byte unchanged.
    Translating ruby requires an exact expected_hex/replacement_hex allowlist.
    Other tags and the number/order of tags remain protected.
    """
    before, after = protected_markup(original), protected_markup(replacement)
    if len(before) != len(after):
        raise ValueError('renderer tag count changed')
    for oldhex, newhex in zip(before, after):
        if oldhex == newhex:
            continue
        old, new = bytes.fromhex(oldhex), bytes.fromhex(newhex)
        old_tokens = tokenize(old, original_map)['tokens']
        new_tokens = tokenize(new, replacement_map)['tokens']
        approved = any(e.get('expected_hex') == oldhex and e.get('replacement_hex') == newhex
                       for e in ruby_edits or [])
        if approved:
            for tag, records in [(old, old_tokens), (new, new_tokens)]:
                commas = [i for i,t in enumerate(records) if t['raw_hex'] == '2c']
                if not (tag.startswith(b'<R=') and tag.endswith(b'>') and len(commas) == 1
                        and 3 < commas[0] < len(records)-2
                        and all(t['raw_hex'] not in ('00','0a','0d','3c','3e') for t in records[3:-1])):
                    raise ValueError('approved ruby edit is not a nonempty <R=text,reading> tag')
            continue
        comma_count = sum(t['raw_hex'] == '2c' for t in old_tokens)
        if not (allow_ruby_reencode and old.startswith(b'<R=') and new.startswith(b'<R=')
                and comma_count == 1 and len(old_tokens) == len(new_tokens)):
            raise ValueError('renderer tag bytes/order changed; explicit tag-edit review required')
        for a, b in zip(old_tokens, new_tokens):
            if a['raw_hex'] == b['raw_hex']:
                continue
            if not ('local_glyph_index' in a and 'local_glyph_index' in b
                    and a['display'] == b['display']
                    and not a['display'].startswith('<')
                    and a['style_bits'] == b['style_bits']):
                raise ValueError('ruby reencode changed text, style, delimiters or control bytes')


def export_resource_file(source: Path, destination: Path, local_map: dict | None = None,
                         indices: list[int] | None = None) -> dict:
    from acd1_gcx_resources import GcxResources
    raw = source.read_bytes()
    gcx = GcxResources(raw)
    records = []
    selected = list(range(len(gcx.table))) if indices is None else indices
    if len(set(selected)) != len(selected):
        raise ValueError('duplicate export indices')
    for index in selected:
        if not 0 <= index < len(gcx.table):
            raise ValueError('export index outside table')
        table = gcx.table[index]
        slot = gcx.resource(index)
        parsed = tokenize(slot, local_map)
        if rebuild_tokens(parsed) != slot:
            raise ValueError(f'token roundtrip failed for resource {index}')
        records.append(dict(index=index, flags=table >> 24, range=list(gcx.ranges[index]),
                            raw_hex=slot.hex(), **parsed))
    result = dict(format='acd1-token-export-v1', source=str(source.resolve()),
                  source_sha256=hashlib.sha256(raw).hexdigest(), source_info=gcx.summary(),
                  export_scope=dict(expected=len(gcx.table),exported=len(records),skipped=len(gcx.table)-len(records)),
                  normalization_mask='~0x6000', resources=records)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open('x', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write('\n')
    return dict(output=str(destination), resources=len(records), roundtrip=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--local-map', type=Path)
    parser.add_argument('--map-stage',help='select a stage mapping from codec-original-glyph-maps.json')
    parser.add_argument('--indices',help='comma-separated resource indices; default exports every resource')
    args = parser.parse_args()
    mapping = json.loads(args.local_map.read_text(encoding='utf-8')) if args.local_map else None
    if args.map_stage:
        if mapping is None:
            parser.error('--map-stage requires --local-map')
        mapping=mapping['stages'][args.map_stage]['mapping']
    indices=[int(x) for x in args.indices.split(',')] if args.indices is not None else None
    print(json.dumps(export_resource_file(args.source, args.output, mapping,indices)))
