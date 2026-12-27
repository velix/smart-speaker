# Chotu-TTS v0.3 deployment — dual: Pi (primary) + smallthink (remote)

Chotu-TTS v0.3 (KingNish/Chotu-TTS-v0.3) is a sub-1MB streaming neural TTS that runs on CPU. It was deployed 2026-12-22 as the replacement for Kokoro-FastAPI, which no longer fits in GPU VRAM on gpu-machine. The GPU on gpu-machine is an RTX 4070 12GB with ~337MB free. `strata-inkling` holds 9.3GB.

**Status: wiring complete, pending on-device A/B.**

## Deployment topology

```
┌─────────────────┐     ┌──────────────────┐
│   Pi 3B (Pi)    │     │  smallthink      │
│  aarch64, 4-core │     │  x86_64, 4-core  │
│  ~1GB RAM       │     │  14GB RAM        │
│                 │     │  Ubuntu 26.04    │
│  chotu-local    │     │  chotu-remote    │
│  (in-process)   │     │  (HTTP :8881)    │
│  PRIMARY        │     │  A/B + override  │
└─────────────────┘     └──────────────────┘
         │                       │
         └─────── tts.fallback ──┘
              (piper, local)
```

| Engine | Location | Transport | Role |
|---|---|---|---|
| `chotu` | Pi (in-process) | none | **Primary** — no network dependency |
| `openai` | smallthink:8881 | HTTP | A/B comparison, manual override |
| `piper` | Pi (in-process) | none | Fallback — always works |

## Why dual deployment

- **Pi primary**: the Pi has no network dependency, no VRAM issue, and onnxruntime is already installed.
- **smallthink remote**: x86_64 is ~5-10x faster than Cortex-A53 for single-threaded inference. It serves as an A/B comparison target and a manual override when the Pi is under heavy load.
- **piper fallback**: it is proven, always works, and has zero dependencies.

## Model facts

- **Parameters**: 792,489 (<1MB)
- **Architecture**: predictor + ConvNeXt source-filter vocoder (hybrid DSP)
- **Backend**: ONNX (CPU), PyTorch (experimental), WASM (browser)
- **Claimed speed**: ~125x real-time, ~5ms TTFA (x86)
- **Pi 3B estimate**: ~12-25x real-time (Cortex-A53 ~5-10x slower than x86)
- **Sample rate**: 24kHz
- **Voices**: `af_heart`, `af_bella` (default), `am_fenrir`, `am_michael`,
  `am_adam`, `bf_emma`, `bm_lewis`, `af_nicole`
- **License**: Apache 2.0
- **Python package**: `chotu-tts` (PyPI)

---

## Deploy on the Pi (primary, in-process)

```bash
# On the Pi, from /opt/voice-assistant
uv add "chotu-tts[onnx]"
# or: uv pip install "chotu-tts[onnx]"
```

The `ChotuTTSEngine` class (`src/voice_assistant/chotu_tts.py`) loads the model
in-process via the `chotu-tts` Python API. No HTTP server is needed. The model
auto-downloads from HugFace on first use.

config.yaml is set as follows:

```yaml
tts:
  engine: "chotu"
  fallback: "piper"
  chotu:
    voice: "af_bella"
    model: "int8_mm"
```

---

## Deploy on smallthink (remote, HTTP)

```bash
# On smallthink
mkdir -p ~/stacks/chotu-tts && cd ~/stacks/chotu-tts
pip install "chotu-tts[onnx]" fastapi uvicorn
```

A minimal `server.py` implements the OpenAI-compatible `/v1/audio/speech` endpoint:

```python
import io
import wave
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from chotu_tts import ChotuTTS

app = FastAPI()
tts = ChotuTTS(backend="onnx")

class SpeechRequest(BaseModel):
    model: str = "chotu"
    voice: str = "af_bella"
    input: str
    response_format: str = "wav"

@app.post("/v1/audio/speech")
def speech(req: SpeechRequest):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        for chunk in tts.stream(req.input, voice=req.voice):
            w.writeframes(chunk)
    buf.seek(0)
    return StreamingResponse(buf, media_type="audio/wav")

@app.get("/v1/audio/voices")
def voices():
    return {"voices": ["af_heart", "af_bella", "am_fenrir", "am_michael",
                        "am_adam", "bf_emma", "bm_lewis", "af_nicole"]}
```

```bash
uvicorn server:app --host 0.0.0.0 --port 8881
```

The server can also run as a Docker container:

```dockerfile
FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir "chotu-tts[onnx]" fastapi uvicorn
COPY server.py .
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8881"]
```

config.yaml (already wired) is set as follows:

```yaml
tts:
  openai:
    base_url: "http://smallthink:8881/v1"
    model: "chotu"
    voice: "af_bella"
    sample_rate: 24000
```

The remote engine is selected with `tts.engine: "openai"`.

---

## A/B test procedure

```bash
# On the Pi, from /opt/voice-assistant
uv run python scripts/tts-ab-test-chotu.py synth    # latency + WAVs
uv run python scripts/tts-ab-test-chotu.py play     # blind listening
uv run python scripts/tts-ab-test-chotu.py report   # vs Kokoro reference
```

The harness compares three engines:

- **A: piper** is the local baseline (~1.7s first audio).
- **B: chotu-local** runs in-process on the Pi.
- **C: chotu-remote** runs over HTTP on smallthink.

## Known unknowns (status after the 2026-12-22 A/B)

- **Voice quality vs Kokoro**: still open. The listening test is marked PENDING in `tts-corpus/results-chotu-ab-20261222.md`. Kokoro was "clearly better than piper" in blind listening (2026-11-01).
- **Pi 3B actual RTF**: answered. RTF ~0.20 (~5x real-time) was measured on 2026-12-22. Results: `tts-corpus/results-chotu-ab-20261222.md`.
- **Pi vs smallthink latency gap**: answered. First chunk was 0.19 s local vs 0.21 s remote. The network hop adds ~0.02 s.
- **CPU contention on Pi**: answered. First chunk was 0.078 s idle vs 0.150 s with 3 of 4 cores busy. Results: `tts-corpus/results-chotu-contention-20261222.md`.
- **Thermal throttling**: still open. Sustained-load throttling was not measured.
