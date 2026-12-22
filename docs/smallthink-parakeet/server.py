"""Parakeet TDT 0.6B v3 — OpenAI-compatible /v1/audio/transcriptions endpoint.

Runs on smallthink (x86_64, CPU-only). Uses onnx-asr for ONNX inference.
The Pi's WhisperSTT client (src/voice_assistant/whisper_stt.py) works
unchanged — just point the base_url here.

Model: nvidia/parakeet-tdt-0.6b-v3 (multilingual, CC-BY-4.0)
Runtime: onnx-asr (istupakov/onnx-asr) with CPU ONNX backend

Deployment: docs/smallthink-parakeet/ (compose.yml + Dockerfile + this file)
"""
import io
import os
import tempfile

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import JSONResponse

app = FastAPI(title="Parakeet-STT", version="0.6b-v3")

_model = None

MODEL_NAME = "nemo-parakeet-tdt-0.6b-v3"


def _get_model():
    """Lazy-load the model on first request."""
    global _model
    if _model is None:
        import onnx_asr
        _model = onnx_asr.load_model(MODEL_NAME)
    return _model


@app.post("/v1/audio/transcriptions")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form(default=MODEL_NAME),
    language: str = Form(default="en"),
    prompt: str = Form(default=""),
    response_format: str = Form(default="json"),
    temperature: float = Form(default=0.0),
    hotwords: str = Form(default=""),
):
    """OpenAI-compatible transcription endpoint.

    Accepts the same form fields as speaches / OpenAI Whisper API.
    The `prompt` and `hotwords` fields are accepted but not used by
    Parakeet (it has no initial_prompt mechanism like whisper).
    """
    model_instance = _get_model()

    # Save uploaded audio to a temp file (onnx-asr accepts file paths)
    suffix = os.path.splitext(file.filename or ".wav")[1] or ".wav"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        content = await file.read()
        tmp.write(content)
        tmp_path = tmp.name

    try:
        text = model_instance.recognize(tmp_path)
    finally:
        os.unlink(tmp_path)

    if response_format == "text":
        return JSONResponse(content=text, media_type="text/plain")
    return {"text": text}


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": _model is not None}


@app.get("/v1/models")
def models():
    return {"data": [{"id": MODEL_NAME, "object": "model"}]}
