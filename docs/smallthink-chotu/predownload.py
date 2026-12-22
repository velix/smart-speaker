#!/usr/bin/env python3
"""Pre-download all Chotu-TTS model files at Docker build time.

Runs inside the image build so model files are baked in.
No HF Hub access needed at runtime.
"""
from chotu_tts import get_onnx_model_path, get_vocab_path, get_voice_path

VOICES = [
    "af_heart", "af_bella", "am_fenrir", "am_michael",
    "am_adam", "bf_emma", "bm_lewis", "af_nicole",
]

print("Downloading ONNX model (int8_mm)...")
get_onnx_model_path("int8_mm")

print("Downloading vocab...")
get_vocab_path()

for v in VOICES:
    print(f"Downloading voice: {v}...")
    get_voice_path(v)

print("All model files pre-downloaded.")
