# Chotu-TTS CPU Contention Test — Pi 3B (2026-12-22)

Measured with daemon stopped, using `scripts/chotu-contention.py`.
Simulates concurrent CPU load from openwakeword + VAD during voice turns.

Pi 3B: 4x Cortex-A53 @ 1.2GHz. Load average at test start: ~0.5.

## Results

| Scenario | First-chunk mean | Total mean | vs idle (first) | vs idle (total) |
|---|---|---|---|---|
| Idle (0 cores busy) | **0.078s** | **0.350s** | baseline | baseline |
| +1 core (openwakeword) | 0.131s | 0.679s | +68% | +94% |
| +2 cores (wake + VAD) | 0.148s | 0.784s | +90% | +124% |
| +3 cores (worst case) | 0.150s | 0.843s | +92% | +141% |

## Key findings

1. **First-chunk latency degrades gracefully**: 0.078s → 0.150s (less than 2x)
   even with 3 of 4 cores saturated. Still 6x faster than Kokoro's 0.95s reference
   and 18x faster than piper's 2.75s.

2. **Biggest jump is 0→1 core** (openwakeword): +68% first-chunk. Additional
   cores have diminishing impact — ONNX Runtime handles thread contention well.

3. **Total synthesis time degrades more** (2.4x at worst case) but this matters
   less — the sentence pipeline means later sentences synthesize while earlier
   ones play.

4. **Real-world impact**: during a voice turn, openwakeword is paused (mic is
   busy with capture), so the realistic scenario is closer to +1 core (VAD only)
   or idle. First-chunk in practice: ~0.08-0.13s.

5. **smallthink remote is unaffected** by Pi CPU contention — it's a viable
   fallback when the Pi is under heavy load (e.g., during STT inference).

## Comparison with other engines (first-chunk, idle Pi)

| Engine | First-chunk | Notes |
|---|---|---|
| chotu-local (idle) | 0.078s | This test |
| chotu-local (+1 core) | 0.131s | Realistic wake-word scenario |
| chotu-local (+3 cores) | 0.150s | Worst case |
| chotu-remote (smallthink) | 0.21s | From A/B synth, includes HTTP |
| Kokoro (GPU, ref) | 0.95s | 2026-11-01 A/B |
| piper (Pi) | 2.75s | From A/B synth |
