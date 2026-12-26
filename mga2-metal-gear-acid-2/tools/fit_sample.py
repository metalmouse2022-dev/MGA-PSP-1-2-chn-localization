"""Fit sample ZARs to verified original ISO gaps, without moving any LBA."""
import argparse
import json
from pathlib import Path
import struct
import sys
import zlib
import pycdlib
from archives import decode_zar, sha256
from build_iso import inspect_growth_layout

ROOT=Path(__file__).resolve().parents[1]

def run(sample, zopfli_iterations=1):
    if zopfli_iterations < 1:
        raise ValueError('zopfli_iterations must be positive')
    inv=json.loads((ROOT/'reports/source_inventory.json').read_text(encoding='utf-8'))
    manifest=json.loads((sample/'iso_manifest.json').read_text(encoding='utf-8'))
    assert manifest['source_sha256']==inv['source_sha256']
    source=Path(inv['source'])
    iso=pycdlib.PyCdlib()
    iso.open(str(source))
    try:
        occupied,records=inspect_growth_layout(source,iso)
    finally:
        iso.close()
    originals={r['path']:r for r in inv['files']}
    report=dict(source_sha256=inv['source_sha256'],archives=[],passed=False,
                zopfli_iterations=zopfli_iterations)
    for path,value in manifest['replacements'].items():
        row=originals[path]
        start=row['lba']*2048
        boundary=min([o['start'] for o in occupied if o['start']>=start+row['size']]+[inv['source_size']])
        capacity=boundary-start
        data=(sample/value['path']).read_bytes()
        assert len(data)==value['new_size']
        codec='zlib level6'
        old_size=len(data)
        if len(data)>capacity:
            payload=decode_zar(data)
            header=struct.pack('<I',len(payload))
            data=header+zlib.compress(payload,9)
            codec='zlib level9'
            if len(data)>capacity:
                try:
                    import zopfli.zlib
                except ImportError:
                    vendor=ROOT/'tools/vendor/zopfli-0.4.3'
                    if vendor.is_dir():
                        sys.path.insert(0,str(vendor))
                    try:
                        import zopfli.zlib
                    except ImportError as exc:
                        raise RuntimeError(
                            'Optional dependency zopfli is required for high-density ISO gap fitting. '
                            'Install it with: pip install zopfli'
                        ) from exc
                data=header+zopfli.zlib.compress(payload,numiterations=zopfli_iterations)
                codec=f'zopfli 0.4.3; {zopfli_iterations} iterations'
            if len(data)>capacity:
                raise ValueError(f'{path}: cannot fit {len(data)} bytes into {capacity}')
            # Independent stdlib decoder proves the optimized stream consumes
            # exactly one zlib stream and preserves every uncompressed byte.
            decoder=zlib.decompressobj()
            decoded=decoder.decompress(data[4:])+decoder.flush()
            assert decoded==payload and decoder.eof and not decoder.unused_data and not decoder.unconsumed_tail
            assert decode_zar(data)==payload
            dest=sample/'zar-fitted'/Path(path).parent.name/'_zar'
            dest.parent.mkdir(parents=True,exist_ok=True)
            with dest.open('xb') as f:
                f.write(data)
            value.update(path=dest.relative_to(sample).as_posix(),new_size=len(data),max_size=len(data))
        report['archives'].append(dict(path=path,input_size=old_size,output_size=len(data),capacity=capacity,
                                       remaining=capacity-len(data),compressor=codec,sha256=sha256(data)))
    report['passed']=True
    report['summary']=dict(archives=len(report['archives']),optimized=sum(r['input_size']!=r['output_size'] for r in report['archives']),
                           all_fit=True,all_payloads_unchanged=True,no_lba_relocation=True)
    for name,value in [('iso_manifest_fitted.json',manifest),('compression_fit.json',report)]:
        with (sample/name).open('x',encoding='utf-8') as f:
            json.dump(value,f,ensure_ascii=False,indent=2)
            f.write('\n')
    print(json.dumps(report['summary'],ensure_ascii=False,indent=2))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--sample',type=Path,required=True)
    p.add_argument('--zopfli-iterations',type=int,default=1,
                   help='Maximum Zopfli search iterations when level 9 is insufficient (default: 1)')
    a=p.parse_args()
    run(a.sample.resolve(),a.zopfli_iterations)
