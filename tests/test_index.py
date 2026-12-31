import tempfile
import unittest
from pathlib import Path

from helpers import index


class TestIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        (root / "rock").mkdir()
        (root / "rock" / "01 - Metallica - One.mp3").write_bytes(b"fake")
        (root / "rock" / "Midnight_Drive.flac").write_bytes(b"fake")
        (root / "lofi beats.m4a").write_bytes(b"fake")
        (root / "notes.txt").write_text("ignore me")
        (root / "workout.m3u").write_text(
            "#EXTM3U\nrock/Midnight_Drive.flac\nlofi beats.m4a\n/etc/passwd\nmissing.mp3\n"
        )
        self.idx = index.MediaIndex(root).scan()

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_finds_audio_only(self):
        self.assertEqual(len(self.idx.items), 3)
        titles = {item.title for item in self.idx.items}
        self.assertIn("Midnight Drive", titles)
        self.assertIn("lofi beats", titles)

    def test_artist_from_filename(self):
        item = self.idx.best_match("one")
        self.assertIsNotNone(item)

    def test_fuzzy_search(self):
        self.assertEqual(self.idx.best_match("midnight driv").title, "Midnight Drive")
        self.assertEqual(self.idx.best_match("lofi").title, "lofi beats")
        self.assertIsNone(self.idx.best_match("zyxwvutsrqponmlk"))

    def test_playlist_entries_inside_folder_only(self):
        playlist = self.idx.find_playlist("workout")
        self.assertIsNotNone(playlist)
        items = self.idx.playlist_items(playlist)
        self.assertEqual([i.title for i in items], ["Midnight Drive", "lofi beats"])

    def test_missing_folder_scans_empty(self):
        empty = index.MediaIndex("/nonexistent/path/xyz").scan()
        self.assertEqual(empty.items, [])


if __name__ == "__main__":
    unittest.main()
