"""In-memory capacity estimate of initial candidates; never emits game files.

This is explicitly NOT semantic acceptance or the reviewed-only ISO builder.
It estimates whether the current candidate vocabulary can fit existing files.
"""
import argparse,json
from pathlib import Path
from acd1_build_full import load_inputs,load_original_maps,plan_references,assemble_stage
from acd1_translation_contract import validate

root=Path(__file__).resolve().parents[1]

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--version',required=True)
 p.add_argument('--stages',nargs='+',default=['com','title','prologue','st00','st04','ending'])
 a=p.parse_args();report=root/f'reports/candidate-budget-{a.version}.json'
 if report.exists():raise ValueError('Existing estimate must not be replaced')
 rows,records,_,_,info=load_inputs(root/'translations/full-input-v003/input.jsonl')
 values={}
 for path in sorted((root/'translations/full-drafts-v003/drafts').glob('*.json')):
  d=json.loads(path.read_text(encoding='utf-8'));r=rows[d['unit_id']]
  assert d['contract_sha256']==r['contract_sha256'];validate(r,d['zh_masked']);values[d['unit_id']]=d
 reviewed=set()
 for path in sorted((root/'translations/reviews-v003').glob('*.jsonl')):
  for d in map(json.loads,path.open(encoding='utf-8')):
   if d['status']=='reviewed':
    assert d['contract_sha256']==rows[d['unit_id']]['contract_sha256'];validate(rows[d['unit_id']],d['zh_masked'])
    values[d['unit_id']]=d;reviewed.add(d['unit_id'])
 maps,map_audit=load_original_maps(info,root/'work/translation-prep-v001/ocr/final-map-v002.json')
 plans,chars=plan_references(rows,values)
 source={c['stage']:c for c in json.loads((root/'reports/inventory-resources.json').read_text(encoding='utf-8'))['containers']}
 summaries=[]
 for stage in a.stages:
  try:
   packed,members,audit=assemble_stage(stage,plans[stage],chars[stage],source[stage],records,
    reuse_same_unicode=True,original_maps=maps[stage])
   summaries.append(dict(stage=stage,passed=True,target_characters=len(chars[stage]),
    packed_size=len(packed),capacity=source[stage]['contiguous_capacity'],
    fits=audit['fits_contiguous_capacity'],remaining=audit['remaining_capacity'],
    fonts=[{k:f[k] for k in ['name','original_glyphs','final_glyphs','appended_glyphs','reused_same_unicode']} for f in audit['files']]))
   del packed,members
  except (ValueError,KeyError,ImportError) as error:
   summaries.append(dict(stage=stage,passed=False,error_type=type(error).__name__,message=str(error)))
  print(json.dumps(summaries[-1],ensure_ascii=True),flush=True)
 result=dict(schema='acd1-in-memory-candidate-estimate-v1',input=info,candidate_units=len(values),reviewed_units=len(reviewed),
  missing_candidate_units=len(rows)-len(values),stages=summaries,semantic_approval=False,
  game_resources_written=False,ISO_generated=False,runtime_tested=False,
  limitation='Contains initial-only candidates; vocabulary/text and capacity may change during main-model semantic review. Does not satisfy production build gates.')
 with report.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)

if __name__=='__main__':main()
