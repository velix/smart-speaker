#!/usr/bin/env python3
"""Pre-download Parakeet model files at Docker build time.

Runs inside the image build so model files are baked in.
No HF Hub access needed at runtime.
"""
import onnx_asr

print("Downloading Parakeet TDT 0.6B v3 (ONNX)...")
model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3")

# Verify it loads and runs
print("Verifying model with a silent audio sample...")
import numpy as np
import soundfile as sf
import tempfile
import os

# Generate 1 second of silence at 16kHz
silence = np.zeros(16000, dtype=np.float32)
with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
    sf.write(f.name, silence, 16000)
    tmp_path = f.name

try:
    result = model.recognize(tmp_path)
    print(f"Model verified. Silence transcription: {result!r}")
finally:
    os.unlink(tmp_path)

print("All model files pre-downloaded.")
