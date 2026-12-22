FROM python:3.11-slim

WORKDIR /app

# chotu-tts with ONNX backend + FastAPI for the OpenAI-compatible endpoint.
RUN pip install --no-cache-dir \
    "chotu-tts[onnx]>=0.3" \
    fastapi \
    "uvicorn[standard]"

RUN useradd -m -u 1000 appuser
USER appuser

# Pre-download model files at build time — baked into the image.
# No HF Hub access needed at runtime. All 8 voices + int8_mm model + vocab.
COPY --chown=appuser:appuser predownload.py /tmp/predownload.py
RUN python /tmp/predownload.py && rm /tmp/predownload.py

COPY --chown=appuser:appuser server.py .

EXPOSE 8881

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8881"]
