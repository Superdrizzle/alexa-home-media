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

    def test_parallel_scan_matches_single_thread(self):
        single = index.MediaIndex(self.idx.media_folder).scan(max_workers=1)
        parallel = index.MediaIndex(self.idx.media_folder).scan(max_workers=4)
        self.assertEqual(
            [(i.relative_path, i.title, i.artist) for i in single.items],
            [(i.relative_path, i.title, i.artist) for i in parallel.items],
        )

    def test_cache_round_trip(self):
        cache = Path(self.tmp.name) / "cache" / "index.json"
        self.idx.save_cache(cache)
        loaded = index.MediaIndex(self.idx.media_folder)
        self.assertTrue(loaded.load_cache(cache))
        self.assertEqual(
            [(i.relative_path, i.title, i.artist) for i in loaded.items],
            [(i.relative_path, i.title, i.artist) for i in self.idx.items],
        )
        self.assertEqual(
            [p.relative_path for p in loaded.playlists],
            [p.relative_path for p in self.idx.playlists],
        )
        self.assertEqual(loaded.best_match("midnight driv").title, "Midnight Drive")

    def test_cache_rejected_for_different_folder(self):
        cache = Path(self.tmp.name) / "index.json"
        self.idx.save_cache(cache)
        other = index.MediaIndex("/some/other/folder")
        self.assertFalse(other.load_cache(cache))
        self.assertEqual(other.items, [])

    def test_cache_rejected_for_wrong_version_or_corrupt_file(self):
        cache = Path(self.tmp.name) / "index.json"
        data = self.idx.to_dict()
        data["version"] = self.idx.CACHE_VERSION + 1
        cache.write_text(__import__("json").dumps(data))
        other = index.MediaIndex(self.idx.media_folder)
        self.assertFalse(other.load_cache(cache))
        cache.write_text("{not json")
        self.assertFalse(other.load_cache(cache))


if __name__ == "__main__":
    unittest.main()
