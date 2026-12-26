"""Export every extracted GCX/FCX and verify a byte-identical resource loop."""
from pathlib import Path
import argparse
import json

from gcx_resources import GcxResources


def save_identical_or_new(path: Path, text: str) -> None:
    if path.exists():
        if path.read_text(encoding="utf-8") != text:
            raise ValueError(f"existing output differs; choose a new output path: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(text)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("work/dar"))
    parser.add_argument("--output", type=Path, default=Path("work/text_raw"))
    parser.add_argument("--report", type=Path, default=Path("reports/gcx-export.json"))
    args = parser.parse_args()
    files = sorted(path for path in args.source.rglob("*") if path.suffix.lower() in (".gcx", ".fcx"))
    if not files:
        raise ValueError("no GCX/FCX inputs; refusing zero-input success")
    report = {"expected": len(files), "scanned": 0, "skipped": 0, "failed": [], "resource_count": 0, "roundtrip_identical": 0, "files": []}
    for path in files:
        try:
            source_bytes = path.read_bytes()
            gcx = GcxResources(source_bytes)
            if gcx.rebuild() != source_bytes:
                raise ValueError("roundtrip bytes differ")
            out = args.output / path.relative_to(args.source).with_suffix(path.suffix + ".json")
            save_identical_or_new(out, json.dumps(gcx.export(), ensure_ascii=False, indent=2) + "\n")
            report["scanned"] += 1
            report["resource_count"] += len(gcx.table)
            report["roundtrip_identical"] += 1
            report["files"].append({"source": str(path), "output": str(out), **gcx.summary()})
        except Exception as error:
            report["failed"].append({"source": str(path), "error": str(error)})
    save_identical_or_new(args.report, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({key: value for key, value in report.items() if key != "files"}, ensure_ascii=False, indent=2))
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
