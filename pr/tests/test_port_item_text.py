"""port.stale_item_text: an item whose mod text is blank doesn't keep the PR's words about another item.

  pr/.venv/Scripts/python -m unittest discover -s pr/tests -p "test_port_item_text.py" -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
from port import stale_item_text as stale  # noqa: E402


class ItemText(unittest.TestCase):
    def test_another_item_in_the_slot(self):
        self.assertTrue(stale("Codpiece", "Marvel Shoes", "Miracle Shoes", "", ""))
        self.assertTrue(stale("Leo's Crest", "Goggles", "Silver Spectacles", "", 'Prevents "Dark"'))

    def test_the_same_item_without_its_effect(self):
        self.assertTrue(stale("Cat Hood", "Cat Hood", "Cat-Ear Hood", "", "Doubles GP won"))

    def test_only_the_price_changed(self):
        self.assertFalse(stale("Tent", "Tent", "Tent", "", "Recovers party's HP/MP to 100%", same=True))
        self.assertTrue(stale("Spoon", "Sky Render", "Sky Render", "", "", same=True))   # still another item

    def test_the_same_item_never_described(self):
        self.assertFalse(stale("Buckler", "Buckler", "Buckler", "", ""))
        self.assertFalse(stale("Mythril Vest", "Mithril Vest", "Mythril Vest", "", ""))   # the PR's own spelling
        self.assertFalse(stale("Mithril Mai?", "Mithril Mail", "Mythril Mail", "", ""))   # only marked by the mod

    def test_the_mods_own_text_stays(self):
        self.assertFalse(stale("Magic Cube", "Hyper Wrist", "Hyper Wrist", "MP+50%", ""))


if __name__ == "__main__":
    unittest.main()
