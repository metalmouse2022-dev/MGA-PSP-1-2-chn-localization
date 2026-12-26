"""ULJM-05047 text tokens; fixed glyph mapping verified from BOOT.BIN.

BOOT virtual addresses: read token 0x9B50C; resolve glyph 0x9B62C.
Unknown local glyphs remain explicit. This is not a GCL source codec.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


HIRAGANA = "".join(chr(code) for code in range(0x3041, 0x3094) if code not in (0x3090, 0x3091))
KATAKANA = "".join(chr(code) for code in range(0x30A1, 0x30F7) if code not in (0x30F0, 0x30F1))
# idx165 is the initialized blank slot. Glyph shapes do not identify a unique
# Unicode spelling for visually equivalent dashes/quotes; raw codes are kept.
SYMBOLS = " ○△□×！？、。」』]〉》】”’ー−…‥「『〈《[【“‘"
FIXED = {0x8101 + i: char for i, char in enumerate(HIRAGANA)}
FIXED.update({0x8201 + i: char for i, char in enumerate(KATAKANA)})
FIXED.update({0x8301 + i: char for i, char in enumerate(SYMBOLS)})


def read_token(data: bytes, offset: int = 0) -> tuple[int, int]:
    if not 0 <= offset < len(data):
        raise ValueError("token offset outside resource")
    first = data[offset]
    if first == 0x1F or first >= 0x80:
        if offset + 1 >= len(data):
            raise ValueError(f"truncated two-byte token at {offset}")
        second = data[offset + 1]
        code = ((second + 0x7F) | 0x8000) if first == 0x1F else ((first << 8) | second)
        return code, offset + 2
    return 0x8000 | first, offset + 1


def glyph_reference(code: int) -> tuple[str, int] | None:
    code &= ~0x4000
    high = code >> 8
    if high == 0x81:
        return "fixed", code - 0x8101
    if high == 0x82:
        return "fixed", code - 0x81B0
    if high == 0x83:
        return "fixed", code - 0x825C
    if high >= 0x84:
        bank = (code - 0x8400) // 0x400
        index = code - bank * 0x400 - 0x8401
        # The MIPS implementation uses signed division truncated toward zero.
        index -= int(index / 256)
        return f"bank{bank}", index
    return None


def decode_token(code: int, local_map: dict | None = None, bank_maps: dict | None = None) -> str:
    normalized = code & ~0x4000
    # A legacy escaped symbol in the PS2 photo-transfer help. Its visual
    # meaning is unconfirmed; retain the exact bytes as an opaque token.
    if normalized == 0x80A8:
        return '<BYTE=1f29>'
    if 0x8000 <= normalized <= 0x807F:
        value = normalized & 0xFF
        if value == 0:
            return ""
        if value in (9, 10, 13) or value >= 0x20:
            return chr(value)
        return f"<control:{value:02x}>"
    if normalized in FIXED:
        return FIXED[normalized]
    ref = glyph_reference(normalized)
    if ref:
        bank, index = ref
        if bank in ("bank2", "bank4", "bank6"):
            index += {"bank2": 0, "bank4": 1020, "bank6": 2040}[bank]
            mapping = local_map
        else:
            mapping = (bank_maps or {}).get(bank)
        if mapping is not None:
            value = mapping.get(index, mapping.get(str(index)))
            if value is not None:
                return value
        return f"<glyph:{bank}:{index}>"
    return f"<unknown:{normalized:04x}>"


def tokenize(data: bytes, local_map: dict | None = None, bank_maps: dict | None = None) -> dict:
    records = []
    offset = 0
    terminated = False
    while offset < len(data):
        start = offset
        code, offset = read_token(data, offset)
        record = {
            "offset": start, "raw_hex": data[start:offset].hex(), "code": f"{code:04x}",
            "normalized": f"{code & ~0x4000:04x}", "flag4000": bool(code & 0x4000),
            "display": decode_token(code, local_map, bank_maps),
        }
        reference = glyph_reference(code)
        if reference:
            record.update(glyph_bank=reference[0], glyph_index=reference[1])
            if reference[0] in ("bank2", "bank4", "bank6"):
                record["local_glyph_index"] = reference[1] + {"bank2": 0, "bank4": 1020, "bank6": 2040}[reference[0]]
        records.append(record)
        # A low byte 00 in a two-byte token must NOT terminate the resource.
        if code == 0x8000 and len(data[start:offset]) == 1:
            terminated = True
            break
    return {
        "text": "".join(record["display"] for record in records),
        "tokens": records, "terminated": terminated,
        "trailing_hex": data[offset:].hex(),
        "unknown_tokens": sum(record["display"].startswith(("<glyph:", "<unknown:", "<control:")) for record in records),
    }


def encode_local_glyph(index: int) -> int:
    """GCX font setter 0x9B580 maps 1020-glyph chunks to banks 2, 4, 6."""
    if not 0 <= index < 3060:
        raise ValueError("local glyph index outside the three verified 1020-glyph chunks")
    segment, within = divmod(index, 1020)
    page, char = divmod(within, 255)
    return 0x8C00 + segment * 0x800 + page * 0x100 + char + 1


def resource_text_layout(data: bytes) -> dict:
    """Reserve opaque bytes after NUL at their exact original offsets.

    Some final slots include F/FON section-marker bytes. Zero padding before
    these bytes may be reused, but the marker is never text or disposable.
    """
    parsed = tokenize(data)
    if not parsed['terminated']:
        raise ValueError('No single-byte NUL terminator in resource')
    end = parsed['tokens'][-1]['offset'] + 1
    tail = data[end:]
    first = next((i for i, value in enumerate(tail) if value), None)
    boundary = len(data) if first is None else end + first
    return dict(slot_bytes=len(data), max_bytes=boundary,
                preserved_tail_offset=boundary, preserved_tail_hex=data[boundary:].hex())


def pad_resource_text(original: bytes, encoded: bytes) -> bytes:
    layout = resource_text_layout(original)
    if not encoded or not encoded.endswith(b'\0') or not tokenize(encoded)['terminated']:
        raise ValueError('Encoded text must include a single-byte terminator')
    if tokenize(encoded)['trailing_hex']:
        raise ValueError('Encoded text contains bytes after its terminator')
    if len(encoded) > layout['max_bytes']:
        raise ValueError(f"Text exceeds {layout['max_bytes']} bytes before opaque tail")
    return encoded + b'\0' * (layout['max_bytes'] - len(encoded)) + bytes.fromhex(layout['preserved_tail_hex'])


def encode_plain(text: str, local_codes: dict[str, int] | None = None) -> bytes:
    reverse = {char: code for code, char in FIXED.items()}
    reverse.update(local_codes or {})
    output = bytearray()
    for char in text:
        if char == "\0":
            raise ValueError("embedded NUL forbidden; append terminator explicitly")
        if char in "<|":
            raise ValueError("renderer markup character requires explicit token handling")
        if char in "\t\n\r" or 0x20 <= ord(char) <= 0x7E:
            output.append(ord(char))
        elif char in reverse:
            code = reverse[char]
            if not (0x8000 <= code <= 0xFFFF):
                raise ValueError(f"invalid encoded glyph code for {char!r}")
            output.extend(code.to_bytes(2, "big"))
        else:
            raise ValueError(f"no glyph mapping for {char!r} U+{ord(char):04X}")
    return bytes(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--local-map", type=Path)
    args = parser.parse_args()
    from gcx_resources import GcxResources
    gcx = GcxResources(args.source.read_bytes())
    local_map = json.loads(args.local_map.read_text(encoding="utf-8")) if args.local_map else None
    entries = [{"index": index, "raw_hex": gcx.resource(index).hex(), **tokenize(gcx.resource(index), local_map)} for index in range(len(gcx.table))]
    result = {"source": str(args.source), "source_info": gcx.summary(), "resources": entries}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "resource_count": len(entries), "unknown_tokens": sum(e["unknown_tokens"] for e in entries)}))


if __name__ == "__main__":
    main()
