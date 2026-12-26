"""Strict full-translation font preparation for ULJM05001.

The accepted v005 font renderer is intentionally not changed. This module uses
one fixed 22px Noto profile for all large Chinese and native Fusion10 for small
Chinese. It never falls back, scales individual glyphs or reassigns old glyphs
to different characters. Same-Unicode redraw is explicit and source-bound.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFont

from acd1_fonts import DEFAULT_FONTS, NoFontError, font_model, glyph_image, pack_glyph, read_cmap, sha
from acd1_gcx_resources import GcxResources

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = {
    24: dict(px=22, weight=500, origin=(1, -2), source='Noto Sans SC'),
    10: dict(px=10, weight=None, origin=(0, 0), source='Fusion Pixel 10px Mono zh-Hans'),
}
PROTECTED_GRAPHICS = set('○△□×■▲●★→↑↓←')


class FullFontError(ValueError):
    pass


@lru_cache(maxsize=2)
def _font(side: int) -> ImageFont.FreeTypeFont:
    settings = SETTINGS[side]
    font = ImageFont.truetype(str(DEFAULT_FONTS[side]), settings['px'])
    if settings['weight'] is not None:
        axes = font.get_variation_axes()
        if len(axes) != 1 or axes[0]['name'] != b'Weight':
            raise FullFontError('Expected the fixed Noto SC weight axis')
        font.set_variation_by_axes([settings['weight']])
    return font


@lru_cache(maxsize=16384)
def render_character(char: str, side: int) -> bytes:
    if side not in SETTINGS or len(char) != 1 or 0xd800 <= ord(char) <= 0xdfff:
        raise FullFontError('Expected one valid Unicode scalar and side 24/10')
    if ord(char) < 128 or char in PROTECTED_GRAPHICS:
        raise FullFontError(f'ASCII or protected graphic is not a new Chinese glyph: {char!r}')
    path = DEFAULT_FONTS[side]
    if not read_cmap(path).get(ord(char)):
        raise FullFontError(f'Missing U+{ord(char):04X} {char!r} in single font {path}')
    border = 16
    canvas = Image.new('L', (side + 2 * border, side + 2 * border))
    x, y = SETTINGS[side]['origin']
    ImageDraw.Draw(canvas).text((border + x, border + y), char, font=_font(side), fill=255)
    bounds = canvas.getbbox()
    if bounds is None and char != '\u3000':
        raise FullFontError(f'Unexpected blank glyph U+{ord(char):04X}')
    if bounds and (bounds[0] < border or bounds[1] < border or bounds[2] > border + side or bounds[3] > border + side):
        raise FullFontError(f'Glyph U+{ord(char):04X} clips the fixed {side}px cell: {bounds}')
    packed = pack_glyph(canvas.crop((border, border, border + side, border + side)))
    if not any(packed) and char != '\u3000':
        raise FullFontError(f'Glyph U+{ord(char):04X} vanished during quantization')
    if pack_glyph(glyph_image(packed, side)) != packed:
        raise FullFontError('2bpp roundtrip differs')
    return packed


def _same_cjk(char: str) -> bool:
    return len(char) == 1 and (0x3400 <= ord(char) <= 0x4dbf or 0x4e00 <= ord(char) <= 0x9fff)


def _complete_map(original_unicode_map: dict | None, model: dict, data: bytes) -> dict[int, str]:
    if not isinstance(original_unicode_map, dict) or original_unicode_map.get('complete') is not True:
        raise FullFontError('Same-Unicode redraw requires an explicitly complete source-bound mapping')
    body = data[model['start']:model['start'] + model['size']]
    if original_unicode_map.get('source_font_sha256') != sha(body):
        raise FullFontError('Complete mapping is for a different original font body')
    source = original_unicode_map.get('mapping')
    if not isinstance(source, dict):
        raise FullFontError('Complete mapping has no mapping object')
    mapping = {int(index): value for index, value in source.items()}
    if len(mapping) != len(source) or set(mapping) != set(range(model['count'])) or any(not isinstance(v, str) or len(v) != 1 for v in mapping.values()):
        raise FullFontError('Complete mapping must explain every original slot with exactly one character')
    return mapping


def prepare_font(data: bytes, characters, side: int, *, max_glyphs: int = 2040,
                 original_unicode_map: dict | None = None, reuse_same_unicode: bool = False) -> tuple[bytes, dict]:
    """Prepare one script in memory; caller encodes text using zero_based_index.

    characters is a collection of actual target Chinese/punctuation scalars,
    excluding raw English/buttons/diagram carriers. Both sides sort the set.
    Optional reuse map: {complete:true, source_font_sha256:..., mapping:{index:char}}.
    Only exact CJK Unicode matches may be redrawn; no old slot is released or
    reassigned to another meaning. This does not assert every old byte remains.
    """
    if side not in SETTINGS or not isinstance(max_glyphs, int) or not 1 <= max_glyphs <= 2040:
        raise FullFontError('Only side 24/10 and explicit capacity up to verified 2040 are supported')
    values = list(characters)
    if any(not isinstance(c, str) or len(c) != 1 for c in values):
        raise FullFontError('characters must contain individual Unicode scalars')
    chars = sorted(set(values))
    try:
        model = font_model(data, side)
    except NoFontError:
        if chars or reuse_same_unicode:
            raise FullFontError('This special script has no normal local font; cannot inject target glyphs')
        return data, dict(zero_based_index={}, source_hash=sha(data), settings=SETTINGS[side],
                          font_source_sha256=sha(DEFAULT_FONTS[side].read_bytes()),
                          original_count=0, final_count=0, added=0, allowed_modified_original_indices=[],
                          old_font_bytes_unchanged=True, procedure_suffix_unchanged=True,
                          single_source=True, fallback=False, special_no_font=True)
    if model['count'] > max_glyphs:
        raise FullFontError('Original font already exceeds the requested budget')
    old_body = data[model['start']:model['start'] + model['size']]
    indices, reuse = {}, {}
    if reuse_same_unicode:
        original = _complete_map(original_unicode_map, model, data)
        for char in chars:
            if _same_cjk(char):
                match = next((i for i in range(model['count']) if original[i] == char), None)
                if match is not None:
                    indices[char] = match
                    reuse[match] = char
    appended = [c for c in chars if c not in indices]
    if model['count'] + len(appended) > max_glyphs:
        raise FullFontError(f'Font budget exceeded: original={model["count"]}, targets={len(chars)}, same_unicode={len(reuse)}, append={len(appended)}, max={max_glyphs}; no truncation/fallback')
    for offset, char in enumerate(appended):
        indices[char] = model['count'] + offset
    glyphs = {char: render_character(char, side) for char in chars}
    insertion = model['block'] + model['proc']
    added_body = b''.join(glyphs[c] for c in appended)
    result = bytearray(data[:insertion] + added_body + data[insertion:])
    struct.pack_into('<I', result, model['block'], model['proc'] + len(added_body))
    struct.pack_into('<I', result, model['start'] - 4, model['size'] + len(added_body))
    redrawn = []
    for index, char in sorted(reuse.items()):
        start = model['start'] + index * model['stride']
        old = data[start:start + model['stride']]
        result[start:start + model['stride']] = glyphs[char]
        redrawn.append(dict(index=index, unicode=char, expected_original_sha256=sha(old),
                            replacement_sha256=sha(glyphs[char]), same_unicode=True,
                            proof_source_font_sha256=sha(old_body)))
    output = bytes(result)
    after = font_model(output, side)
    if after['count'] != model['count'] + len(appended) or output[after['block'] + after['proc']:] != data[insertion:]:
        raise FullFontError('Font count or procedure suffix differs')
    for index in range(model['count']):
        start = model['start'] + index * model['stride']
        expected = glyphs[reuse[index]] if index in reuse else data[start:start + model['stride']]
        if output[start:start + model['stride']] != expected:
            raise FullFontError('An unapproved old glyph changed')
    original_resources, rebuilt_resources = GcxResources(data), GcxResources(output)
    if original_resources.table != rebuilt_resources.table or original_resources.plain != rebuilt_resources.plain or original_resources.procs != rebuilt_resources.procs:
        raise FullFontError('Font preparation changed resources or the procedure table')
    for char, index in indices.items():
        start = after['start'] + index * after['stride']
        if output[start:start + after['stride']] != glyphs[char]:
            raise FullFontError('Final target glyph differs from the single source')
    evidence = ROOT / 'reports/font-boundary-runtime-v001.json'
    return output, dict(zero_based_index=indices, source_hash=sha(data), source_sha256=sha(data),
                        output_sha256=sha(output), original_font_sha256=sha(old_body),
                        source_file=str(DEFAULT_FONTS[side]), font_source_sha256=sha(DEFAULT_FONTS[side].read_bytes()),
                        source_font_hash=sha(DEFAULT_FONTS[side].read_bytes()), settings=SETTINGS[side], side=side,
                        original_count=model['count'], target_characters=len(chars), added=len(appended),
                        final_count=after['count'], max_glyphs=max_glyphs, reuse_same_unicode=reuse_same_unicode,
                        allowed_modified_original_indices=sorted(reuse), allowed_modified_old_glyphs=redrawn,
                        old_font_bytes_unchanged=not redrawn, procedure_suffix_unchanged=True,
                        resource_pool_unchanged=True, single_source=True, fallback=False,
                        glyph_sha256={c: sha(glyphs[c]) for c in chars},
                        capacity_evidence=str(evidence.relative_to(ROOT)) if evidence.exists() else None,
                        capacity_evidence_sha256=sha(evidence.read_bytes()) if evidence.exists() else None,
                        scope='Font preparation only; no text patch, container build or full-game acceptance')
