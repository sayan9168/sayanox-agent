"""Local-first Voice input/output engine (Whisper STT + local TTS).

Automatically selects available offline backends without crashing when
optional audio/ML packages are absent:
- STT: faster-whisper -> openai-whisper -> whisper.cpp CLI
- TTS: pyttsx3 -> piper CLI -> termux-tts-speak -> espeak-ng / espeak
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, Optional

from loguru import logger


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


class VoiceEngine:
    def __init__(
        self,
        enabled: bool = True,
        stt_backend: str = "auto",
        stt_model: str = "base",
        language: str = "auto",
        tts_backend: str = "auto",
        tts_rate: int = 170,
        piper_model: str = "",
    ):
        self.enabled = enabled
        self.stt_backend = stt_backend.lower()
        self.stt_model = stt_model
        self.language = language
        self.tts_backend = tts_backend.lower()
        self.tts_rate = tts_rate
        self.piper_model = piper_model
        self._whisper_instance = None

    def detect_stt(self) -> Optional[str]:
        if not self.enabled or self.stt_backend == "disabled":
            return None
        if self.stt_backend != "auto":
            return self.stt_backend
        if _has_module("faster_whisper"):
            return "faster_whisper"
        if _has_module("whisper"):
            return "whisper"
        if shutil.which("whisper-cli") or shutil.which("whisper"):
            return "whisper_cpp"
        return None

    def detect_tts(self) -> Optional[str]:
        if not self.enabled or self.tts_backend == "disabled":
            return None
        if self.tts_backend != "auto":
            return self.tts_backend
        if shutil.which("termux-tts-speak"):
            return "termux"
        if _has_module("pyttsx3"):
            return "pyttsx3"
        if shutil.which("piper") and self.piper_model:
            return "piper"
        if shutil.which("espeak-ng"):
            return "espeak-ng"
        if shutil.which("espeak"):
            return "espeak"
        return None

    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "stt_backend": self.detect_stt(),
            "stt_model": self.stt_model,
            "tts_backend": self.detect_tts(),
            "language": self.language,
            "recorder_available": _has_module("sounddevice") and _has_module("numpy"),
        }

    def transcribe(self, audio_path: str | Path, language: Optional[str] = None) -> str:
        """Transcribe a local audio file to text using the best available offline STT backend."""
        path = Path(audio_path)
        if not path.exists():
            raise FileNotFoundError(f"Audio file not found: {path}")

        backend = self.detect_stt()
        if not backend:
            raise RuntimeError(
                "No local STT backend available. Install faster-whisper (pip install faster-whisper) "
                "or openai-whisper."
            )

        lang = None if (language or self.language) in ("auto", "", None) else (language or self.language)

        if backend == "faster_whisper":
            from faster_whisper import WhisperModel
            if self._whisper_instance is None:
                self._whisper_instance = WhisperModel(self.stt_model, compute_type="int8")
            segments, _ = self._whisper_instance.transcribe(str(path), language=lang)
            return " ".join(seg.text.strip() for seg in segments).strip()

        if backend == "whisper":
            import whisper
            if self._whisper_instance is None:
                self._whisper_instance = whisper.load_model(self.stt_model)
            result = self._whisper_instance.transcribe(str(path), language=lang)
            return str(result.get("text", "")).strip()

        if backend == "whisper_cpp":
            binary = shutil.which("whisper-cli") or shutil.which("whisper")
            if not binary:
                raise RuntimeError("whisper.cpp binary not found in PATH")
            cmd = [binary, "-f", str(path), "--no-timestamps"]
            if lang:
                cmd.extend(["-l", lang])
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120, check=False)
            if proc.returncode != 0:
                raise RuntimeError(f"whisper.cpp failed: {proc.stderr.strip()}")
            return proc.stdout.strip()

        raise RuntimeError(f"Unsupported STT backend: {backend}")

    def speak(self, text: str, output_path: Optional[str | Path] = None) -> Optional[Path]:
        """Speak text aloud or synthesize it to a WAV file using a local TTS backend."""
        if not text or not text.strip():
            return None

        backend = self.detect_tts()
        if not backend:
            raise RuntimeError(
                "No local TTS backend available. Install pyttsx3 (pip install pyttsx3), "
                "espeak-ng, piper, or Termux:API."
            )

        clean_text = text.strip()
        out = Path(output_path) if output_path else None

        if backend == "pyttsx3":
            import pyttsx3
            engine = pyttsx3.init()
            engine.setProperty("rate", self.tts_rate)
            if out is not None:
                out.parent.mkdir(parents=True, exist_ok=True)
                engine.save_to_file(clean_text, str(out))
                engine.runAndWait()
                return out
            engine.say(clean_text)
            engine.runAndWait()
            return None

        if backend == "termux":
            if out is not None:
                raise RuntimeError("termux-tts-speak plays live audio and does not support output_path.")
            subprocess.run(["termux-tts-speak", clean_text], check=True, timeout=60)
            return None

        if backend == "piper":
            if not self.piper_model:
                raise RuntimeError("piper_model path is required for piper backend.")
            target = out or Path(tempfile.mkstemp(suffix=".wav")[1])
            target.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                ["piper", "--model", self.piper_model, "--output_file", str(target)],
                input=clean_text,
                text=True,
                check=True,
                timeout=60,
            )
            return target

        if backend in ("espeak-ng", "espeak"):
            binary = shutil.which(backend) or shutil.which("espeak")
            if not binary:
                raise RuntimeError(f"{backend} binary not found.")
            cmd = [binary, "-s", str(self.tts_rate)]
            if self.language == "bn":
                cmd.extend(["-v", "bn"])
            if out is not None:
                out.parent.mkdir(parents=True, exist_ok=True)
                cmd.extend(["-w", str(out)])
            cmd.append(clean_text)
            subprocess.run(cmd, check=True, timeout=60)
            return out

        raise RuntimeError(f"Unsupported TTS backend: {backend}")

    def record_audio(self, seconds: float = 5.0, sample_rate: int = 16000) -> Path:
        """Record microphone input to a temporary WAV file (requires sounddevice + numpy)."""
        if not _has_module("sounddevice") or not _has_module("numpy"):
            raise RuntimeError("Microphone recording requires: pip install sounddevice numpy")
        import wave
        import numpy as np
        import sounddevice as sd

        logger.info(f"Recording for {seconds}s…")
        audio = sd.rec(int(seconds * sample_rate), samplerate=sample_rate, channels=1, dtype="int16")
        sd.wait()

        tmp = Path(tempfile.mkstemp(suffix=".wav")[1])
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(np.asarray(audio).tobytes())
        return tmp
