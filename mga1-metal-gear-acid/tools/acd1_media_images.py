"""Read-only native-size QAR/TXP image export for ULJM-05001.

The 43 actual source QARs and all 280 unique TXP headers were checked before
using the QAR/TXP layout also described by the MGA2 reference tools. This is
an exporter only: it does not modify the game, translate, or launch a runtime.
"""
from __future__ import annotations

import argparse
from collections import Counter
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import struct
import zlib

import numpy as np
from PIL import Image

from acd1_archives import FormatError, decode_zar, parse_dar


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = ROOT / "work/source/iso/PSP_GAME/USRDIR/stage"
DEFAULT_OUT = ROOT / "output/图片视频待判断_v001"


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def immutable_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != data:
            raise FormatError(f"Existing output differs; refusing overwrite: {path}")
    else:
        path.write_bytes(data)
    if sha256(path.read_bytes()) != sha256(data):
        raise FormatError(f"Output readback mismatch: {path}")


def safe_stem(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", Path(name).stem)


def qar_entries(data: bytes):
    if len(data) < 8:
        raise FormatError("QAR footer truncated")
    footer = struct.unpack_from("<I", data, len(data) - 4)[0]
    if not 0 <= footer <= len(data) - 8:
        raise FormatError("QAR footer outside archive")
    count, reserved = struct.unpack_from("<HH", data, footer)
    names = footer + 4 + count * 8
    if reserved != 0 or names >= len(data) - 4:
        raise FormatError("QAR directory header invalid")
    pos, offset = names, 0
    for index in range(count):
        name_hash, size = struct.unpack_from("<II", data, footer + 4 + index * 8)
        end = data.find(b"\0", pos, len(data) - 4)
        if end < 0:
            raise FormatError(f"QAR member {index}: unterminated name")
        try:
            name = data[pos:end].decode("ascii")
        except UnicodeDecodeError as exc:
            raise FormatError(f"QAR member {index}: non-ASCII name") from exc
        if not name or "/" in name or "\\" in name or offset + size > footer:
            raise FormatError(f"QAR member {index}: invalid name/payload bounds")
        yield dict(member_index=index, member=name, member_hash=f"{name_hash:08x}",
                   offset=offset, size=size, data=data[offset:offset + size])
        pos = end + 1
        offset = (offset + size + 127) & ~127
    if offset != footer or any(data[pos:len(data) - 4]):
        raise FormatError("QAR payload alignment or directory padding mismatch")


def txp_images(data: bytes):
    if len(data) < 32:
        raise FormatError("TXP header truncated")
    header = struct.unpack_from("<8I", data)
    flags, ident, count, table, count2, nexttable, reserved1, reserved2 = header
    if not (table >= 32 and count <= 4096 and table + count * 16 <= len(data)
            and count == count2 and table + count * 16 == nexttable):
        raise FormatError(f"Unsupported TXP header: {header}")
    for index in range(count):
        packed, fmt, pixel, palette = struct.unpack_from("<4I", data, table + index * 16)
        width, height = packed & 0xFFF, (packed >> 16) & 0xFFF
        if not (0 < width <= 4096 and 0 < height <= 4096):
            raise FormatError(f"TXP texture {index}: invalid dimensions")
        yield dict(texture_index=index, width=width, height=height,
                   packed_dimensions=f"{packed:08x}", format=fmt,
                   pixel_offset=pixel, palette_offset=palette)


@lru_cache(maxsize=512)
def unswizzle_addresses(width_bytes: int, height: int):
    if width_bytes % 16 or height % 8:
        raise FormatError(f"Unsupported PSP swizzle dimensions: {width_bytes} bytes x {height}")
    y, x = np.indices((height, width_bytes), dtype=np.int32)
    return (y // 8) * (width_bytes * 8) + (x // 16) * 128 + (y % 8) * 16 + x % 16


def decode_texture(data: bytes, info: dict) -> tuple[Image.Image, dict]:
    width, height, fmt, pixel, palette_at = (info[k] for k in
        ("width", "height", "format", "pixel_offset", "palette_offset"))
    if fmt not in (4, 5, 0x20004, 0x20005):
        raise FormatError(f"Unsupported TXP pixel format 0x{fmt:x}")
    bits = 4 if fmt & 0xFF == 4 else 8
    size = width * height * bits // 8
    if fmt & 0x20000:
        if pixel + 4 > len(data):
            raise FormatError("Compressed TXP length field out of bounds")
        length = struct.unpack_from("<I", data, pixel)[0]
        if pixel + 4 + length > len(data):
            raise FormatError("Compressed TXP stream out of bounds")
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(data[pixel + 4:pixel + 4 + length], size + 1)
        if (not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
                or len(pixels) != size):
            raise FormatError("TXP compressed stream EOF/length mismatch")
    else:
        if pixel + size > len(data):
            raise FormatError("TXP pixels out of bounds")
        pixels = data[pixel:pixel + size]
    colors = 16 if bits == 4 else 256
    if palette_at + colors * 4 > len(data):
        raise FormatError("TXP palette out of bounds")
    palette = np.frombuffer(data[palette_at:palette_at + colors * 4], dtype=np.uint8).reshape(colors, 4)
    addresses = unswizzle_addresses(width * bits // 8, height)
    linear = np.frombuffer(pixels, dtype=np.uint8)[addresses]
    # Production integrity check: the inverse must preserve every packed byte.
    packed = np.empty(size, dtype=np.uint8)
    packed[addresses] = linear
    if packed.tobytes() != pixels:
        raise FormatError("TXP inverse-swizzle byte mismatch")
    if bits == 4:
        indices = np.empty((height, width), dtype=np.uint8)
        indices[:, 0::2], indices[:, 1::2] = linear & 15, linear >> 4
    else:
        indices = linear
    image = Image.fromarray(palette[indices])
    return image, dict(bits_per_pixel=bits, compressed=bool(fmt & 0x20000),
                       decoded_bytes=size)


def walk_dar(data: bytes, chain: tuple[str, ...] = ()):
    if len(chain) > 8:
        raise FormatError("Nested DAR depth exceeds limit")
    for entry in parse_dar(data).entries:
        member_chain = chain + (entry.name,)
        yield member_chain, entry.data
        if entry.name.lower().endswith(".dar"):
            yield from walk_dar(entry.data, member_chain)


def save_png(path: Path, image: Image.Image) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    expected = image.convert("RGBA").tobytes()
    if path.exists():
        with Image.open(path) as check:
            if check.size != image.size or check.convert("RGBA").tobytes() != expected:
                raise FormatError(f"Existing PNG differs; refusing overwrite: {path}")
    else:
        image.save(path, format="PNG")
    with Image.open(path) as check:
        if check.size != image.size or check.convert("RGBA").tobytes() != expected:
            raise FormatError(f"PNG lossless RGBA readback mismatch: {path}")
    alpha_min, alpha_max = image.getchannel("A").getextrema()
    return dict(rgba_sha256=sha256(expected), png_sha256=sha256(path.read_bytes()),
                alpha_min=alpha_min, alpha_max=alpha_max)


def export(source: Path, out: Path) -> dict:
    if not out.resolve().is_relative_to(ROOT.resolve()):
        raise FormatError("Output must stay inside this project")
    source_files = sorted(source.glob("*/_zar"))
    if not source_files:
        raise FormatError(f"No stage ZAR sources found: {source}")
    qars, packs, failures = [], {}, []
    qar_files: dict[str, str] = {}
    for source_zar in source_files:
        source_ref = source_zar.relative_to(ROOT).as_posix()
        source_data = source_zar.read_bytes()
        for chain, qar_data in walk_dar(decode_zar(source_data)):
            if not chain[-1].lower().endswith(".qar"):
                continue
            digest = sha256(qar_data)
            if digest not in qar_files:
                path = Path("原始资源/QAR") / f"{source_zar.parent.name}__{safe_stem(chain[-1])}__{digest[:12]}.qar"
                immutable_write(out / path, qar_data)
                qar_files[digest] = path.as_posix()
            qar_source = dict(stage=source_zar.parent.name, source_zar=source_ref,
                              source_zar_sha256=sha256(source_data),
                              dar_member="::".join(chain), qar_sha256=digest,
                              raw_file=qar_files[digest], qar_size=len(qar_data))
            qars.append(dict(type="qar", **qar_source))
            try:
                for member in qar_entries(qar_data):
                    blob = member.pop("data")
                    member_sha = sha256(blob)
                    origin = dict(**qar_source, **member)
                    if not member["member"].lower().endswith(".txp"):
                        failures.append(dict(type="failure", reason="Unsupported non-TXP QAR member",
                                             sha256=member_sha, source=origin))
                        continue
                    if member_sha not in packs:
                        packs[member_sha] = dict(data=blob, name=member["member"], sources=[])
                    packs[member_sha]["sources"].append(origin)
            except Exception as exc:
                failures.append(dict(type="failure", reason=str(exc), source=qar_source))
    images, txp_rows = [], []
    formats: Counter = Counter()
    for digest, pack in sorted(packs.items(), key=lambda item: (item[1]["name"], item[0])):
        folder = Path("图片/贴图PNG") / f"{safe_stem(pack['name'])}__{digest[:12]}"
        image_count = 0
        try:
            for info in txp_images(pack["data"]):
                try:
                    image, extra = decode_texture(pack["data"], info)
                    dest = folder / f"{info['texture_index']:03d}_{info['width']}x{info['height']}.png"
                    hashes = save_png(out / dest, image)
                    images.append(dict(type="texture", file=dest.as_posix(), txp_name=pack["name"],
                                       txp_sha256=digest, sources=pack["sources"],
                                       **info, **extra, **hashes))
                    formats[f"0x{info['format']:x}"] += 1
                    image_count += 1
                except Exception as exc:
                    failures.append(dict(type="failure", reason=str(exc), txp_sha256=digest,
                                         txp_name=pack["name"], sources=pack["sources"], **info))
        except Exception as exc:
            failures.append(dict(type="failure", reason=str(exc), txp_sha256=digest,
                                 txp_name=pack["name"], sources=pack["sources"]))
        txp_rows.append(dict(type="txp", txp_sha256=digest, txp_name=pack["name"],
                             size=len(pack["data"]), texture_png_count=image_count,
                             sources=pack["sources"]))
    summary = dict(type="summary", schema="acd1-media-images-v1", source_stage_count=len(source_files),
                   qar_references=len(qars), unique_qar_files=len(qar_files),
                   txp_references=sum(len(pack["sources"]) for pack in packs.values()),
                   unique_txp=len(packs), texture_png=len(images),
                   texture_references=sum(len(row["sources"]) for row in images),
                   failures=len(failures), pixel_formats=dict(formats),
                   deduplication="Original TXP SHA-256; all per-stage QAR references retained",
                   image_policy="Native dimensions; exact RGBA including alpha; no glyph export",
                   integrity="ZAR EOF/size, DAR boundaries, QAR directory, TXP stream size, inverse swizzle, PNG RGBA readback")
    records = [summary, *qars, *txp_rows, *images, *failures]
    data = "".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n" for row in records).encode("utf-8")
    immutable_write(out / "资源图像索引.jsonl", data)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    print(json.dumps(export(args.source.resolve(), args.out.resolve()), ensure_ascii=False))


if __name__ == "__main__":
    main()
