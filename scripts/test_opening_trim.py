"""The stray 「呵」 before a sentence is dropped; real words never are."""
import array
import io
import math
import sys
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'voice'))
from opening_trim import lead_chars, trim_stray_openings

RATE = 32000


def tone(seconds, db):
    amp = 32768 * 10 ** (db / 20) * math.sqrt(2)
    return [int(max(-32767, min(32767, amp * math.sin(i * .05)))) or 1 for i in range(int(RATE * seconds))]


def quiet(seconds):
    return [1, -1] * int(RATE * seconds / 2)


def wav(values):
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE)
        w.writeframes(array.array('h', values).tobytes())
    return out.getvalue()


def seconds(data):
    with wave.open(io.BytesIO(data)) as w:
        return w.getnframes() / w.getframerate()


STRAY = quiet(.1) + tone(.32, -18) + quiet(.3) + tone(.3, -29) + quiet(.3)
SPEECH = tone(1.1, -14) + quiet(.5) + tone(1.4, -15)


class OpeningTrimTest(unittest.TestCase):
    def test_stray_sound_and_breath_are_removed_but_speech_is_whole(self):
        out = trim_stray_openings(wav(STRAY + SPEECH), ['水凉了，再去添一点吧。'])
        self.assertAlmostEqual(seconds(out), len(SPEECH) / RATE + .04, delta=.03)

    def test_clean_opening_is_untouched(self):
        data = wav(quiet(.1) + SPEECH)
        self.assertEqual(trim_stray_openings(data, ['水凉了，再去添一点吧。']), data)

    def test_written_short_opening_word_is_kept(self):
        data = wav(quiet(.1) + tone(.35, -14) + quiet(.4) + SPEECH)
        for text in ('嗯，我在听。', '呵，倒也有趣。', '累，就先歇着。', '是吗？我没有留意。'):
            self.assertEqual(trim_stray_openings(data, [text]), data, text)

    def test_long_first_clause_is_not_mistaken_for_a_stray_sound(self):
        data = wav(quiet(.1) + tone(.8, -15) + quiet(.4) + SPEECH)
        self.assertEqual(trim_stray_openings(data, ['我没见过你，说不准。']), data)

    def test_later_segment_is_trimmed_too(self):
        data = wav(quiet(.1) + SPEECH + [0] * int(RATE * .55) + STRAY + SPEECH)
        out = trim_stray_openings(data, ['我没见过你，说不准。', '水凉了，再去添一点吧。'])
        self.assertAlmostEqual(seconds(data) - seconds(out), len(STRAY) / RATE - .04, delta=.03)

    def test_bad_or_foreign_audio_is_returned_unchanged(self):
        self.assertEqual(trim_stray_openings(b'not a wav', ['水凉了。']), b'not a wav')
        self.assertEqual(lead_chars('「水凉了，再添。」'), 3)


if __name__ == '__main__':
    unittest.main()
