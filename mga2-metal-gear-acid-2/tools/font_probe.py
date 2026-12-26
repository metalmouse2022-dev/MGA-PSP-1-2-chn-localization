"""ULJM05047 embedded fonts: inspect, render, strictly append Chinese glyphs.

No source file is modified. Uses the game's actual MSB-first 2bpp pixel format;
normal GCX glyphs are 18x18 and res_rsrc.fcx glyphs are 10x10.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import struct
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
FONT_ROOT = Path(os.environ.get('MGA2_FONT_ROOT', ROOT / 'reference/fonts'))
DEFAULT_FONTS = {
    18: Path(os.environ.get('MGA2_FONT_18', ROOT / 'reference/fonts/ucs-fonts/18x18ja.bdf')),
    10: Path(os.environ.get('MGA2_FONT_FUSION10', ROOT / 'reference/fonts/fusion10/fusion-pixel-10px-monospaced-zh_hans.ttf')),
}


class NoFontError(ValueError):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def gcx_font_model(data: bytes, small: bool = False) -> dict:
    if len(data) < 28:
        raise ValueError('Truncated GCX')
    pos = 4
    while pos + 4 <= len(data) and struct.unpack_from('<I', data, pos)[0] != 0xffffffff:
        pos += 4
    if pos + 24 > len(data):
        raise ValueError('GCX procedure-table sentinel missing')
    block = pos + 4
    proc, table, strings, font, seed = struct.unpack_from('<5I', data, block)
    if font == proc or table == strings == font and proc == font + 4:
        raise NoFontError('GCX has no embedded font (e.g. lobby); no size word is present')
    font_start = block + font
    font_size = struct.unpack_from('<I', data, font_start)[0]
    if font + 4 + font_size != proc:
        raise ValueError('Font size / procedure offset contract mismatch')
    side = 10 if small else 18
    stride = side * side // 4
    if font_size % stride:
        raise ValueError(f'Font body {font_size} is not a multiple of {stride}')
    if block + proc > len(data):
        raise ValueError('Font/procedure region outside GCX')
    return dict(block=block, proc=proc, table=table, strings=strings,
                font=font, seed=seed, start=font_start + 4,
                size=font_size, side=side, stride=stride,
                count=font_size // stride)


def glyph_image(packed: bytes, side: int) -> Image.Image:
    if len(packed) != side * side // 4:
        raise ValueError('Wrong 2bpp glyph length')
    image = Image.new('L', (side, side))
    image.putdata([((packed[k // 4] >> (6 - 2 * (k % 4))) & 3) * 85
                   for k in range(side * side)])
    return image


def pack_glyph(image: Image.Image) -> bytes:
    pixels = list(image.convert('L').getdata())
    if len(pixels) % 4:
        raise ValueError('Expected pixel count divisible by four')
    values = [min(3, (v * 3 + 127) // 255) for v in pixels]
    return bytes((values[i] << 6) | (values[i+1] << 4) |
                 (values[i+2] << 2) | values[i+3]
                 for i in range(0, len(values), 4))


def local_code(index_one_based: int) -> bytes:
    if not 1 <= index_one_based <= 3060:
        raise ValueError('Local code outside observed two-byte lead-byte space')
    # The runtime divides each font-group into 255-character pages: xx00 is
    # not generated. 8c01 -> slot 0; 8cff -> slot 254; 8d01 -> slot 255.
    # BOOT vaddr 0x9B580 a1=2 setter initializes font banks 2,4,6 at
    # glyph offsets 0,1020,2040. Banks 3/5 are another font source.
    bank, within = divmod(index_one_based-1, 1020)
    page, low = divmod(within, 255)
    return (0x8c00 + bank*0x800 + page*256 + low+1).to_bytes(2, 'big')


@lru_cache(maxsize=12)
def read_cmap(font_path: Path) -> dict[int, int]:
    """Read Unicode sfnt cmap format 4/12 without a fontTools dependency."""
    data = font_path.read_bytes()
    count = struct.unpack_from('>H', data, 4)[0]
    tables = {data[12+i*16:16+i*16]: struct.unpack_from('>II', data, 20+i*16)
              for i in range(count)}
    start, size = tables[b'cmap']
    num = struct.unpack_from('>H', data, start+2)[0]
    mapping = {}
    candidates = []
    for i in range(num):
        platform, encoding, relative = struct.unpack_from('>HHI', data, start+4+i*8)
        if platform not in (0, 3) or platform == 3 and encoding not in (1, 10):
            continue
        sub = start + relative
        fmt = struct.unpack_from('>H', data, sub)[0]
        candidates.append((fmt, sub))
    for fmt, sub in sorted(candidates):
        if fmt == 12:
            groups = struct.unpack_from('>I', data, sub+12)[0]
            for j in range(groups):
                first, last, glyph = struct.unpack_from('>III', data, sub+16+j*12)
                mapping.update((cp, glyph + cp - first) for cp in range(first, last+1))
        elif fmt == 4:
            segments = struct.unpack_from('>H', data, sub+6)[0] // 2
            ends = sub + 14
            starts = ends + segments*2 + 2
            deltas = starts + segments*2
            ranges = deltas + segments*2
            for j in range(segments):
                first = struct.unpack_from('>H', data, starts+2*j)[0]
                last = struct.unpack_from('>H', data, ends+2*j)[0]
                delta = struct.unpack_from('>h', data, deltas+2*j)[0]
                relative = struct.unpack_from('>H', data, ranges+2*j)[0]
                for cp in range(first, last+1):
                    if relative:
                        gid = struct.unpack_from('>H', data, ranges+2*j+relative+2*(cp-first))[0]
                        gid = ((gid+delta)&65535) if gid else 0
                    else:
                        gid = (cp+delta)&65535
                    if gid:
                        mapping[cp] = gid
    return mapping


@lru_cache(maxsize=8)
def read_bdf(font_path: Path) -> tuple[dict, dict[int, dict]]:
    """Return BDF metadata and exact bitmaps; no outline rasterizer involved."""
    meta, glyphs, current = {}, {}, None
    bitmap = False
    for line in font_path.read_text(encoding='ascii').splitlines():
        parts = line.split()
        if not parts:
            continue
        key = parts[0]
        if key == 'STARTCHAR':
            current = dict(name=' '.join(parts[1:]))
        elif key == 'ENDCHAR':
            if current is not None and current.get('encoding', -1) >= 0:
                glyphs[current['encoding']] = current
            current, bitmap = None, False
        elif key == 'BITMAP':
            current['rows'] = []
            bitmap = True
        elif bitmap:
            current['rows'].append(line.strip())
        elif current is not None:
            if key == 'ENCODING':
                current['encoding'] = int(parts[1])
            elif key == 'BBX':
                current['bbx'] = tuple(map(int, parts[1:]))
            elif key == 'DWIDTH':
                current['advance'] = tuple(map(int, parts[1:]))
        elif key in ('FONTBOUNDINGBOX',):
            meta[key] = tuple(map(int, parts[1:]))
        elif key in ('FONT_ASCENT', 'FONT_DESCENT', 'PIXEL_SIZE', 'CHARS'):
            meta[key] = int(parts[1])
        elif key in ('COPYRIGHT', 'FONT'):
            meta[key] = ' '.join(parts[1:])
    if len(glyphs) != meta['CHARS']:
        raise ValueError('BDF character count mismatch')
    return meta, glyphs


def render_character(char: str, side: int, font_path: Path | None = None, *, native_size: int | None = None) -> bytes:
    path = font_path or DEFAULT_FONTS[side]
    if path.suffix.lower() == '.bdf':
        meta, glyphs = read_bdf(path)
        if len(char) != 1 or ord(char) not in glyphs:
            raise ValueError(f'Missing BDF character {char!r} in {path}')
        g = glyphs[ord(char)]
        width, height, left, bottom = g['bbx']
        top = meta['FONT_ASCENT'] - height - bottom
        if meta['PIXEL_SIZE'] != side or left < 0 or top < 0 or left+width > side or top+height > side:
            raise ValueError(f'BDF bounding box outside {side}x{side}: {char!r}')
        if len(g['rows']) != height:
            raise ValueError(f'BDF row count mismatch: {char!r}')
        image = Image.new('L', (side, side))
        for y, row in enumerate(g['rows']):
            bits = int(row, 16)
            row_bits = len(row)*4
            for x in range(width):
                image.putpixel((left+x, top+y), 255 if bits & (1 << (row_bits-x-1)) else 0)
        if not image.getbbox() and char not in ' \u3000':
            raise ValueError(f'Unexpected blank BDF glyph: {char!r}')
        return pack_glyph(image)
    if len(char) != 1 or not read_cmap(path).get(ord(char)):
        raise ValueError(f'Missing character U+{ord(char):04X} {char!r} in {path}')
    # Existing MuzaiPixel source is a native 12px font (kbitx emAscent=10,
    # emDescent=2). Preserve its pixels and center in an 18px game cell.
    native_size = native_size or (12 if side == 18 else 10)
    if not 0 < native_size <= side:
        raise ValueError('Native font size must fit the game cell')
    font = ImageFont.truetype(str(path), native_size)
    # Fixed line origin preserves the original baseline between characters.
    origin = ((side-native_size)//2, (side-native_size)//2)
    margin = 8
    image = Image.new('L', (side+margin*2, side+margin*2))
    ImageDraw.Draw(image).text((origin[0]+margin, origin[1]+margin), char,
                              font=font, fill=255)
    bounds = image.getbbox()
    if bounds is None:
        if char not in ' \u3000':
            raise ValueError(f'Unexpected blank glyph: {char}')
    elif bounds[0] < margin or bounds[1] < margin or bounds[2] > margin+side or bounds[3] > margin+side:
        raise ValueError(f'Glyph clips its {side}x{side} canvas: {char}, {bounds}')
    packed = pack_glyph(image.crop((margin, margin, margin+side, margin+side)))
    # Enforce exact packed-pixel reversibility after 4-level quantization.
    assert pack_glyph(glyph_image(packed, side)) == packed
    return packed


def append_glyphs(data: bytes, characters: str | list[str], *, small: bool = False,
                  font_path: Path | None = None, native_size: int | None = None) -> tuple[bytes, dict]:
    """Append without changing any old glyph or text/procedure content.

    Returns rebuilt GCX plus its Unicode->local-code ledger. No disk mutation.
    All new glyphs are appended even if a visually equivalent original exists;
    this avoids relying on an incomplete Japanese Unicode map.
    """
    model = gcx_font_model(data, small)
    chars = list(dict.fromkeys(characters))
    if not chars:
        return data, dict(mapping={}, original_count=model['count'], added=0)
    path = font_path or DEFAULT_FONTS[model['side']]
    if small and model['count'] + len(chars) > 1020:
        raise ValueError('FCX small-font cross-segment codes wrap on the observed menu path; allocate proven-free cells below1020 with fcx_font_fix instead')
    if model['count'] + len(chars) > 3060:
        raise ValueError('Appending beyond 3060 glyphs crosses verified runtime font banks 2/4/6')
    packed = [render_character(c, model['side'], path,native_size=native_size) for c in chars]
    insertion = model['block'] + model['proc']
    body = b''.join(packed)
    output = bytearray(data[:insertion] + body + data[insertion:])
    struct.pack_into('<I', output, model['block'], model['proc'] + len(body))
    struct.pack_into('<I', output, model['start']-4, model['size'] + len(body))
    result = bytes(output)
    rebuilt = gcx_font_model(result, small)
    assert rebuilt['count'] == model['count'] + len(chars)
    assert result[model['start']:insertion] == data[model['start']:insertion]
    assert result[insertion+len(body):] == data[insertion:]
    ledger = dict(original_count=model['count'], added=len(chars), side=model['side'],native_size=native_size or model['side'],
                  font=str(path), font_sha256=sha(path.read_bytes()),
                  old_font_sha256=sha(data[model['start']:insertion]),
                  new_glyph_bytes=len(body),
                  mapping={c: dict(index=model['count']+j+1,
                                   code=local_code(model['count']+j+1).hex(),
                                   sha256=sha(packed[j])) for j,c in enumerate(chars)})
    return result, ledger


def render_sheet(data: bytes, target: Path, small: bool = False, columns: int = 16) -> dict:
    model = gcx_font_model(data, small)
    cell, side, count = 72, model['side'], model['count']
    image = Image.new('RGB', (columns*cell, ((count+columns-1)//columns)*cell), '#303038')
    draw = ImageDraw.Draw(image)
    for i in range(count):
        a = model['start'] + i*model['stride']
        glyph = glyph_image(data[a:a+model['stride']], side)
        x,y = i%columns*cell, i//columns*cell
        image.paste(glyph.resize((side*2,side*2), Image.Resampling.NEAREST), (x,y+18))
        label = f'{i+1}:{local_code(i+1).hex()}' if i < 3060 else f'index {i+1}'
        draw.text((x,y), label, fill='white')
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target)
    return model


def inspect_project():
    out = ROOT/'work/font'
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    font_sources = list((ROOT/'work/dar').glob('*/scenerio.gcx'))
    font_sources += list((ROOT/'work/dar').glob('*/*.fcx'))
    for source in font_sources:
        small = source.suffix == '.fcx'
        data = source.read_bytes()
        try:
            model = gcx_font_model(data, small)
        except NoFontError as e:
            rows.append(dict(path=str(source.relative_to(ROOT)), status='skipped_no_font', error=str(e)))
            continue
        except ValueError as e:
            rows.append(dict(path=str(source.relative_to(ROOT)), status='failed', error=str(e)))
            continue
        name = source.parent.name+'-'+source.stem+'.png'
        render_sheet(data, out/name, small)
        rows.append(dict(path=str(source.relative_to(ROOT)), status='parsed', **model,
                         body_sha256=sha(data[model['start']:model['start']+model['size']]),
                         sheet=str((out/name).relative_to(ROOT))))
    samples = '中文测试回合结束确认取消卡牌选择行动教程任务斯内克维纳斯攻击防御移动装备目标生命值恢复伤害范围持续回合'
    fonts = []
    for side,path in DEFAULT_FONTS.items():
        cmap = read_bdf(path)[1] if path.suffix.lower() == '.bdf' else read_cmap(path)
        missing = [c for c in dict.fromkeys(samples) if not cmap.get(ord(c))]
        rendered = []
        errors = []
        for char in dict.fromkeys(samples):
            try:
                render_character(char, side, path)
                rendered.append(char)
            except ValueError as e:
                errors.append(str(e))
        fonts.append(dict(side=side,path=str(path),sha256=sha(path.read_bytes()),
                          sample=samples,missing=missing,rendered=len(rendered),errors=errors))
    report = dict(fonts=rows, chinese_sources=fonts,
                  checks=dict(expected=len(font_sources),scanned=len(font_sources),
                              parsed=sum(r['status']=='parsed' for r in rows),
                              skipped=sum(r['status']=='skipped_no_font' for r in rows),
                              failed=sum(r['status']=='failed' for r in rows)),
                  status='Offline font structure / glyph rendering only; in-game behavior unverified')
    dest=ROOT/'reports/font_inventory.json'
    dest.parent.mkdir(parents=True,exist_ok=True)
    dest.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(checks=report['checks'],chinese_sources=fonts),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['inspect'])
    args=parser.parse_args()
    inspect_project()
