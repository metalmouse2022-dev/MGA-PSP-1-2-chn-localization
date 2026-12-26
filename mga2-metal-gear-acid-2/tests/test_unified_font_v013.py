import struct,sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from build_fontstyle_v013 import transform
from unified_font_v013 import FONT,unified_glyph,selected
from font_probe import gcx_font_model,local_code,glyph_image
from gcx_resources import GcxResources

def fixture(slots,count):
 raw=b''.join(slots);strings=20+len(slots)*4;font=strings+len(raw);proc=font+4+count*81
 offsets=[];n=0
 for s in slots:offsets.append(0x80000000|n);n+=len(s)
 pixels=b''.join(bytes([(i*17)%256])*81 for i in range(count))
 return struct.pack('<II5I',123,0xffffffff,proc,20,strings,font,0)+struct.pack('<'+'I'*len(slots),*offsets)+raw+struct.pack('<I',len(pixels))+pixels+b'PROC_END\0'

class UniformFontGuards(unittest.TestCase):
 def test_ascii_buttons_math_symbols_are_not_selected(self):
  self.assertTrue(all(selected(c) for c in '敌视觉听，。「」'))
  self.assertFalse(any(selected(c) for c in 'ABC012<>○△□×＋−・Γγ'))
 @unittest.skipUnless(FONT.exists(), "Requires user-supplied GNU Unifont 18.0.01 hex file")
 def test_native_pixels_are_centered_without_scaling(self):
  im=glyph_image(unified_glyph('国'),18)
  self.assertFalse(any(im.getpixel((x,y)) for x in range(18) for y in [0,17]))
  self.assertFalse(any(im.getpixel((x,y)) for x in [0,17] for y in range(18)))
 @unittest.skipUnless(FONT.exists(), "Requires user-supplied GNU Unifont 18.0.01 hex file")
 def test_append_only_keeps_native_and_untracked_consumers(self):
  raw=local_code(1)+b' ATK:20'+b'\0';b=fixture([raw,local_code(1)+b'\0'],1)
  out,l,p,r=transform(b,b,{'mapping':{'中':dict(index=1,code='8c01')}},[dict(index=0,translated_text='中 ATK:20')],'sample')
  self.assertEqual(GcxResources(out).resource(1),GcxResources(b).resource(1))
  self.assertEqual(gcx_font_model(out)['count'],2);self.assertEqual(l['mapping']['中']['index'],2)
  f=gcx_font_model(out);self.assertEqual(out[f['start']:f['start']+81],bytes(81))
  self.assertTrue(out.endswith(b'PROC_END\0'));self.assertIn(b' ATK:20',GcxResources(out).resource(0))
 @unittest.skipUnless(FONT.exists(), "Requires user-supplied GNU Unifont 18.0.01 hex file")
 def test_capacity_reuse_refuses_a_cell_with_any_untracked_consumer(self):
  # All3060 cells are occupied in the allocation model. The sole Chinese
  # addition is shared with an untranslated row, so it must remain immutable.
  raw=local_code(3060)+b'\0';b=fixture([raw,raw],3060);native=fixture([raw,raw],1)
  with self.assertRaisesRegex(AssertionError,'capacity exceeded'):
   transform(b,native,{'mapping':{'中':dict(index=3060,code=local_code(3060).hex())}},[dict(index=0,translated_text='中')],'init')
 @unittest.skipUnless(FONT.exists(), "Requires user-supplied GNU Unifont 18.0.01 hex file")
 def test_capacity_reuses_only_the_same_character_after_consumer_check(self):
  raw=local_code(3060)+b' ATK:20\0';b=fixture([raw],3060);native=fixture([raw],1)
  out,l,p,r=transform(b,native,{'mapping':{'中':dict(index=3060,code=local_code(3060).hex())}},[dict(index=0,translated_text='中 ATK:20')],'init')
  self.assertEqual(r['rewritten_prior_chinese_only_cells'],1)
  self.assertEqual(gcx_font_model(out)['count'],3060);self.assertEqual(GcxResources(out).resource(0),raw)
  f=gcx_font_model(out);self.assertEqual(out[f['start']+3059*81:f['start']+3060*81],unified_glyph('中'))
