import unittest

from helpers import parser

parse = parser.parse_voice_command


class TestParser(unittest.TestCase):
    def test_play_with_room(self):
        cmd = parse("play midnight drive in the kitchen")
        self.assertEqual(cmd.action, "play")
        self.assertEqual(cmd.title, "midnight drive")
        self.assertEqual(cmd.room, "kitchen")

    def test_play_no_room(self):
        cmd = parse("Alexa, play lofi beats")
        self.assertEqual((cmd.action, cmd.title, cmd.room), ("play", "lofi beats", None))

    def test_play_on_streaming_source(self):
        cmd = parse("play metallica on spotify in the bedroom")
        self.assertEqual(cmd.source, "spotify")
        self.assertEqual(cmd.title, "metallica")
        self.assertEqual(cmd.room, "bedroom")

    def test_transport_with_room(self):
        self.assertEqual(parse("pause in the kitchen").action, "pause")
        self.assertEqual(parse("pause in the kitchen").room, "kitchen")
        self.assertEqual(parse("volume up").action, "volume_up")
        self.assertEqual(parse("skip").action, "next")
        self.assertEqual(parse("stop").action, "stop")

    def test_announce(self):
        cmd = parse("announce dinner is ready in the living room")
        self.assertEqual(cmd.action, "announce")
        self.assertEqual(cmd.message, "dinner is ready")
        self.assertEqual(cmd.room, "living room")

    def test_unknown_and_empty(self):
        self.assertEqual(parse("what is the weather").action, "unknown")
        self.assertEqual(parse("").action, "unknown")


if __name__ == "__main__":
    unittest.main()
