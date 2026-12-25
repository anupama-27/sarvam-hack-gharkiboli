"""Audio conversion with a bundled ffmpeg (imageio-ffmpeg), so no system install is needed."""
import io
import subprocess
import tempfile
import wave
from pathlib import Path

import imageio_ffmpeg

RATE = 16000
GAP_SECONDS = 0.35


class AudioError(RuntimeError):
    pass


def _ffmpeg(data: bytes, *output_args: str) -> bytes:
    # Real files, not pipes: Safari's MP4 input needs seeking, and piped WAV output has no length.
    with tempfile.TemporaryDirectory() as folder:
        source, target = Path(folder, "in"), Path(folder, "out")
        source.write_bytes(data)
        command = [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
                   "-i", str(source), *output_args, str(target)]
        result = subprocess.run(command, capture_output=True, timeout=60)
        if result.returncode != 0 or not target.exists() or not target.stat().st_size:
            raise AudioError(result.stderr.decode(errors="ignore")[-300:] or "ffmpeg failed")
        return target.read_bytes()


def to_wav(data: bytes, trim: bool = False) -> bytes:
    """Any browser/WhatsApp/Sarvam audio -> 16 kHz mono 16-bit WAV, optionally without edge silence."""
    edges = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,areverse,"
             "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,areverse")
    return _ffmpeg(data, *(["-af", edges] if trim else []), "-ac", "1", "-ar", str(RATE), "-f", "wav")


def _frames(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes)) as reader:
        return reader.readframes(reader.getnframes())


def seconds(wav_bytes: bytes) -> float:
    with wave.open(io.BytesIO(wav_bytes)) as reader:
        return reader.getnframes() / reader.getframerate()


def join(*wavs: bytes) -> bytes:
    """Concatenate 16 kHz mono WAVs with a short pause between them."""
    gap = b"\x00\x00" * int(RATE * GAP_SECONDS)
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(RATE)
        writer.writeframes(gap.join(_frames(w) for w in wavs))
    return out.getvalue()


def to_mp3(wav_bytes: bytes) -> bytes:
    return _ffmpeg(wav_bytes, "-c:a", "libmp3lame", "-b:a", "64k", "-f", "mp3")


def to_ogg_opus(data: bytes) -> bytes:
    """WhatsApp voice notes must be OGG/Opus and at most 512 KB; 24 kbps mono fits ~2.5 minutes."""
    return _ffmpeg(data, "-ac", "1", "-ar", "48000", "-c:a", "libopus", "-b:a", "24k",
                   "-application", "voip", "-f", "ogg")
