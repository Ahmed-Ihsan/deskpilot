"""Small checks around the voice path: is there speech, which names may be spoken.

Given silence or noise, the transcription model does not return nothing: it repeats its own
instructions or invents a polite sentence. So recordings without speech never reach it.
"""

from __future__ import annotations

import io
import re
import wave

import numpy as np

_FRAME_S = 0.03
#: Quietest level that can be speech (int16 RMS, about -52 dBFS) ...
_MIN_LEVEL = 80.0
#: ... and how far it must rise above the recording's own background.
_ABOVE_NOISE = 3.0
_MIN_SPEECH_S = 0.15
_PAD_S = 0.2

_TOKEN = re.compile(r"\w[\w./:-]*\w")
_LATIN = re.compile(r"[A-Za-z]")
#: file names, identifiers, versions, acronyms, capitalized names
_NAME_LIKE = re.compile(r"[_\-.]|\d|^[A-Z]{2,}$|^[A-Z][a-z]+$|[a-z][A-Z]")


#: Labels that format_window_text adds; they are not on the screen.
_HEADINGS = re.compile(r"^(?:Application: |Window title: |Text:$)", re.MULTILINE)


def trim_to_speech(wav: bytes) -> bytes | None:
    """The recording without its silent ends, or None if nobody spoke.

    Audio that is not 16-bit PCM WAV is returned unchanged.
    """
    try:
        with wave.open(io.BytesIO(wav)) as reader:
            params = reader.getparams()
            samples = np.frombuffer(reader.readframes(params.nframes), dtype="<i2")
    except (wave.Error, EOFError, ValueError):
        return wav
    if params.sampwidth != 2 or params.nchannels != 1:
        return wav

    size = max(1, int(params.framerate * _FRAME_S))
    count = len(samples) // size
    if count == 0:
        return None
    frames = samples[: count * size].reshape(count, size).astype(np.float64)
    levels = np.sqrt((frames**2).mean(axis=1))
    loud = np.flatnonzero(levels > max(_MIN_LEVEL, _ABOVE_NOISE * float(np.percentile(levels, 10))))
    if len(loud) * _FRAME_S < _MIN_SPEECH_S:
        return None

    pad = int(_PAD_S * params.framerate)
    kept = samples[max(0, loud[0] * size - pad) : (loud[-1] + 1) * size + pad]
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setparams(params)
        writer.writeframes(kept.tobytes())
    return out.getvalue()


def is_prompt_echo(transcript: str, prompt: str) -> bool:
    """True when the model repeated its instructions instead of a transcript."""
    heard = " ".join(transcript.lower().split())
    return len(heard) > 20 and heard[:60] in " ".join(prompt.lower().split())


def screen_names(window_text: str, limit: int = 40) -> tuple[str, ...]:
    """Names on the screen the user may say, so "engine x" can be written "nginx"."""
    body = _HEADINGS.sub("", window_text.split("\nControls: ")[0])
    names = dict.fromkeys(
        token for token in _TOKEN.findall(body)
        if len(token) <= 40 and _LATIN.search(token) and _NAME_LIKE.search(token))
    return tuple(names)[:limit]
