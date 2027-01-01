"""Remove the stray breath/「呵」 GPT-SoVITS sometimes voices before a sentence.

The model may utter a short sound that is not in the text, fall silent, and only
then read the sentence.  Only whole sounds separated from the sentence by a quiet
gap are dropped; speech itself is never cut into.  A sentence that really starts
with a short word and a pause (「嗯，我在听。」「累，就先歇着。」) is left alone.
"""
import io
import re
import wave

import array
import math
import sys

BLOCK = .01          # analysis step, seconds
ACTIVE_DB = -50.0    # louder than this counts as sound
MERGE_GAP = .12      # shorter quiet gaps belong to one sound
SHORT = .45          # three or more syllables never fit in this
SOFT_SHORT = .90     # a longer sound must also be clearly softer than the speech
SOFT_DROP = 12.0
MAX_TRIM = 2.0
KEEP = .04
MIN_LEAD_CHARS = 3
SEGMENT_SILENCE = .30   # digital zeros the engine inserts between segments

_PUNCT = re.compile(r'[，,。.！!？?…、：:；;—\s]')
_OPENERS = ' \t\r\n。.“”「」『』"\'《》（）()'


def lead_chars(text):
    """Characters before the first pause mark."""
    return len(_PUNCT.split(str(text or '').lstrip(_OPENERS), maxsplit=1)[0])


def _levels(samples, step):
    out = []
    for i in range(0, len(samples) - step + 1, step):
        block = samples[i:i + step]
        out.append(20 * math.log10(math.sqrt(sum(v * v for v in block) / step) / 32768 + 1e-6))
    return out


def _sounds(levels):
    """[(first block, end block)] of sounds, merging short gaps."""
    runs = []
    for i, db in enumerate(levels):
        if db <= ACTIVE_DB:
            continue
        if runs and (i - runs[-1][1]) * BLOCK < MERGE_GAP:
            runs[-1][1] = i + 1
        else:
            runs.append([i, i + 1])
    return runs


def stray_opening(samples, rate, text):
    """Samples to drop from the start of one spoken segment (0 = leave it alone)."""
    if lead_chars(text) < MIN_LEAD_CHARS:
        return 0
    step = max(1, round(rate * BLOCK))
    levels = _levels(samples, step)
    runs = _sounds(levels)
    if len(runs) < 2:
        return 0
    loud = sorted(levels)[int(len(levels) * .9)]
    cut = 0
    for k, (start, end) in enumerate(runs[:-1]):
        length = (end - start) * BLOCK
        soft = max(levels[start:end]) <= loud - SOFT_DROP
        if not (length <= SHORT or (soft and length <= SOFT_SHORT)):
            break
        following = runs[k + 1][0]
        if following * BLOCK > MAX_TRIM:
            return 0
        cut = max(0, following * step - round(rate * KEEP))
    return cut


def _segments(samples, rate):
    """Split on the long runs of digital zeros between engine segments."""
    need, pieces, begin, zero = round(rate * SEGMENT_SILENCE), [], 0, None
    for i, v in enumerate(samples):
        if v == 0:
            if zero is None:
                zero = i
            continue
        if zero is not None:
            if i - zero >= need and zero > begin:
                pieces.append((begin, i))
                begin = i
            zero = None
    pieces.append((begin, len(samples)))
    return pieces


def trim_stray_openings(data, segments):
    """Return the WAV without stray openings; any doubt returns it unchanged."""
    segments = [s for s in segments if str(s).strip()]
    try:
        with wave.open(io.BytesIO(data)) as w:
            params = w.getparams()
            if params.nchannels != 1 or params.sampwidth != 2 or params.comptype != 'NONE':
                return data
            samples = array.array('h', w.readframes(params.nframes))
    except (EOFError, OSError, ValueError, wave.Error):
        return data
    if sys.byteorder != 'little':
        samples.byteswap()
    pieces = _segments(samples, params.framerate)
    if len(pieces) != len(segments):
        # Not a clean one-to-one split: only the very start is certain.
        pieces, segments = [(0, len(samples))], segments[:1]
    if not segments:
        return data
    out, changed = array.array('h'), False
    for (begin, end), text in zip(pieces, segments):
        piece = samples[begin:end]
        cut = stray_opening(piece, params.framerate, text)
        changed = changed or cut > 0
        out.extend(piece[cut:])
    if not changed:
        return data
    if sys.byteorder != 'little':
        out.byteswap()
    target = io.BytesIO()
    with wave.open(target, 'wb') as w:
        w.setparams(params)
        w.writeframes(out.tobytes())
    return target.getvalue()
