import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from gcx_resources import GcxResources


def fixture(alias=False):
    return (struct.pack("<2I", 0x4342FE5F, 0xFFFFFFFF)
            + struct.pack("<5I", 40, 20, 28, 36, 0)
            + struct.pack("<2I", 0x80000000, 0x80000000 if alias else 0x80000004)
            + b"abc\0def\0" + bytes(8))


class ResourceGuards(unittest.TestCase):
    def test_last_slot_ends_at_font_boundary(self):
        gcx = GcxResources(fixture())
        self.assertEqual(gcx.resource(1), b"def\0")
        patched = gcx.rebuild([{"index": 1, "expected_hex": "64656600", "replacement_hex": "78797a00"}])
        self.assertEqual(GcxResources(patched).resource(1), b"xyz\0")
        self.assertEqual(patched[-8:], bytes(8))

    def test_nonzero_length_change_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "exact slot length"):
            GcxResources(fixture()).rebuild([{"index": 0, "expected_hex": "61626300", "replacement_hex": "6100"}])

    def test_stale_original_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "expected bytes"):
            GcxResources(fixture()).rebuild([{"index": 0, "expected_hex": "61626400", "replacement_hex": "61626300"}])

    def test_aliases_share_slot_and_conflicting_edits_are_rejected(self):
        gcx = GcxResources(fixture(alias=True))
        self.assertEqual(gcx.export()["resources"][0]["aliases"], [0, 1])
        with self.assertRaisesRegex(ValueError, "conflicting edit"):
            gcx.rebuild([
                {"index": 0, "expected_hex": "6162630064656600", "replacement_hex": "78797a0064656600"},
                {"index": 1, "expected_hex": "6162630064656600", "replacement_hex": "6162630078797a00"},
            ])

    def test_out_of_bounds_table_entry_is_rejected(self):
        bad = bytearray(fixture())
        struct.pack_into("<I", bad, 32, 0x80000009)
        with self.assertRaisesRegex(ValueError, "outside resource region"):
            GcxResources(bytes(bad))


if __name__ == "__main__":
    unittest.main()
