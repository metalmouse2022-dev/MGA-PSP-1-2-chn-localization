"""Read-only font budgets and conditional remapping plans for ULJM05001.

Never changes a game resource, accepted sample, renderer or font preset.
Second-bank plans remain provisional until the caller supplies runtime proof.
Old cells stay pinned unless a complete external-consumer proof is supplied.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

from acd1_codec import local_index, tokenize
from acd1_fonts import DEFAULT_FONTS, font_model, pack_glyph, glyph_image, read_cmap, sha
from acd1_gcx_resources import GcxResources

ROOT = Path(__file__).resolve().parents[1]
BUTTONS = set('○△□×')
COMMON_PUNCTUATION = '，。！？：；、…—·“”‘’「」『』（）《》〈〉【】〔〕［］｛｝％＋－＝／＼～'
FULL_PROFILES = {
    'large22_candidate': dict(side=24, px=22, weight=500, origin=(1, -2)),
    'small10_current': dict(side=10, px=10, weight=None, origin=(0, 0)),
}


class BudgetError(ValueError):
    pass


def write_new(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)


def encode_local_index(index: int, *, capacity: int = 1020) -> int:
    """Static inverse for the observed bank2/bank4 setters; no bank6 claim."""
    if capacity not in (1020, 2040) or not isinstance(index, int) or not 0 <= index < capacity:
        raise BudgetError('Expected a local index inside the explicit 1020/2040 budget')
    bank, within = divmod(index, 1020)
    page, low = divmod(within, 255)
    code = 0x8c01 + bank * 0x800 + page * 256 + low
    if local_index(code) != index:
        raise BudgetError('Static code inverse differs from the BOOT-based decoder')
    return code


def required_characters(texts: list[str]) -> str:
    for text in texts:
        if re.search(r'<(?:local|glyph|unknown|BYTE|control)[=:]', text):
            raise BudgetError('Resolve original unknown-token markers before allocating the target font')
    return ''.join(sorted({c for text in texts for c in text if ord(c) > 127 and c not in BUTTONS}))


def allocate(original_count: int, characters: str, retained_indices: set[int], *, capacity: int,
             consumer_proof_complete: bool = False, external_pinned: set[int] | None = None,
             bank4_runtime_verified: bool = False) -> dict:
    """Plan only. Reclamation requires a separately validated proof at the CLI."""
    if capacity not in (1020, 2040) or not 0 <= original_count <= capacity:
        raise BudgetError('Unsupported capacity or original font count')
    external_pinned = set(external_pinned or ())
    retained_indices = set(retained_indices)
    if any(not isinstance(i, int) or not 0 <= i < original_count for i in retained_indices | external_pinned):
        raise BudgetError('A retained/external index is outside the original font')
    pinned = retained_indices | external_pinned if consumer_proof_complete else set(range(original_count))
    chars = sorted(set(characters))
    free = [i for i in range(capacity) if i not in pinned]
    if len(chars) > len(free):
        raise BudgetError(f'Explicit glyph budget exceeded: {len(pinned)} pinned + {len(chars)} Chinese > {capacity}; no truncation/fallback')
    mapping = {c: dict(index=free[j], code_hex=encode_local_index(free[j], capacity=capacity).to_bytes(2, 'big').hex())
               for j, c in enumerate(chars)}
    final_count = max(original_count, max((v['index'] + 1 for v in mapping.values()), default=0))
    uses_second = any(v['index'] >= 1020 for v in mapping.values())
    return dict(original_count=original_count, target_characters=len(chars), capacity=capacity,
                consumer_proof_complete=consumer_proof_complete, pinned_old_indices=sorted(pinned),
                reclaimed_old_indices=sorted(i for i in range(original_count) if i not in pinned),
                mapping=mapping, final_count=final_count, used_second_bank=uses_second,
                runtime_ready=not uses_second or bank4_runtime_verified,
                runtime_gate=None if not uses_second or bank4_runtime_verified else 'bank4 large and small runtime boundary proof required',
                old_span_not_shrunk=True, fallback=False,
                policy='pin all original cells' if not consumer_proof_complete else 'pin remaining-resource and explicit external consumers')


def inspect_source() -> dict:
    scan_path = ROOT / 'reports/codec-token-scan.json'
    scan = json.loads(scan_path.read_text(encoding='utf-8'))
    if scan['expected_files'] != 86 or scan['scanned_files'] != 86 or scan['failed_resources'] or scan['skipped_files']:
        raise BudgetError('The source consumer scan is incomplete or failed')
    rows = []
    for source in scan['files']:
        if not source['source'].endswith('scenerio.gcx'):
            continue
        path = ROOT / source['source']
        if sha(path.read_bytes()) != source['source_sha256']:
            raise BudgetError('A source file differs from the existing token scan')
        count = source['font_count']
        used = set(map(int, source['local_references']))
        rows.append(dict(stage=path.parent.name, original_count=count, source_sha256=source['source_sha256'],
                         resource_slots=source['resources'], referenced_old_glyphs=len(used),
                         unreferenced_old_glyphs=None if count is None else sorted(set(range(count)) - used),
                         first_bank_append_budget=None if count is None else 1020 - count,
                         two_bank_append_budget_provisional=None if count is None else 2040 - count,
                         external_consumers_complete=False, default_policy='pin_all_old_cells'))
    fonts = [r for r in rows if r['original_count'] is not None]
    return dict(format='acd1-full-font-source-budget-v1', source_scan_sha256=sha(scan_path.read_bytes()),
                expected_stages=43, scanned_stages=len(rows), normal_font_pairs=len(fonts),
                zero_font_special_stages=[r['stage'] for r in rows if r['original_count'] is None],
                original_glyphs_per_class=sum(r['original_count'] for r in fonts),
                stages_with_unreferenced_old_cells=sum(bool(r['unreferenced_old_glyphs']) for r in fonts),
                source_resource_pool_scan_complete=True, all_external_consumers_complete=False,
                stages=rows, second_bank_status='static setters confirmed; runtime boundary proof pending',
                limitation='A resource-pool scan is not a proof that BOOT, procedure code or RLC contain no other consumers')


def common_gb2312() -> tuple[dict[str, str], str]:
    levels = {'level1': '', 'level2': ''}
    for high in range(0xb0, 0xf8):
        for low in range(0xa1, 0xff):
            try:
                char = bytes((high, low)).decode('gb2312')
            except UnicodeDecodeError:
                continue
            if '\u4e00' <= char <= '\u9fff':
                levels['level1' if high <= 0xd7 else 'level2'] += char
    return levels, ''.join(dict.fromkeys(''.join(levels.values()) + COMMON_PUNCTUATION))


def check_coverage(characters: str | None = None) -> dict:
    levels, common = common_gb2312()
    chars = ''.join(dict.fromkeys(characters if characters is not None else common))
    results = {}
    for name, settings in FULL_PROFILES.items():
        side = settings['side']
        path = DEFAULT_FONTS[side]
        cmap = read_cmap(path)
        font = ImageFont.truetype(str(path), settings['px'])
        if settings['weight'] is not None:
            font.set_variation_by_axes([settings['weight']])
        missing, clipped, blank, lost = [], [], [], []
        checked, packed_hashes = 0, {}
        for char in chars:
            if not cmap.get(ord(char)):
                missing.append(char)
                continue
            border = 16
            canvas = Image.new('L', (side + 2 * border, side + 2 * border))
            x, y = settings['origin']
            ImageDraw.Draw(canvas).text((border + x, border + y), char, font=font, fill=255)
            bounds = canvas.getbbox()
            if bounds is None and char not in ' \u3000':
                blank.append(char)
                continue
            if bounds and (bounds[0] < border or bounds[1] < border or bounds[2] > border + side or bounds[3] > border + side):
                clipped.append(dict(character=char, bounds=[bounds[0] - border, bounds[1] - border, bounds[2] - border, bounds[3] - border]))
                continue
            packed = pack_glyph(canvas.crop((border, border, border + side, border + side)))
            if not any(packed) and char not in ' \u3000':
                lost.append(char)
                continue
            if pack_glyph(glyph_image(packed, side)) != packed:
                raise BudgetError('Packed glyph roundtrip differs')
            checked += 1
            packed_hashes[char] = sha(packed)
        results[name] = dict(font_path=str(path), source_sha256=sha(path.read_bytes()), settings=settings,
                             requested=len(chars), checked=checked, missing=missing, clipped=clipped,
                             unexpected_blank=blank, quantized_away=lost, fallback=False,
                             glyph_hash_summary_sha256=sha(json.dumps(packed_hashes, ensure_ascii=False, sort_keys=True).encode('utf-8')),
                             passed=not (missing or clipped or blank or lost),
                             gb2312_level_missing={k: sum(c in chars and c not in packed_hashes for c in v) for k, v in levels.items()})
    return dict(format='acd1-full-font-coverage-v1', character_scope='explicit target set' if characters is not None else 'GB2312 6763 Han + 39 common Chinese punctuation',
                characters=len(chars), characters_sha256=sha(chars.encode('utf-8')), profiles=results,
                recommendation='Use one fixed 22px Noto profile for the entire large-Chinese class; keep Fusion10 only when the final target set is wholly covered',
                limitation='General repertoire coverage is a preflight; final translated Unicode and actual runtime layout require their own validation')


def retained_replacement_indices(original: bytes, replacement: dict) -> set[int]:
    """Keep old references in explicitly preserved suffixes/ranges of a slot."""
    tokens = tokenize(original)['tokens']
    ranges = list(replacement.get('preserved_source_ranges', []))
    mode = replacement.get('mode', 'whole_text')
    if mode.startswith('first_line_only'):
        newline = next((t for t in tokens if t['raw_hex'] == '0a'), None)
        if newline is None:
            raise BudgetError('A first-line-only source has no newline boundary')
        ranges.append((newline['offset'] + 1, len(original)))
    elif mode != 'whole_text':
        raise BudgetError('Unknown partial replacement mode; old consumers must be explicit')
    boundaries = {0, len(original)} | {t['offset'] for t in tokens} | {t['offset'] + len(bytes.fromhex(t['raw_hex'])) for t in tokens}
    for start, end in ranges:
        if start not in boundaries or end not in boundaries or not 0 <= start <= end <= len(original):
            raise BudgetError('A preserved source range splits a token or crosses the slot')
    return {t['local_glyph_index'] for t in tokens if 'local_glyph_index' in t and
            any(start <= t['offset'] < end for start, end in ranges)}


def plan_stage(spec: dict) -> dict:
    stage = spec['stage']
    if not re.fullmatch(r'[a-zA-Z0-9_]+', stage):
        raise BudgetError('Invalid source stage')
    inputs = {}
    for name, side, field in [('scenerio.gcx', 24, 'source_gcx_sha256'), ('localfont.fcx', 10, 'source_fcx_sha256')]:
        data = (ROOT / 'work/source/stage' / stage / name).read_bytes()
        if sha(data) != spec[field]:
            raise BudgetError('Source hash differs from the planning specification')
        inputs[name] = (data, GcxResources(data), font_model(data, side))
    _, gcx, model = inputs['scenerio.gcx']
    _, fcx, small = inputs['localfont.fcx']
    if gcx.table != fcx.table or gcx.plain != fcx.plain or model['count'] != small['count']:
        raise BudgetError('The paired source resources or font counts differ')
    replacements = {}
    for replacement in spec['translated_resources']:
        index = replacement['index']
        if index in replacements or gcx.resource(index).hex() != replacement['expected_hex']:
            raise BudgetError('Duplicate target index or unexpected source bytes')
        replacements[index] = replacement
    retained = set()
    for index in range(len(gcx.table)):
        if index not in replacements:
            retained.update(t['local_glyph_index'] for t in tokenize(gcx.resource(index))['tokens'] if 'local_glyph_index' in t)
        else:
            retained.update(retained_replacement_indices(gcx.resource(index), replacements[index]))
    proof = spec.get('consumer_proof', {})
    complete = proof.get('status') == 'verified_complete'
    if complete:
        if not proof.get('external_evidence_files'):
            raise BudgetError('Complete-consumer status requires explicit external evidence files')
        for evidence in proof['external_evidence_files']:
            path = Path(evidence['path'])
            if not path.is_absolute():
                path = ROOT / path
            if sha(path.read_bytes()) != evidence['sha256']:
                raise BudgetError('A consumer proof file hash differs')
        if proof.get('source_gcx_sha256') != spec['source_gcx_sha256'] or proof.get('source_fcx_sha256') != spec['source_fcx_sha256']:
            raise BudgetError('The complete-consumer proof is for another source')
    chars = required_characters([replacement['text'] for replacement in replacements.values()])
    allocation = allocate(model['count'], chars, retained, capacity=spec.get('capacity', 1020),
                          consumer_proof_complete=complete, external_pinned=set(proof.get('pinned_old_indices', [])),
                          bank4_runtime_verified=bool(spec.get('bank4_runtime_evidence')))
    if spec.get('bank4_runtime_evidence'):
        evidence = spec['bank4_runtime_evidence']
        if evidence.get('large_verified') is not True or evidence.get('small_verified') is not True:
            raise BudgetError('Bank4 evidence must explicitly verify both large and small rendering')
        path = Path(evidence['path'])
        if not path.is_absolute():
            path = ROOT / path
        if sha(path.read_bytes()) != evidence['sha256']:
            raise BudgetError('The bank4 runtime evidence hash differs')
    return dict(format='acd1-full-font-stage-plan-v1', stage=stage, translated_source_slots=len(replacements),
                retained_resource_old_indices=sorted(retained), allocation=allocation,
                source_gcx_sha256=spec['source_gcx_sha256'], source_fcx_sha256=spec['source_fcx_sha256'],
                consumer_proof_note='Completeness remains the responsibility of the explicitly named source-bound evidence',
                modified_game_files=False)


def selfcheck() -> dict:
    for index in range(2040):
        code = encode_local_index(index, capacity=2040)
        if not code & 255 or local_index(code) != index:
            raise BudgetError('Code inverse or low-byte constraint failed')
        for flags in (0, 0x2000, 0x4000, 0x6000):
            if local_index(code | flags) != index:
                raise BudgetError('Style bits change the local glyph identity')
    boundaries = {str(i): f'{encode_local_index(i, capacity=2040):04x}' for i in (0, 254, 255, 1019, 1020, 1274, 1275, 2039)}
    pinned = allocate(1000, '中文测试', set(), capacity=1020)
    if pinned['reclaimed_old_indices'] or min(v['index'] for v in pinned['mapping'].values()) != 1000:
        raise BudgetError('Default plan reclaimed an unproven old cell')
    compact = allocate(1000, '中文测试', {0, 2}, capacity=1020, consumer_proof_complete=True, external_pinned={4})
    if compact['pinned_old_indices'] != [0, 2, 4] or any(v['index'] in (0, 2, 4) for v in compact['mapping'].values()):
        raise BudgetError('Compact-plan pinning failed')
    provisional = allocate(1019, '中文', set(), capacity=2040)
    if provisional['runtime_ready'] or not provisional['used_second_bank']:
        raise BudgetError('Unverified bank4 was incorrectly marked runtime-ready')
    if retained_replacement_indices(bytes.fromhex('8c010a8c0200'), dict(mode='first_line_only')) != {1}:
        raise BudgetError('Partial replacement lost the retained original suffix glyph')
    rejected = []
    for label, action in [('overflow', lambda: allocate(1019, '中文', set(), capacity=1020)),
                          ('unknown-text', lambda: required_characters(['<local:5>'])),
                          ('unverified-bank6', lambda: encode_local_index(2040, capacity=2040))]:
        try:
            action()
        except BudgetError:
            rejected.append(label)
        else:
            raise BudgetError(f'Expected rejection did not occur: {label}')
    return dict(passed=True, static_indices_tested=2040, style_variants_per_index=4, boundaries=boundaries,
                pinning_and_conditional_reclamation=True, rejected=rejected,
                synthetic_allocation_cases_only=True, runtime_bank4_proven=False)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['inspect-source', 'coverage', 'plan', 'selfcheck'])
    parser.add_argument('--spec', type=Path)
    parser.add_argument('--text-file', type=Path, help='Exact Unicode target repertoire; no font fallback')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    if args.command == 'inspect-source':
        report = inspect_source()
    elif args.command == 'coverage':
        report = check_coverage(required_characters([args.text_file.read_text(encoding='utf-8')]) if args.text_file else None)
    elif args.command == 'plan':
        if args.spec is None:
            parser.error('plan requires --spec')
        report = plan_stage(json.loads(args.spec.read_text(encoding='utf-8')))
    else:
        report = selfcheck()
    write_new(args.report, report)
    print(json.dumps(dict(report=str(args.report), format=report.get('format', args.command),
                          passed=report.get('passed'), modified_game_files=False), ensure_ascii=False))


if __name__ == '__main__':
    main()
