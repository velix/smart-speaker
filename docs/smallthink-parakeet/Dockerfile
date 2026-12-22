FROM python:3.11-slim

WORKDIR /app

# onnx-asr with CPU backend + hub support for HF model loading
# fastapi + uvicorn for the OpenAI-compatible endpoint
# soundfile for audio file handling in predownload
RUN pip install --no-cache-dir \
    "onnx-asr[cpu,hub]" \
    fastapi \
    "uvicorn[standard]" \
    python-multipart \
    soundfile \
    numpy

RUN useradd -m -u 1000 appuser
USER appuser

# Pre-download model files at build time — baked into the image.
# No HF Hub access needed at runtime.
COPY --chown=appuser:appuser predownload.py /tmp/predownload.py
RUN python /tmp/predownload.py && rm /tmp/predownload.py

COPY --chown=appuser:appuser server.py .

EXPOSE 8070

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8070"]
