FROM python:3.11-slim

WORKDIR /app

# chotu-tts with ONNX backend + FastAPI for the OpenAI-compatible endpoint.
# onnxruntime aarch64/x86_64 wheels are pulled automatically.
RUN pip install --no-cache-dir \
    "chotu-tts[onnx]>=0.3" \
    fastapi \
    "uvicorn[standard]"

COPY server.py .

# Run as non-root (uid 1000 = ubuntu/velix on the host, matches bind mounts)
RUN useradd -m -u 1000 appuser
USER appuser

EXPOSE 8881

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8881"]
