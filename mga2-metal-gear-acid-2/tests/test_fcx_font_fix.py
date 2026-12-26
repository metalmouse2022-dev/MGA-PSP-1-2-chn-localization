import struct,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from fcx_font_fix import compact_fcx
from font_probe import gcx_font_model,local_code,append_glyphs
from gcx_resources import GcxResources
def fixture(indices,count=1021,aliases=False):
 slots=[local_code(i+1)+b'\0' for i in indices];raw=b''.join(slots);offsets=[];n=0
 for s in slots:offsets.append(0x80000000|n);n+=len(s)
 if aliases:offsets=[offsets[0],offsets[0]];raw=slots[0]
 strings=20+len(offsets)*4;font=strings+len(raw);proc=font+4+count*25
 header=struct.pack('<II',123,0xffffffff)+struct.pack('<5I',proc,20,strings,font,0)
 glyphs=b''.join(bytes([(i*31)%256,(i>>8)&255])+bytes(23) for i in range(count))
 return header+struct.pack('<'+'I'*len(offsets),*offsets)+raw+struct.pack('<I',len(glyphs))+glyphs+b'PROC_END\0'
class FcxAllocator(unittest.TestCase):
 def test_preserve_used_native_glyph_and_migrate_high_reference(self):
  b=fixture([0,1020]);ledger={'mapping':{'甲':{'index':1,'code':'8c01'},'乙':{'index':1021,'code':'9401'}}}
  out,l,patches,r=compact_fcx(b,ledger);f,g=gcx_font_model(out,True),GcxResources(out)
  self.assertEqual(g.resource(0),GcxResources(b).resource(0))
  self.assertLess(l['mapping']['乙']['index'],1021)
  self.assertEqual(f['count'],1020);self.assertTrue(out.endswith(b'PROC_END\0'))
  self.assertEqual(r['used_glyph_bitmap_comparisons'],2)
  self.assertEqual(r['affected_cross_segment_glyphs'],1)
 def test_refuse_when_every_first_segment_cell_is_live(self):
  with self.assertRaisesRegex(AssertionError,'More than1020'):
   compact_fcx(fixture(list(range(1021))),{'mapping':{}})
 def test_alias_slots_get_identical_changes(self):
  b=fixture([1020],aliases=True);out,_,patches,r=compact_fcx(b,{'mapping':{}});g=GcxResources(out)
  self.assertEqual(g.resource(0),g.resource(1));self.assertEqual(r['resources_scanned'],2)
 def test_future_small_font_append_cannot_silently_cross_boundary(self):
  with self.assertRaisesRegex(ValueError,'FCX small-font'):
   append_glyphs(fixture([0],count=1020),'中',small=True)
