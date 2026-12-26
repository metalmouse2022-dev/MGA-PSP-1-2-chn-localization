"""Move referenced FCX glyphs into the observed safe first 1020-glyph segment.

No words or used glyph pixels change. Allocation is based on every FCX resource,
not just translated slots. Native and appended glyphs currently in use are fixed.
"""
import collections,copy,hashlib,struct
from font_probe import gcx_font_model,local_code
from gcx_resources import GcxResources
from text_codec import tokenize

LIMIT=1020
def sha(b):return hashlib.sha256(b).hexdigest()
def compact_fcx(data,ledger,original_count=524,original_map=None):
 g=GcxResources(data);f=gcx_font_model(data,True);assert f['stride']==25
 usage=collections.defaultdict(list);tokens={};all_chars=set()
 mapping={**ledger.get('reused_original_glyphs',{}),**ledger.get('mapping',{})}
 local={v['index']-1:c for c,v in mapping.items()}
 for i in range(len(g.table)):
  p=tokenize(g.resource(i),local);tokens[i]=p;all_chars.update(p['text'])
  for t in p['tokens']:
   j=t.get('local_glyph_index')
   if j is not None:
    assert 0<=j<f['count'],(i,j,'outside font');usage[j].append(i)
 used=set(usage);high=sorted(i for i in used if i>=LIMIT)
 assert len(used)<=LIMIT,'More than1020 distinct referenced FCX glyphs require another verified strategy'
 # Prefer unreferenced appended cells, then Japanese/native cells whose
 # Unicode reading does not occur in any current resource, then other free cells.
 native=original_map or {};free=[i for i in range(min(LIMIT,f['count'])) if i not in used]
 free.sort(key=lambda i:(0 if i>=original_count else 1 if native.get(str(i)) not in all_chars else 2,i))
 assert len(free)>=len(high),'No proven-free first-segment cells'
 remap=dict(zip(high,free));assert not set(remap.values())&used
 body=bytearray(data[f['start']:f['start']+f['size']]);moves=[]
 for old,new in remap.items():
  glyph=bytes(body[old*25:(old+1)*25]);before=bytes(body[new*25:(new+1)*25]);assert new not in usage
  body[new*25:(new+1)*25]=glyph
  moves.append(dict(old_index=old+1,new_index=new+1,old_code=local_code(old+1).hex(),new_code=local_code(new+1).hex(),glyph_sha256=sha(glyph),unused_cell_before_sha256=sha(before),unused_cell_original_reading=native.get(str(new)),unused_cell_original_index=new+1,consumers=sorted(set(usage[old]))))
 patches=[];token_count=0
 for i,p in tokens.items():
  old=g.resource(i);new=bytearray(old)
  for t in p['tokens']:
   index=t.get('local_glyph_index')
   if index in remap:
    assert len(bytes.fromhex(t['raw_hex']))==2
    code=int.from_bytes(local_code(remap[index]+1),'big')|(int(t['code'],16)&0x4000)
    new[t['offset']:t['offset']+2]=code.to_bytes(2,'big');token_count+=1
  if bytes(new)!=old:patches.append(dict(index=i,expected_hex=old.hex(),replacement_hex=bytes(new).hex()))
 updated=g.rebuild(patches);newcount=min(f['count'],LIMIT);removed=f['size']-newcount*25
 output=bytearray(updated[:f['start']])+body[:newcount*25]+updated[f['start']+f['size']:]
 struct.pack_into('<I',output,f['start']-4,newcount*25)
 struct.pack_into('<I',output,f['block'],f['proc']-removed)
 newledger=copy.deepcopy(ledger);dropped=[]
 for group in ['mapping','reused_original_glyphs']:
  for c,spec in list(newledger.get(group,{}).items()):
   idx=spec['index']-1
   if idx in remap:
    spec['index']=remap[idx]+1;spec['code']=local_code(remap[idx]+1).hex()
   elif idx in remap.values() or idx>=newcount:
    assert idx not in used;dropped.append(dict(char=c,index=spec['index'],reason='unused cell reassigned or unused trailing glyph removed'));del newledger[group][c]
 newledger.update(runtime_safe_limit=LIMIT,font_glyph_count=newcount,allocation='All2200 resources scanned; used originals fixed; unreferenced cells reused',v012_remaps=moves,v012_removed_unused_aliases=dropped)
 result=bytes(output);ng=GcxResources(result);nf=gcx_font_model(result,True)
 assert ng.table==g.table and ng.procs==g.procs
 assert result[nf['block']+nf['proc']:]==data[f['block']+f['proc']:]
 changed_indices={p['index'] for p in patches};checked=0
 for i,oldp in tokens.items():
  newp=tokenize(ng.resource(i));assert len(oldp['tokens'])==len(newp['tokens'])
  for a,b in zip(oldp['tokens'],newp['tokens']):
   oldidx=a.get('local_glyph_index');newidx=b.get('local_glyph_index')
   if oldidx is not None:
    assert newidx==remap.get(oldidx,oldidx) and newidx<LIMIT
    oldglyph=data[f['start']+oldidx*25:f['start']+(oldidx+1)*25];newglyph=result[nf['start']+newidx*25:nf['start']+(newidx+1)*25]
    assert oldglyph==newglyph;checked+=1
   else:assert a['raw_hex']==b['raw_hex']
  assert oldp['trailing_hex']==newp['trailing_hex']
  if i not in changed_indices:assert ng.resource(i)==g.resource(i)
 report=dict(resources_expected=len(g.table),resources_scanned=len(tokens),skipped=0,failed=0,referenced_unique_glyphs=len(used),affected_cross_segment_glyphs=len(high),proven_unused_first_segment_cells=len(free),unused_appended_cells=sum(i>=original_count for i in free),reassigned_cells=len(remap),changed_slots=len(patches),changed_glyph_tokens=token_count,used_glyph_bitmap_comparisons=checked,all_used_glyph_bitmaps_preserved=True,all_non_glyph_tokens_and_opaque_tails_preserved=True,original_font_count=f['count'],new_font_count=newcount,postfix_identical=True,moves=moves,unused_aliases_removed=dropped)
 return result,newledger,patches,report
