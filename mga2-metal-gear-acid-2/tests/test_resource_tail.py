import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tools'))
from text_codec import resource_text_layout,pad_resource_text

class OpaqueResourceTail(unittest.TestCase):
    def test_font_marker_is_not_padding(self):
        raw=b'abc\0FON'
        self.assertEqual(resource_text_layout(raw)['max_bytes'],4)
        self.assertEqual(pad_resource_text(raw,b'x\0'),b'x\0\0\0FON')
        with self.assertRaises(ValueError):pad_resource_text(raw,b'abcd\0')
    def test_two_byte_low_zero_is_not_terminator(self):
        raw=b'\x8c\x00x\0F'
        self.assertEqual(resource_text_layout(raw)['max_bytes'],4)
        self.assertEqual(pad_resource_text(raw,b'\x8c\x00\0'),b'\x8c\x00\0\0F')
    def test_all_zero_tail_can_hold_text(self):
        self.assertEqual(pad_resource_text(b'a\0\0\0',b'abc\0'),b'abc\0')

if __name__=='__main__':unittest.main()
