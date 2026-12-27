# Compression-path latency — Strata engine Qwen4-35B-A3B (UD-Q4_K_XL)

Date: 2026-12-27
Harness: `scripts/compress-latency-test.py`, run on pi-speaker
Backend: Strata engine on gpu-machine:8090, model `qwen4-35b-a3b-ud-q4_k_xl`
Budget: `server.max_reply_words: 60`

## Context

The Strata backend model was switched to `qwen4-35b-a3b-ud-q4_k_xl` before this
test. The Pi config still pinned `inkling-2-mini-sq-10`. Every over-budget turn
failed compression with 404 `model_not_found` and fell back to the full reply.
The config was updated and `voice-assistant.service` was restarted before the
test. Compression worked again after the restart.

One earlier estimate existed: "~1-2s Strata per-request overhead"
(`docs/openwebui-api-notes.md`, 2026-12-23, old Inkling model). A real-turn
measurement on the Inkling model was also reported (see below). A true
old-vs-new A/B is impossible. The Inkling weights were deleted from gpu-machine
when the backend model was switched.

## Previous real-turn measurement (Inkling model)

Reported from a previous test on the Inkling model. The date and the reply word
count were not recorded.

| Stage | Latency |
|---|---|
| Capture | 7.1 s speech + VAD |
| STT (Parakeet) | ~1 s |
| LLM polling | ~6 s (much better than 38 s before) |
| Compression (Strata) | ~8 s |
| TTS first audio | 156 ms |
| Total | ~51 s |

The listed stages sum to ~22.3 s. The reported ~51 s total likely includes full
synthesis and playback of the long reply. Part B measured TTS totals of 15-26 s
for long replies. This explanation was not verified.

## Live turn (2026-12-27, 03:23 CET)

One real wake-word turn on pi-speaker with the bauhaus navigation question.
All tools ran. server_chat succeeded. Compression triggered. Timestamps were
taken from the daemon journal.

| Stage | Duration |
|---|---|
| Capture | 7.6 s speech (8.3 s phase) |
| STT (Parakeet) | 1.30 s |
| LLM (server_chat, tools ran) | 14.03 s (236-word reply) |
| Compression (Strata, Qwen4) | 3.58 s (236 to 138 words) |
| TTS first audio | 97 ms |
| End-of-speech to first audio | 19.01 s |
| Playback | 66.3 s |
| Total (wake to playback done) | 93.5 s |

Engine log line for the compression request: prompt 511 tokens in 786 ms
(650.1 tok/s), 201 generated in 2650 ms (75.8 tok/s), drafts accepted 123 of
151.

An earlier attempt at 03:18 failed before compression. The LLM provider
returned a streaming error after the tool calls. The daemon fell back to a
plain completion with a 58-word reply, which stayed under the budget.

## Part A — compression step alone

Five runs per sample. Fixed representative over-budget replies. Measured with
the production `compress_reply()` path.

| Sample | Input words | Mean | Min | Max | Output words |
|---|---|---|---|---|---|
| typical | 114 | 1.833 s | 1.557 s | 2.330 s | 91-111 |
| long | 208 | 3.005 s | 2.008 s | 4.878 s | 133-181 |

Server-side timings from one raw call per sample:

- Decode speed was 88-92 tok/s with speculative decoding. Draft acceptance was
  76-81% (95/125 and 106/131 draft tokens).
- Prompt eval is slow when uncached (6-15 ms/token). Prefix caching hit on
  repeated prompts (224/229 and 325/330 prompt tokens cached).

## Part B — simulated full turn

Corpus WAV `u07.wav` ("What can I do to have better air quality?"). Three
turns. Pipeline: Parakeet STT -> jarvis server_chat -> compression when over
budget -> Chotu TTS first chunk. Wake-word/VAD capture and playback are
excluded. The LLM turn was stateless (no history).

| Turn | STT | LLM | Reply words | Compress | Compressed words | TTS first chunk | E2E first audio |
|---|---|---|---|---|---|---|---|
| 1 | 0.858 s | 7.677 s | 552 | 3.843 s | 168 | 0.204 s | 12.583 s |
| 2 | 0.640 s | 12.551 s | 863 | 6.876 s | 285 | 0.091 s | 20.158 s |
| 3 | 0.643 s | 9.923 s | 809 | 7.812 s | 256 | 0.153 s | 18.531 s |

Caveats:

- The test prompt demanded at least 150 words. The LLM replies (552-863 words)
  are much longer than real turns. The E2E totals are inflated accordingly.
  The stage timings are the transferable numbers.
- The daemon kept running during the test. CPU contention on the Pi may have
  affected the TTS timings slightly.
- A web-search request failed with a 400 during Part B (OpenWebUI log,
  03:11 CET). It may have added a round trip to one LLM call.

## Comparison with previous data

| Basis | Latency |
|---|---|
| Old estimate, Inkling model (2026-12-23) | ~1-2 s per request |
| Reported real turn, Inkling model | Compression ~8 s (input size not recorded) |
| Live turn, Qwen4 (236-word reply) | Compression 3.58 s |
| New measurement, 114-word reply | 1.833 s mean (1.557-2.330 s) |
| New measurement, 208-word reply | 3.005 s mean (2.008-4.878 s) |
| New measurement, 552-863-word replies (Part B) | 3.843-7.812 s |
| gemma4 via Ollama native /api/chat (2026-11-02, retired) | 0.28-0.33 s stable |

The live Qwen4 turn compressed a 236-word reply in 3.58 s. The reported
Inkling turn spent ~8 s on compression for the same question. The reply sizes
are not confirmed equal, so a speedup is suggested but not proven. The gemma4
number came from a different engine and model. It was retired for VRAM
co-residency reasons.

A realistic over-budget turn was estimated at roughly 3.5-5 s from
end-of-speech to first audio (STT 0.4-0.9 s + LLM ~1 s + compression 1.8-3 s +
TTS first chunk 0.1-0.2 s). This estimate was not measured directly.

## Findings

1. Compression works again after the config fix. The 404 `model_not_found`
   fallback is gone.
2. A speedup from the model switch is suggested but not proven. The live Qwen4
   turn took 3.58 s for a 236-word reply. The reported Inkling turn took ~8 s
   for the same question. The reply sizes are not confirmed equal.
3. Compressed replies remain far over the 60-word budget (168-285 words from
   552-863-word inputs). The prompt asks for "roughly half the original
   length". The word budget is not enforced by compression as configured. This
   behavior predates the model switch (prompt changed in commit 1769e39).
   Tracking: KNOWLEDGE.md, "Open issues (as of 2026-12-27)", issue 1.
