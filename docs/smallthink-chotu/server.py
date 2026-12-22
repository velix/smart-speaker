"""Chotu-TTS v0.3 — OpenAI-compatible /v1/audio/speech endpoint.

Runs on smallthink (x86_64, CPU-only). The Pi's OpenAITTS client
(src/voice_assistant/openai_tts.py) works unchanged — just point the
base_url here.

API discovered by inspection (chotu-tts 0.3.1):
  OnnxBackend(model_path, vocab_path, sample_rate=24000)
  .stream(text, voice=<name>, voice_path=<path>) -> Iterable[np.ndarray float32]
  .synthesize(text, voice=<name>, voice_path=<path>) -> np.ndarray float32

Deployment: docs/smallthink-chotu/ (compose.yml + Dockerfile + this file)
"""
import io
import wave

import numpy as np
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

app = FastAPI(title="Chotu-TTS", version="0.3")

_backend = None

VOICES = [
    "af_heart", "af_bella", "am_fenrir", "am_michael",
    "am_adam", "bf_emma", "bm_lewis", "af_nicole",
]

SAMPLE_RATE = 24000


def _get_backend():
    """Lazy-load the model on first request (sub-1MB, loads in ms)."""
    global _backend
    if _backend is None:
        from chotu_tts import OnnxBackend, get_onnx_model_path, get_vocab_path
        model_path = get_onnx_model_path("int8_mm")
        vocab_path = get_vocab_path()
        _backend = OnnxBackend(model_path, vocab_path, sample_rate=SAMPLE_RATE)
    return _backend


def _float32_to_int16(audio: np.ndarray) -> bytes:
    """Convert float32 [-1, 1] audio to int16 PCM bytes."""
    clipped = np.clip(audio, -1.0, 1.0)
    return (clipped * 32767.0).astype(np.int16).tobytes()


class SpeechRequest(BaseModel):
    model: str = "chotu"
    voice: str = "af_bella"
    input: str
    response_format: str = "wav"


@app.post("/v1/audio/speech")
def speech(req: SpeechRequest):
    if req.voice not in VOICES:
        return {"error": f"unknown voice {req.voice!r}, choose from {VOICES}"}

    from chotu_tts import get_voice_path
    voice_path = str(get_voice_path(req.voice))
    backend = _get_backend()

    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        for chunk in backend.stream(req.input, voice=req.voice, voice_path=voice_path):
            w.writeframes(_float32_to_int16(chunk))
    buf.seek(0)
    return StreamingResponse(buf, media_type="audio/wav")


@app.get("/v1/audio/voices")
def voices():
    return {"voices": VOICES}


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": _backend is not None}
