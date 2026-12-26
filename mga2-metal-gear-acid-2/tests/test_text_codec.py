import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from text_codec import decode_token, encode_local_glyph, encode_plain, read_token, tokenize


class TextCodecGuards(unittest.TestCase):
    def test_real_desert_eagle_name(self):
        source = bytes.fromhex("8227821683128228820483128210824b0a00")
        self.assertEqual(tokenize(source)["text"], "デザートイーグル\n")
        self.assertEqual(encode_plain("デザートイーグル\n") + b"\0", source)

    def test_token_low_newline_is_not_a_newline(self):
        parsed = tokenize(bytes.fromhex("810a00"))
        self.assertEqual(parsed["text"], "お")
        self.assertTrue(parsed["terminated"])
        self.assertEqual(len(parsed["tokens"]), 2)

    def test_token_low_zero_is_not_a_terminator(self):
        parsed = tokenize(bytes.fromhex("8d0000"), {255: "検"})
        self.assertEqual(parsed["text"], "検")
        self.assertEqual(parsed["tokens"][0]["raw_hex"], "8d00")
        self.assertEqual(parsed["tokens"][1]["offset"], 2)

    def test_style_flag_kept_separately(self):
        parsed = tokenize(bytes.fromhex("c20200"))
        self.assertEqual(parsed["text"], "ア")
        self.assertTrue(parsed["tokens"][0]["flag4000"])

    def test_local_glyph_page_and_segment_boundaries(self):
        for index, code in [(0, 0x8C01), (254, 0x8CFF), (255, 0x8D01), (1019, 0x8FFF), (1020, 0x9401), (2039, 0x97FF), (2040, 0x9C01)]:
            self.assertEqual(encode_local_glyph(index), code)
            self.assertEqual(decode_token(code, {index: "漢"}), "漢")

    def test_escaped_byte_token_and_truncation(self):
        self.assertEqual(read_token(b"\x1f\x01"), (0x8080, 2))
        with self.assertRaisesRegex(ValueError, "truncated"):
            read_token(b"\x81")

    def test_unmapped_character_fails(self):
        with self.assertRaisesRegex(ValueError, "no glyph mapping"):
            encode_plain("汉")


if __name__ == "__main__":
    unittest.main()
