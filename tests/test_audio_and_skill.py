import unittest
from types import SimpleNamespace

from helpers import audio, skill


def item(**kwargs):
    defaults = dict(extension=".mp3", duration=120, bitrate=48000, sample_rate=24000)
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


class TestSsmlRules(unittest.TestCase):
    def test_eligible_short_mp3(self):
        ok, _ = audio.ssml_eligibility(item())
        self.assertTrue(ok)

    def test_rejects_long_high_bitrate_wrong_format(self):
        self.assertFalse(audio.ssml_eligibility(item(duration=300))[0])
        self.assertFalse(audio.ssml_eligibility(item(bitrate=320000))[0])
        self.assertFalse(audio.ssml_eligibility(item(sample_rate=44100))[0])
        self.assertFalse(audio.ssml_eligibility(item(extension=".flac"))[0])
        self.assertFalse(audio.ssml_eligibility(item(duration=None))[0])

    def test_external_url_must_be_public_https(self):
        self.assertTrue(audio.validate_external_base_url("https://abc.ui.nabu.casa")[0])
        self.assertFalse(audio.validate_external_base_url("http://abc.example.com")[0])
        self.assertFalse(audio.validate_external_base_url("https://192.168.1.10:8123")[0])
        self.assertFalse(audio.validate_external_base_url("https://homeassistant.local:8123")[0])
        self.assertFalse(audio.validate_external_base_url(None)[0])

    def test_ssml_escapes_url(self):
        ssml = audio.build_ssml_audio('https://x.example/a.mp3?t=1&u="2"')
        self.assertIn("&amp;", ssml)
        self.assertIn("&quot;", ssml)


class TestSkillResponses(unittest.TestCase):
    def test_long_media_uses_audioplayer(self):
        response = skill.build_play_response({
            "title": "Long Song", "artist": "Band", "duration": 600,
            "ssml_eligible": False, "stream_url": "https://ha.example/stream/token/song.mp3",
            "queue": [],
        })
        directives = response["response"]["directives"]
        self.assertEqual(directives[0]["type"], "AudioPlayer.Play")
        self.assertEqual(
            directives[0]["audioItem"]["stream"]["url"],
            "https://ha.example/stream/token/song.mp3",
        )

    def test_short_media_uses_ssml(self):
        response = skill.build_play_response({
            "title": "Clip", "duration": 30, "ssml_eligible": True,
            "stream_url": "https://ha.example/stream/token/clip.mp3", "queue": [],
        })
        self.assertIn("<audio", response["response"]["outputSpeech"]["ssml"])

    def test_pause_intent_stops_audioplayer(self):
        event = {"request": {"type": "IntentRequest", "intent": {"name": "AMAZON.PauseIntent"}}}
        response = skill.lambda_handler(event)
        self.assertEqual(response["response"]["directives"][0]["type"], "AudioPlayer.Stop")


if __name__ == "__main__":
    unittest.main()
