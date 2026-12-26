"""ULJM05001 font cells and strict, single-source Chinese rasterization.

GCX cells are 24x24/2bpp and FCX cells are 10x10/2bpp in this base image.
Those storage dimensions do not assert a runtime capacity or text advance.
There is no per-character font fallback and no implicit code allocation.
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
DEFAULT_FONTS = {
    24: Path(os.environ.get('MGA1_FONT_NOTO', ROOT / 'reference/fonts/noto-sans-sc/NotoSansSC-VF.ttf')),
    10: Path(os.environ.get('MGA1_FONT_FUSION10', ROOT / 'reference/fonts/fusion10/fusion-pixel-10px-monospaced-zh_hans.ttf')),
}
FONT_SETTINGS = {
    24: {'px': 23, 'weight': 500, 'origin': (0, -2), 'source': 'Noto Sans SC'},
    10: {'px': 10, 'weight': None, 'origin': (0, 0), 'source': 'Fusion Pixel 10px Mono zh-Hans'},
}


class FontError(ValueError):
    pass


class NoFontError(FontError):
    pass


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def font_model(data: bytes, side: int = 24) -> dict:
    """Validate a local font body; recognize the zero-slot special structure."""
    if side not in (10, 24) or len(data) < 28:
        raise FontError('Expected a 24/10px ULJM05001 font-bearing script')
    pos = 4
    while pos + 4 <= len(data) and struct.unpack_from('<I', data, pos)[0] != 0xffffffff:
        pos += 4
    if pos + 24 > len(data):
        raise FontError('Missing procedure-table sentinel or block header')
    block = pos + 4
    proc, table, strings, font, seed = struct.unpack_from('<5I', data, block)
    if font == proc or table == strings == font and proc == font + 4:
        raise NoFontError('No embedded local font under the normal length-word model')
    if not 0 <= table <= strings <= font < proc <= len(data) - block:
        raise FontError('Font/resource offsets are unordered or outside the file')
    size = struct.unpack_from('<I', data, block + font)[0]
    if font + 4 + size != proc:
        raise FontError('Font byte length and procedure offset disagree')
    stride = side * side // 4
    if size % stride:
        raise FontError(f'Font length {size} is not divisible by {stride}')
    return dict(block=block, proc=proc, table=table, strings=strings, font=font,
                seed=seed, start=block + font + 4, size=size, side=side,
                stride=stride, count=size // stride)


def glyph_image(packed: bytes, side: int) -> Image.Image:
    if side not in (10, 24) or len(packed) != side * side // 4:
        raise FontError('Wrong 2bpp cell size')
    out = Image.new('L', (side, side))
    out.putdata([((packed[i // 4] >> (6 - (i % 4) * 2)) & 3) * 85
                 for i in range(side * side)])
    return out


def pack_glyph(image: Image.Image) -> bytes:
    if image.size not in ((10, 10), (24, 24)):
        raise FontError('Expected an exact 24x24 or 10x10 cell; no resizing')
    levels = [(p * 3 + 127) // 255 for p in image.convert('L').tobytes()]
    return bytes((levels[i] << 6) | (levels[i + 1] << 4) |
                 (levels[i + 2] << 2) | levels[i + 3]
                 for i in range(0, len(levels), 4))


@lru_cache(maxsize=8)
def read_cmap(path: Path) -> dict[int, int]:
    """Read Unicode cmap 4/12 from one sfnt; reject absent/.notdef glyphs."""
    data = Path(path).read_bytes()
    count = struct.unpack_from('>H', data, 4)[0]
    tables = {data[12 + i * 16:16 + i * 16]: struct.unpack_from('>II', data, 20 + i * 16)
              for i in range(count)}
    start, size = tables[b'cmap']
    if start + size > len(data):
        raise FontError('cmap table outside font')
    num = struct.unpack_from('>H', data, start + 2)[0]
    candidates = []
    for i in range(num):
        platform, encoding, relative = struct.unpack_from('>HHI', data, start + 4 + i * 8)
        if platform == 0 or platform == 3 and encoding in (1, 10):
            sub = start + relative
            candidates.append((struct.unpack_from('>H', data, sub)[0], sub))
    mapping = {}
    for fmt, sub in sorted(candidates):
        if fmt == 12:
            groups = struct.unpack_from('>I', data, sub + 12)[0]
            for j in range(groups):
                first, last, glyph = struct.unpack_from('>III', data, sub + 16 + j * 12)
                mapping.update((cp, glyph + cp - first) for cp in range(first, last + 1) if glyph + cp - first)
        elif fmt == 4:
            segments = struct.unpack_from('>H', data, sub + 6)[0] // 2
            ends = sub + 14
            starts = ends + 2 * segments + 2
            deltas = starts + 2 * segments
            ranges = deltas + 2 * segments
            for j in range(segments):
                first = struct.unpack_from('>H', data, starts + 2 * j)[0]
                last = struct.unpack_from('>H', data, ends + 2 * j)[0]
                delta = struct.unpack_from('>h', data, deltas + 2 * j)[0]
                relative = struct.unpack_from('>H', data, ranges + 2 * j)[0]
                for cp in range(first, last + 1):
                    if relative:
                        address = ranges + 2 * j + relative + 2 * (cp - first)
                        glyph = struct.unpack_from('>H', data, address)[0]
                        glyph = (glyph + delta) & 65535 if glyph else 0
                    else:
                        glyph = (cp + delta) & 65535
                    if glyph:
                        mapping[cp] = glyph
    if not mapping:
        raise FontError('No supported Unicode cmap in the selected font')
    return mapping


def font_metadata(path: Path) -> dict:
    data = Path(path).read_bytes()
    count = struct.unpack_from('>H', data, 4)[0]
    tables = {data[12 + i * 16:16 + i * 16]: struct.unpack_from('>II', data, 20 + i * 16)
              for i in range(count)}
    start, _ = tables[b'name']
    _, records, strings = struct.unpack_from('>HHH', data, start)
    names = {}
    for i in range(records):
        platform, encoding, language, name, size, offset = struct.unpack_from('>6H', data, start + 6 + i * 12)
        if name not in (0, 1, 2, 4, 5, 13, 14) or language not in (0, 0x409):
            continue
        value = data[start + strings + offset:start + strings + offset + size]
        value = value.decode('utf-16-be' if platform in (0, 3) else 'mac_roman')
        names[str(name)] = value
    return dict(path=str(Path(path).resolve()), sha256=sha(data), bytes=len(data), names=names)


@lru_cache(maxsize=8)
def _load_font(side: int, font_path: str) -> ImageFont.FreeTypeFont:
    settings = FONT_SETTINGS[side]
    font = ImageFont.truetype(font_path, settings['px'])
    if settings['weight'] is not None:
        axes = font.get_variation_axes()
        if len(axes) != 1 or axes[0]['name'] != b'Weight':
            raise FontError('Expected the documented Noto SC weight axis')
        font.set_variation_by_axes([settings['weight']])
    return font


def render_character(char: str, side: int, font_path: Path | None = None) -> bytes:
    """One fixed source per text class; missing/clipped/blank glyphs fail."""
    if side not in DEFAULT_FONTS or len(char) != 1:
        raise FontError('Expected one Unicode character and side 24 or 10')
    path = Path(font_path or DEFAULT_FONTS[side]).resolve()
    if not read_cmap(path).get(ord(char)):
        raise FontError(f'Missing U+{ord(char):04X} {char!r} in single font {path}')
    font = _load_font(side, str(path))
    border = 16
    canvas = Image.new('L', (side + 2 * border, side + 2 * border))
    x, y = FONT_SETTINGS[side]['origin']
    ImageDraw.Draw(canvas).text((border + x, border + y), char, font=font, fill=255)
    bounds = canvas.getbbox()
    if bounds is None and char not in ' \u3000':
        raise FontError(f'Unexpected blank glyph: U+{ord(char):04X}')
    if bounds and (bounds[0] < border or bounds[1] < border or
                   bounds[2] > border + side or bounds[3] > border + side):
        raise FontError(f'Glyph clips fixed {side}px cell: {char!r}: {bounds}')
    packed = pack_glyph(canvas.crop((border, border, border + side, border + side)))
    if pack_glyph(glyph_image(packed, side)) != packed:
        raise FontError('2bpp packing roundtrip differs')
    if not any(packed) and char not in ' \u3000':
        raise FontError(f'Glyph vanished during 2bpp quantization: {char!r}')
    return packed


def render_characters(characters: str, side: int, font_path: Path | None = None) -> tuple[dict[str, bytes], dict]:
    path = Path(font_path or DEFAULT_FONTS[side]).resolve()
    chars = list(dict.fromkeys(characters))
    output = {char: render_character(char, side, path) for char in chars}
    return output, dict(side=side, source_file=str(path), source_sha256=sha(path.read_bytes()),
                        settings=FONT_SETTINGS[side], single_source=True, fallback=False,
                        characters=len(chars), glyph_sha256={c: sha(b) for c, b in output.items()},
                        ink_bounds={c: glyph_image(b, side).getbbox() for c, b in output.items()})


def patch_font_slots(data: bytes, replacements: dict[int, bytes], side: int) -> tuple[bytes, dict]:
    """Replace explicit zero-based cells. Caller must prove consumer safety."""
    model = font_model(data, side)
    result = bytearray(data)
    for index, packed in replacements.items():
        if not isinstance(index, int) or not 0 <= index < model['count']:
            raise FontError(f'Font slot outside original body: {index}')
        if len(packed) != model['stride']:
            raise FontError('Replacement glyph length differs')
        start = model['start'] + index * model['stride']
        result[start:start + model['stride']] = packed
    changed_ranges = [(model['start'] + i * model['stride'], model['start'] + (i + 1) * model['stride'])
                      for i in sorted(replacements)]
    for i, (a, b) in enumerate(zip(data, result)):
        if a != b and not any(start <= i < end for start, end in changed_ranges):
            raise FontError('A non-target byte changed')
    return bytes(result), dict(model=model, cells=sorted(replacements),
                              source_sha256=sha(data), output_sha256=sha(result),
                              consumer_safety='caller must supply an all-consumer proof')


def append_font_glyphs(data: bytes, characters: str, side: int, *, max_glyphs: int,
                       font_path: Path | None = None) -> tuple[bytes, dict]:
    """Append glyphs with an explicit caller-verified cap; allocate no codes."""
    model = font_model(data, side)
    glyphs, ledger = render_characters(characters, side, font_path)
    if model['count'] + len(glyphs) > max_glyphs:
        raise FontError(f'Explicit glyph budget exceeded: {model["count"]}+{len(glyphs)}>{max_glyphs}')
    body = b''.join(glyphs.values())
    insertion = model['block'] + model['proc']
    result = bytearray(data[:insertion] + body + data[insertion:])
    struct.pack_into('<I', result, model['block'], model['proc'] + len(body))
    struct.pack_into('<I', result, model['start'] - 4, model['size'] + len(body))
    after = font_model(bytes(result), side)
    if result[model['start']:insertion] != data[model['start']:insertion] or result[insertion + len(body):] != data[insertion:]:
        raise FontError('Existing font/procedure content changed')
    ledger.update(original_count=model['count'], added=len(glyphs), final_count=after['count'],
                  explicit_max_glyphs=max_glyphs,
                  zero_based_index={char: model['count'] + i for i, char in enumerate(glyphs)})
    return bytes(result), ledger


def write_preview(characters: str, output: Path, side: int) -> dict:
    glyphs, ledger = render_characters(characters, side)
    columns, cell, zoom = 16, side * 3 + 16, 3
    image = Image.new('RGB', (columns * cell, ((len(glyphs) + columns - 1) // columns) * (cell + 18)), '#242a32')
    draw = ImageDraw.Draw(image)
    for i, (char, packed) in enumerate(glyphs.items()):
        x, y = i % columns * cell, i // columns * (cell + 18)
        glyph = glyph_image(packed, side).resize((side * zoom, side * zoom), Image.Resampling.NEAREST)
        image.paste(glyph.convert('RGB'), (x + 8, y + 18))
        draw.text((x + 5, y + 3), f'U+{ord(char):04X}', fill='white')
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output)
    ledger['preview'] = str(output.resolve())
    return ledger


def sample_references(samples: list[dict]) -> list[dict]:
    """Expand same-stage and cross-stage references while preserving identity."""
    references = []
    for sample in samples:
        primary = dict(sample, logical_stage=sample['stage'], logical_index=sample['index'])
        references.append(primary)
        references.extend(dict(primary, **extra) for extra in sample.get('extra_references', []))
    return references


def sample_character_set() -> tuple[str, dict]:
    """Use the actual planned 16 samples, excluding protected original buttons."""
    from build_sample import BUTTONS, planned_samples
    path = ROOT / 'reports/codec-sample-candidates.json'
    samples = planned_samples(json.loads(path.read_text(encoding='utf-8')))
    references = sample_references(samples)
    chars = ''.join(dict.fromkeys(c for sample in references for c in sample['replacement_text']
                                 if ord(c) > 127 and c not in BUTTONS))
    return chars, dict(logical_samples=len(samples), source_slots=len(references),
                       candidates_sha256=sha(path.read_bytes()),
                       build_script_sha256=sha((ROOT / 'tools/build_sample.py').read_bytes()),
                       source='build_sample.planned_samples replacement_text; non-ASCII excluding preserved button glyphs')


def verify_sources() -> dict:
    """Bounded original-cell, missing-glyph, and single-source checks."""
    checks = []
    for stage in ['init', 'title', 'com', 'st04', 'suspsave']:
        for name, side in [('scenerio.gcx', 24), ('localfont.fcx', 10)]:
            data = (ROOT / 'work/source/stage' / stage / name).read_bytes()
            try:
                model = font_model(data, side)
                indices = list(dict.fromkeys([0, model['count'] // 2, model['count'] - 1]))
                for i in indices:
                    cell = data[model['start'] + i * model['stride']:model['start'] + (i + 1) * model['stride']]
                    if pack_glyph(glyph_image(cell, side)) != cell:
                        raise FontError('Original cell roundtrip differs')
                changed, _ = patch_font_slots(data, {model['count'] - 1: render_character('中', side)}, side)
                if len(changed) != len(data):
                    raise FontError('Fixed-cell replacement changed file length')
                checks.append(dict(stage=stage, file=name, font_count=model['count'],
                                   original_roundtrip_cells=indices, explicit_slot_patch_non_target_preserved=True))
            except NoFontError:
                if stage != 'suspsave':
                    raise
                checks.append(dict(stage=stage, file=name, no_normal_font=True))
    negatives = []
    for char, side in [('齉', 10), ('\U0010ffff', 24)]:
        try:
            render_character(char, side)
        except FontError as error:
            negatives.append(dict(char=char, side=side, expected_failure=str(error)))
        else:
            raise FontError('A missing glyph did not fail')
    # This punctuation is outside the current 16-sample set and must fail rather
    # than receive a per-character baseline/size exception.
    try:
        render_character('；', 24)
    except FontError as error:
        negatives.append(dict(char='；', side=24, expected_failure=str(error),
                              reason='outside current sample set; fixed class settings must reject clipping'))
    else:
        raise FontError('Known unsupported punctuation no longer fails; reevaluate the documented class parameters')
    text, sample_source = sample_character_set()
    previews = {str(side): write_preview(text, ROOT / f'work/fonts/font-sample{side}.png', side)
                for side in [24, 10]}
    sources = {}
    for side, path in DEFAULT_FONTS.items():
        item = font_metadata(path)
        item.update(settings=FONT_SETTINGS[side], license='SIL Open Font License 1.1', single_source=True, fallback=False)
        if side == 24:
            item.update(source_local=str(path),
                        upstream='https://github.com/notofonts/noto-cjk',
                        license_url='https://raw.githubusercontent.com/notofonts/noto-cjk/main/Sans/LICENSE',
                        source_note='User-supplied local font; set MGA1_FONT_NOTO to override default path')
        else:
            item.update(source_local=str(path),
                        upstream='https://github.com/TakWolf/fusion-pixel-font',
                        license_url='https://raw.githubusercontent.com/TakWolf/fusion-pixel-font/master/LICENSE-OFL',
                        source_note='User-supplied local font; set MGA1_FONT_FUSION10 to override default path')
        (path.parent / 'source.json').write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding='utf-8')
        sources[str(side)] = item
    report = dict(fonts=sources, previews=previews, sample_source=sample_source,
                  source_glyph_checks=checks, negative_tests=negatives,
                  limitation='Offline cell validation only; runtime advance, baseline, capacity and display require emulator evidence')
    (ROOT / 'reports/font-validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return dict(source_scripts_checked=len(checks), original_cells_checked=sum(len(c.get('original_roundtrip_cells', [])) for c in checks),
                negative_tests=len(negatives), sample_characters=len(set(text)), report='reports/font-validation.json')


def final_readback(version: str, expected_iso_sha256: str) -> dict:
    """Independently read final ISO glyphs and all logical-sample references."""
    import io
    import re
    import pycdlib
    from acd1_archives import decode_zar, parse_dar
    from acd1_codec import tokenize
    from acd1_gcx_resources import GcxResources
    from build_sample import BUTTONS
    if not re.fullmatch(r'v[0-9]{3}[a-z0-9]*', version) or not re.fullmatch(r'[0-9a-f]{64}', expected_iso_sha256):
        raise FontError('Expected an explicit version and lowercase SHA-256')
    report_path = ROOT / f'reports/font-final-readback-{version}.json'
    if report_path.exists():
        raise FontError('Final font report already exists; do not overwrite prior evidence')
    iso_path = ROOT / f'output/MGACID_ULJM05001_zhCN_sample_{version}.iso'
    digest = hashlib.sha256()
    with iso_path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(4 << 20), b''):
            digest.update(chunk)
    if digest.hexdigest() != expected_iso_sha256:
        raise FontError('Final ISO SHA-256 differs')
    build_path = ROOT / f'reports/sample-build-{version}.json'
    build = json.loads(build_path.read_text(encoding='utf-8'))
    expanded_references = sample_references(build['samples'])
    files, all_chars, source_by_side = [], set(), {}
    local_ref_count = original_total = added_total = source_slots = 0
    iso = pycdlib.PyCdlib()
    iso.open(str(iso_path))
    try:
        for stage in build['stages']:
            stage_name = stage['stage']
            out = io.BytesIO()
            iso.get_file_from_iso_fp(out, iso_path=f'/PSP_GAME/USRDIR/stage/{stage_name}/_zar')
            members = {m.name: m.data for m in parse_dar(decode_zar(out.getvalue())).entries}
            references = [r for r in expanded_references if r['stage'] == stage_name]
            if len(stage['files']) != 2 or {f['name'] for f in stage['files']} != {'scenerio.gcx', 'localfont.fcx'}:
                raise FontError('Expected exactly one GCX and one FCX for each stage')
            source_slots += len(references)
            for item in stage['files']:
                name = item['name']
                side = 24 if name == 'scenerio.gcx' else 10
                final = members[name]
                original = (ROOT / 'work/source/stage' / stage_name / name).read_bytes()
                if sha(final) != item['output_sha256'] or sha(original) != item['source_sha256']:
                    raise FontError('Final/source script SHA-256 differs from build ledger')
                before, after = font_model(original, side), font_model(final, side)
                ledger = stage['font_ledgers'][name]
                if {slot['index'] for slot in item['slots']} != {r['index'] for r in references} or len(item['slots']) != len(references):
                    raise FontError('Build slot ledger and expanded sample references differ')
                settings = dict(FONT_SETTINGS[side], origin=list(FONT_SETTINGS[side]['origin']))
                if not ledger['single_source'] or ledger['fallback'] or ledger['settings'] != settings:
                    raise FontError('Font settings or single-source contract differs')
                if Path(ledger['source_file']).resolve() != DEFAULT_FONTS[side].resolve() or sha(DEFAULT_FONTS[side].read_bytes()) != ledger['source_sha256']:
                    raise FontError('Font source differs from ledger')
                source_by_side.setdefault(str(side), set()).add(ledger['source_sha256'])
                if before['count'] != ledger['original_count'] or after['count'] != before['count'] + ledger['added']:
                    raise FontError('Font count differs from ledger')
                if after['size'] != before['size'] + ledger['added'] * after['stride']:
                    raise FontError('Appended font byte budget differs')
                if set(ledger['zero_based_index'].values()) != set(range(before['count'], after['count'])) or len(ledger['zero_based_index']) != ledger['added']:
                    raise FontError('The glyph ledger does not cover every appended cell exactly once')
                old_font = original[before['start']:before['start'] + before['size']]
                if final[after['start']:after['start'] + before['size']] != old_font:
                    raise FontError('An original glyph byte changed')
                glyphs = []
                for char, index in ledger['zero_based_index'].items():
                    if not before['count'] <= index < after['count'] or index >= 1020:
                        raise FontError('Target index does not point into appended first-bank cells')
                    all_chars.add(char)
                    expected = render_character(char, side)
                    actual = final[after['start'] + index * after['stride']:after['start'] + (index + 1) * after['stride']]
                    if len(actual) != side * side // 4 or sha(actual) != ledger['glyph_sha256'][char] or actual != expected:
                        raise FontError('Final glyph does not match the source font and ledger')
                    if pack_glyph(glyph_image(actual, side)) != actual:
                        raise FontError('Final glyph 2bpp roundtrip differs')
                    glyphs.append(dict(character=char, zero_based_index=index, bytes=len(actual), sha256=sha(actual)))
                gcx, refs = GcxResources(final), []
                for reference in references:
                    tokens = tokenize(gcx.resource(reference['index']))['tokens']
                    if reference['mode'].startswith('first_line_only'):
                        last = next(i for i, t in enumerate(tokens) if t['raw_hex'] == '0a')
                        tokens = tokens[:last + 1]
                    expected_chars = [c for c in reference['replacement_text'] if ord(c) > 127 and c not in BUTTONS]
                    expected_indices = [ledger['zero_based_index'][c] for c in expected_chars]
                    actual_indices = [t['local_glyph_index'] for t in tokens if 'local_glyph_index' in t]
                    if actual_indices != expected_indices or any(i < before['count'] for i in actual_indices):
                        raise FontError('A target Chinese character uses the wrong or original glyph')
                    local_ref_count += len(actual_indices)
                    refs.append(dict(resource_index=reference['index'], logical_stage=reference['logical_stage'],
                                     logical_index=reference['logical_index'],
                                     target_chinese_references=len(actual_indices), all_target_glyphs_appended=True,
                                     original_same_form_glyph_references=0, ruby_body_included=True,
                                     scope='translated first line' if reference['mode'].startswith('first_line_only') else 'whole translated text including renderer tag bodies'))
                original_total += before['count']
                added_total += len(glyphs)
                files.append(dict(stage=stage_name, file=name, side=side, source_font_sha256=ledger['source_sha256'],
                                  settings=ledger['settings'], original_glyph_count=before['count'], original_font_bytes_sha256=sha(old_font),
                                  all_original_glyph_bytes_unchanged=True, added_glyph_count=len(glyphs), glyphs=glyphs,
                                  target_references=refs, all_appended_bytes_match_single_source=True, no_fallback=True))
    finally:
        iso.close()
    if any(len(values) != 1 for values in source_by_side.values()):
        raise FontError('More than one source font used in a text class')
    summary = dict(logical_samples=build['logical_samples'], source_slots=source_slots,
                   physical_edited_slots=sum(len(f['target_references']) for f in files), unique_target_characters=len(all_chars),
                   scene_character_allocations_per_class=sum(s['font_ledgers']['scenerio.gcx']['added'] for s in build['stages']),
                   physical_appended_glyph_records=added_total, original_glyph_records_preserved=original_total,
                   target_chinese_glyph_references_checked=local_ref_count, files_checked=len(files),
                   expected_files=len(build['stages']) * 2, scanned_files=len(files), skipped_files=0, failed_files=0)
    report = dict(format='acd1-final-font-readback-v1', version=version, iso=str(iso_path), iso_sha256=expected_iso_sha256,
                  build_report_sha256=sha(build_path.read_bytes()), readback='pycdlib read from final ISO; ZAR/DAR parsed in memory',
                  summary=summary, single_source_per_class={s: next(iter(v)) for s, v in source_by_side.items()}, files=files,
                  result='passed', limitation='Offline final-ISO font and target-reference verification; runtime rendering and full-game font coverage are separate')
    with report_path.open('x', encoding='utf-8') as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['preview', 'inspect', 'verify', 'final-readback'])
    parser.add_argument('--side', type=int, choices=[24, 10])
    parser.add_argument('--text', help='Default: actual planned 16-sample Chinese character set')
    parser.add_argument('--input', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--version')
    parser.add_argument('--expected-sha')
    args = parser.parse_args()
    if args.command in ('preview', 'inspect') and args.side is None:
        parser.error('preview/inspect require --side')
    if args.command == 'final-readback':
        if args.version is None or args.expected_sha is None:
            parser.error('final-readback requires --version and --expected-sha')
        report = final_readback(args.version, args.expected_sha)
    elif args.command == 'verify':
        report = verify_sources()
    elif args.command == 'preview':
        if args.output is None:
            parser.error('preview requires --output')
        report = write_preview(args.text if args.text is not None else sample_character_set()[0], args.output, args.side)
    else:
        if args.input is None:
            parser.error('inspect requires --input')
        report = font_model(args.input.read_bytes(), args.side)
    print(json.dumps(report, ensure_ascii=False, indent=2))
