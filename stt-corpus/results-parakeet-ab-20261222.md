# STT A/B — Parakeet TDT 0.6B v3 on smallthink CPU vs speakes GPU baseline

Date: 2026-12-22
Corpus: 8 utterances from `stt-corpus/` (real voice at the HAT)
Parakeet: onnx-asr 0.13.0, CPU (Ryzen 3 PRO 2200GE, 4 cores), smallthink:8070
Speakes baseline: faster-whisper large-v3-turbo int8 CUDA, gpu-machine (2026-12-06)

## Results

| File | Parakeet latency | Parakeet transcript | Notes |
|---|---|---|---|
| u01 | 0.34s | "Tell me a joke." | Correct |
| u02 | 0.41s | "What's the temperature outside?" | Correct |
| u03 | 0.46s | "How many lights are on?" | Correct |
| u04 | 0.35s | "Where are my glasses?" | Correct |
| u05 | 0.40s | "Do you think I'm funny?" | Correct |
| u06 | 0.42s | "All of my blants are dying." | "blants" vs "plants" — minor misrecognition |
| u07 | 0.53s | "What can I do to have better air quality?" | Correct |
| u08 | 0.31s | "What's the time?" | Correct |

**Parakeet mean: 0.40s** (range 0.31-0.53s)
**Speakes GPU baseline: 0.49s** (range 0.43-0.55s, 2026-12-06)

## Comparison

| Metric | Parakeet (smallthink CPU) | Speakes (gpu-machine CUDA) |
|---|---|---|
| Mean latency | **0.40s** | 0.49s |
| Accuracy | 7-8/8 | 8/8 |
| VRAM | 0 (CPU) | ~1.2-2.6GB |
| Host CPU | Ryzen 3 PRO 2200GE | — |
| Network | LAN (smallthink) | LAN (gpu-machine) |
| Model size | ~600MB ONNX | ~1.6GB CT2 |
| License | CC-BY-4.0 | MIT (speakes) / Apache (whisper) |

## Key findings

1. **Parakeet on CPU is faster than speakes on GPU** (0.40s vs 0.49s mean).
   The ONNX model runs on the Ryzen 3 PRO 2200GE.

2. **Zero VRAM** — the gpu-machine contention problem is sidestepped.
   All 12GB can be used by the Strata engine without STT competing.

3. **Accuracy is comparable** — 7-8/8 vs 8/8. The one miss ("blants" vs
   "plants") is a known hard word that gemma4 also missed ("blanths").

4. **Same API** — OpenAI-compatible `/v1/audio/transcriptions`. The existing
   `WhisperSTT` client works unchanged.

5. **Model included in the Docker image** — no HF dependency at runtime, same
   pattern as Chotu-TTS.

## Recommendation

**Production STT should be switched to Parakeet on smallthink.** The recommended
`config.yaml` change is shown below:

```yaml
stt:
  whisper:
    base_url: "http://smallthink:8070/v1"  # was: http://gpu-machine.local:8070/v1
    model: "nemo-parakeet-tdt-0.6b-v3"       # was: deepdml/faster-whisper-large-v3-turbo-ct2
```

The gpu-machine STT dependency is eliminated. The full 12GB of VRAM is
allocated to Strata.
