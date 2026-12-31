import tempfile
import unittest
from pathlib import Path

from helpers import tokens


class TestTokens(unittest.TestCase):
    SECRET = "test-secret"

    def test_sign_verify_round_trip(self):
        token = tokens.sign_path("rock/song.mp3", self.SECRET, ttl_seconds=3600, now=1000)
        self.assertEqual(tokens.verify_token(token, self.SECRET, now=2000), "rock/song.mp3")

    def test_expired_token_rejected(self):
        token = tokens.sign_path("song.mp3", self.SECRET, ttl_seconds=60, now=1000)
        with self.assertRaises(tokens.TokenError):
            tokens.verify_token(token, self.SECRET, now=2000)

    def test_tampered_token_rejected(self):
        token = tokens.sign_path("song.mp3", self.SECRET, ttl_seconds=3600, now=1000)
        body, _, sig = token.partition(".")
        forged = tokens.sign_path("other.mp3", "wrong-secret", ttl_seconds=3600, now=1000)
        with self.assertRaises(tokens.TokenError):
            tokens.verify_token(forged.split(".")[0] + "." + sig, self.SECRET, now=1000)
        with self.assertRaises(tokens.TokenError):
            tokens.verify_token(token, "wrong-secret", now=1000)
        with self.assertRaises(tokens.TokenError):
            tokens.verify_token("not-a-token", self.SECRET, now=1000)
        self.assertTrue(body)

    def test_path_traversal_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "ok.mp3").write_bytes(b"x")
            self.assertEqual(tokens.resolve_media_path(base, "ok.mp3"), (base / "ok.mp3").resolve())
            for evil in ("../secret.txt", "../../etc/passwd", "/etc/passwd", "a/../../b"):
                with self.assertRaises(tokens.TokenError, msg=evil):
                    tokens.resolve_media_path(base, evil)


if __name__ == "__main__":
    unittest.main()
