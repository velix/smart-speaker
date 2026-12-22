# Chotu-TTS v0.3 deployment — dual: Pi (primary) + smallthink (remote)

Chotu-TTS v0.3 (KingNish/Chotu-TTS-v0.3) is a sub-1MB streaming neural TTS
that runs on CPU. Deployed 2026-12-22 as the replacement for Kokoro-FastAPI,
which no longer fits in GPU VRAM on gpu-machine (RTX 4070 12GB, ~337MB free —
`strata-inkling` holds 9.3GB).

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

- **Pi primary**: no network dependency, no VRAM issue, onnxruntime already installed
- **smallthink remote**: x86_64 is ~5-10x faster than Cortex-A53 for single-threaded
  inference. Useful as A/B comparison target and manual override when the Pi is
  under heavy load.
- **piper fallback**: proven, always works, zero dependencies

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
in-process via the `chotu-tts` Python API. No HTTP server needed. The model
auto-downloads from HugFace on first use.

config.yaml:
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

Minimal `server.py` (OpenAI-compatible `/v1/audio/speech`):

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

Or as a Docker container:

```dockerfile
FROM python:3.11-slim
WORKDIR /app
RUN pip install --no-cache-dir "chotu-tts[onnx]" fastapi uvicorn
COPY server.py .
CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8881"]
```

config.yaml (already wired):
```yaml
tts:
  openai:
    base_url: "http://smallthink:8881/v1"
    model: "chotu"
    voice: "af_bella"
    sample_rate: 24000
```

Switch to remote with: `tts.engine: "openai"`

---

## A/B test procedure

```bash
# On the Pi, from /opt/voice-assistant
uv run python scripts/tts-ab-test-chotu.py synth    # latency + WAVs
uv run python scripts/tts-ab-test-chotu.py play     # blind listening
uv run python scripts/tts-ab-test-chotu.py report   # vs Kokoro reference
```

The harness compares three engines:
- **A: piper** — local baseline (~1.7s first audio)
- **B: chotu-local** — in-process on Pi
- **C: chotu-remote** — HTTP on smallthink

## Known unknowns (to verify in A/B)

- **Voice quality vs Kokoro**: Kokoro was "clearly better than piper" in blind
  listening (2026-11-01). Chotu-TTS quality is untested. Primary A/B question.
- **Pi 3B actual RTF**: claimed 125x real-time is x86. Real aarch64 numbers
  on Cortex-A53 @ 1.2GHz need measurement. Estimate: 12-25x real-time.
- **Pi vs smallthink latency gap**: quantifies whether the network hop to
  smallthink is worth it when the Pi is under load.
- **CPU contention on Pi**: openwakeword + VAD + chotu synthesis sharing
  4 cores. Wake word is paused during playback, but VAD may still run.
- **Thermal throttling**: Pi 3B hits 60°C soft limit under sustained load.
