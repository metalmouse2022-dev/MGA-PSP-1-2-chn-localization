# Adapted for ULJM05001 from hanhua-gongcheng/scripts/mgacid2/gcx_resources.py; 2026-11-06.
"""Bounded GCX/FCX resource inspection and byte-preserving patching.

Encoding, control-code parsing, relocation and glyph editing are intentionally
outside this module. Resource identifiers and all unknown bytes stay in place.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
from collections import Counter
from pathlib import Path


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def xor_resources(data: bytes, seed: int) -> bytes:
    if not seed:
        return data
    result = bytearray(data)
    for index in range(len(result)):
        seed = (seed * 0x7D2B89DD + 0xCF9) & 0xFFFFFFFF
        result[index] ^= (seed >> 15) & 0xFF
    return bytes(result)


class GcxResources:
    def __init__(self, data: bytes):
        self.original = data
        if len(data) < 28:
            raise ValueError("file too short for GCX header")
        self.timestamp = struct.unpack_from("<I", data, 0)[0]
        cursor = 4
        self.procs = []
        while True:
            if cursor + 4 > len(data):
                raise ValueError("unterminated procedure table")
            value = struct.unpack_from("<I", data, cursor)[0]
            cursor += 4
            if value == 0xFFFFFFFF:
                break
            self.procs.append(value)
        self.block_start = cursor
        if cursor + 20 > len(data):
            raise ValueError("truncated block header")
        self.proc_offset, self.table_offset, self.strings_offset, self.font_offset, self.seed = struct.unpack_from("<5I", data, cursor)
        block_size = len(data) - cursor
        if not (20 <= self.table_offset <= self.strings_offset <= self.font_offset <= block_size):
            raise ValueError("resource offsets are out of order or outside file")
        if (self.strings_offset - self.table_offset) % 4:
            raise ValueError("resource table has a partial entry")
        if self.proc_offset + 4 > block_size:
            raise ValueError("procedure offset outside file")
        count = (self.strings_offset - self.table_offset) // 4
        self.table = list(struct.unpack_from(f"<{count}I", data, cursor + self.table_offset))
        offsets = [item & 0xFFFFFF for item in self.table]
        self.resource_size = self.font_offset - self.strings_offset
        if any(offset > self.resource_size for offset in offsets):
            raise ValueError("resource entry outside resource region")
        if offsets != sorted(offsets):
            raise ValueError("nonmonotonic resource offsets: relocation layout unsupported")
        # Equal offsets are aliases. Both names describe the same complete slot.
        next_offsets = {}
        unique = sorted(set(offsets))
        for index, start in enumerate(unique):
            next_offsets[start] = unique[index + 1] if index + 1 < len(unique) else self.resource_size
        self.ranges = [(offset, next_offsets[offset]) for offset in offsets]
        self.absolute_start = self.block_start + self.strings_offset
        raw = data[self.absolute_start:self.block_start + self.font_offset]
        self.plain = xor_resources(raw, self.seed)

    def resource(self, index: int) -> bytes:
        if not 0 <= index < len(self.table):
            raise ValueError(f"invalid resource index {index}")
        start, end = self.ranges[index]
        return self.plain[start:end]

    def summary(self) -> dict:
        return {
            "sha256": sha256(self.original),
            "size": len(self.original),
            "timestamp": self.timestamp,
            "block_start": self.block_start,
            "procedure_count": len(self.procs),
            "proc_offset": self.proc_offset,
            "table_offset": self.table_offset,
            "strings_offset": self.strings_offset,
            "font_offset": self.font_offset,
            "seed": self.seed,
            "resource_count": len(self.table),
            "unique_slots": len(set(self.ranges)),
            "resource_bytes": len(self.plain),
            "flags": dict(Counter(f"{value >> 24:02x}" for value in self.table)),
        }

    def export(self) -> dict:
        aliases = {}
        for index, bounds in enumerate(self.ranges):
            aliases.setdefault(bounds, []).append(index)
        records = []
        for index, value in enumerate(self.table):
            start, end = self.ranges[index]
            records.append({
                "index": index,
                "flags": value >> 24,
                "relative_offset": start,
                "file_offset": self.absolute_start + start,
                "size": end - start,
                "aliases": aliases[(start, end)],
                "original_hex": self.resource(index).hex(),
            })
        return {"format": "mgacid1-gcx-raw-v1", "source": self.summary(), "resources": records}

    def rebuild(self, patches: list[dict] | None = None) -> bytes:
        plain = bytearray(self.plain)
        changed_ranges = {}
        for patch in patches or []:
            index = patch["index"]
            old = self.resource(index)
            expected = bytes.fromhex(patch["expected_hex"])
            replacement = bytes.fromhex(patch["replacement_hex"])
            if expected != old:
                raise ValueError(f"resource {index}: expected bytes do not match source")
            if len(replacement) != len(old):
                raise ValueError(f"resource {index}: exact slot length required ({len(old)} bytes)")
            bounds = self.ranges[index]
            if bounds in changed_ranges and changed_ranges[bounds] != replacement:
                raise ValueError(f"resource {index}: conflicting edit to aliased slot")
            changed_ranges[bounds] = replacement
            start, end = bounds
            plain[start:end] = replacement
        output = bytearray(self.original)
        output[self.absolute_start:self.block_start + self.font_offset] = xor_resources(bytes(plain), self.seed)
        return bytes(output)


def write_new(path: Path, data: bytes, source: Path) -> None:
    if path.resolve() == source.resolve():
        raise ValueError("source overwrite forbidden")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["inspect", "export", "roundtrip", "patch"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--patches", type=Path, help="JSON with source_sha256 and patches (index/expected_hex/replacement_hex)")
    args = parser.parse_args()
    gcx = GcxResources(args.source.read_bytes())
    if args.command == "inspect":
        print(json.dumps(gcx.summary(), ensure_ascii=False, indent=2))
        return
    if not args.output:
        parser.error("--output is required")
    if args.command == "export":
        write_new(args.output, (json.dumps(gcx.export(), ensure_ascii=False, indent=2) + "\n").encode("utf-8"), args.source)
        print(json.dumps({"output": str(args.output), "resource_count": len(gcx.table)}))
        return
    patches = []
    if args.command == "patch":
        if not args.patches:
            parser.error("--patches is required for patch")
        document = json.loads(args.patches.read_text(encoding="utf-8"))
        if document["source_sha256"] != sha256(gcx.original):
            raise ValueError("source SHA-256 mismatch")
        patches = document["patches"]
    result = gcx.rebuild(patches)
    if args.command == "roundtrip" and result != gcx.original:
        raise ValueError("roundtrip changed bytes")
    # Reparse the final bytes and verify every requested slot after encryption.
    parsed = GcxResources(result)
    for patch in patches:
        if parsed.resource(patch["index"]) != bytes.fromhex(patch["replacement_hex"]):
            raise ValueError("final resource readback mismatch")
    if parsed.original[:gcx.absolute_start] != gcx.original[:gcx.absolute_start] or parsed.original[gcx.block_start + gcx.font_offset:] != gcx.original[gcx.block_start + gcx.font_offset:]:
        raise ValueError("non-resource bytes changed")
    write_new(args.output, result, args.source)
    print(json.dumps({"output": str(args.output), "sha256": sha256(result), "identical": result == gcx.original, "patched_slots": len(patches), "resource_readback": True}))


if __name__ == "__main__":
    main()
