import unittest
from tools.text_codec import tokenize
# Existing tools use sibling imports when invoked from the project root.
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from make_sample import encode_text,tags_equal
class OpaqueSymbol(unittest.TestCase):
 def test_legacy_escape_roundtrip_is_not_a_literal_engine_tag(self):
  raw=b'PSP\x1f\x29 (PlayStation\x1f\x29Portable)\0'
  parsed=tokenize(raw)
  self.assertEqual(parsed['unknown_tokens'],0)
  self.assertEqual(parsed['text'],'PSP<BYTE=1f29> (PlayStation<BYTE=1f29>Portable)')
  encoded=encode_text(parsed['text'],{})+b'\0'
  self.assertEqual(encoded,raw)
  self.assertTrue(tags_equal(raw,encoded,True))
 def test_credit_red_component_is_frozen_color_not_ruby(self):
  raw=b'<R=0><G=168><B=236>CAST\0'
  self.assertEqual(encode_text(tokenize(raw)['text'],{})+b'\0',raw)
  self.assertTrue(tags_equal(raw,raw,True))
  self.assertFalse(tags_equal(raw,raw.replace(b'<R=0>',b'<R=1>'),True))
