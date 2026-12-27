#!/usr/bin/env python3
"""Latency test for the over-budget reply-compression path (Strata engine).

Run on the Pi. Uses the production modules and endpoints:

  A. Compression step alone — compress_reply() over fixed representative
     over-budget replies, N samples each. The only previous data point is
     the "~1-2s Strata per-request overhead" estimate in
     docs/openwebui-api-notes.md (2026-12-23, old Inkling-2-Mini SQ-10).
     A true old-vs-new A/B is impossible: the Inkling weights were deleted
     from gpu-machine when the backend default moved to Qwen4-35B-A3B.

  B. Simulated full turn, end-of-speech -> first audio chunk:
     corpus WAV -> Parakeet STT (smallthink) -> jarvis server_chat
     (OpenWebUI) -> compression when over budget -> Chotu TTS first chunk.
     Excludes wake-word/VAD capture and speaker playback. The LLM turn is
     stateless (no history), unlike the daemon's accumulating context.

Usage (on the Pi):
  uv run --no-sync python /tmp/agent-work/compress-latency-test.py \
      --config /opt/voice-assistant/config.yaml \
      --wav /tmp/agent-work/u07.wav --samples 5 --turns 3 \
      --out /tmp/agent-work/compress-results.json

Results are printed as JSON and written to --out. The test chat created in
OpenWebUI is deleted afterwards (best effort).
"""
import argparse
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path

# Must match the prompt in OllamaSTT.compress_reply (ollama_stt.py).
COMPRESS_PROMPT = ("Summarize this answer for a voice assistant. Keep all key facts, "
                   "names, and numbers. Aim for roughly half the original length. "
                   "Do not add any information that is not in the original. "
                   "No lists, no markdown, no bullet points. Answer:\n")

# Representative over-budget replies (> server.max_reply_words = 60).
SAMPLES = {
    "typical": (
        "Proxmox VE is an open-source server virtualization platform that combines "
        "the KVM hypervisor with LXC containers in one web interface. Clusters use "
        "Corosync for messaging and require quorum, so at least three nodes are "
        "needed for high availability. Backups go to the Proxmox Backup Server, "
        "which stores incremental, deduplicated copies. Storage can be ZFS, Ceph, "
        "or plain LVM, and live migration moves running virtual machines between "
        "nodes without downtime. Administration happens through the web interface "
        "on port 8006 or the REST API. Updates come from enterprise or community "
        "repositories; a subscription is optional but recommended for production. "
        "Most homelab users run a single node with local ZFS and scheduled "
        "backups to a separate machine."
    ),
    "long": (
        "Improving indoor air quality starts with ventilation, because most homes "
        "accumulate CO2, humidity, and volatile organic compounds faster than they "
        "leak out. Opening windows on opposite sides of the house for ten minutes "
        "creates a cross-draft that replaces stale air quickly, and doing this "
        "morning and evening is more effective than leaving one window tilted all "
        "day. Mechanical ventilation with heat recovery is the efficient long-term "
        "solution, especially in well-insulated homes. For particles, a HEPA air "
        "purifier sized to the room removes dust, pollen, and smoke; place it away "
        "from walls and run it continuously on low rather than occasionally on "
        "high. Houseplants are often recommended, but a realistic number of plants "
        "removes far too little CO2 to matter, so do not rely on them. Cooking "
        "produces fine particles and nitrogen dioxide, so use the extractor hood "
        "every time and vent it outdoors if possible. Humidity should stay between "
        "forty and sixty percent: below that, dust and viruses spread more easily, "
        "above it, mold and dust mites grow. A cheap CO2 monitor is the best single "
        "instrument, because it tells you when ventilation is actually needed. "
        "Finally, avoid burning candles and incense indoors, and let new furniture "
        "and paints off-gas in a ventilated room before sleeping in it."
    ),
}


def _raw_call(compress_cfg: dict, text: str) -> dict:
    """One untimed raw call to capture the server's usage/timings object."""
    import httpx
    headers = {}
    if compress_cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {compress_cfg['api_key']}"
    with httpx.Client(base_url=compress_cfg["base_url"].rstrip("/"),
                      headers=headers, timeout=120.0) as c:
        r = c.post("/chat/completions", json={
            "model": compress_cfg["model"], "stream": False, "max_tokens": 512,
            "messages": [{"role": "user", "content": COMPRESS_PROMPT + text}],
        })
        r.raise_for_status()
        j = r.json()
        return {"usage": j.get("usage"), "timings": j.get("timings")}


def part_a(cfg: dict, samples: int) -> dict:
    from voice_assistant.ollama_stt import OllamaSTT
    compress_cfg = cfg["stt"]["whisper"]["compress"]
    stt = OllamaSTT(compress_cfg)
    out = {"model": compress_cfg["model"], "samples": {}}
    for name, text in SAMPLES.items():
        times, out_words = [], []
        for _ in range(samples):
            t0 = time.perf_counter()
            reply = stt.compress_reply(text)
            times.append(time.perf_counter() - t0)
            out_words.append(len(reply.split()))
        out["samples"][name] = {
            "input_words": len(text.split()),
            "runs_s": [round(t, 3) for t in times],
            "mean_s": round(statistics.mean(times), 3),
            "min_s": round(min(times), 3),
            "max_s": round(max(times), 3),
            "output_words": out_words,
            "server": _raw_call(compress_cfg, text),
        }
    return out


def _chat_long_enough(client, text: str, max_words: int):
    """Return (reply, retries, synthetic). Ask for a long answer so the
    over-budget compression path triggers; the jarvis workspace prompt favors
    short voice replies, so insist once, then fall back to a fixed sample
    (flagged synthetic) so the compression path is still exercised."""
    prompts = [
        text + " Please answer in detail, at least 150 words.",
        text + " Explain in full detail, at least 200 words: causes, mechanisms, and practical steps.",
    ]
    for i, p in enumerate(prompts):
        reply = client.chat([{"role": "user", "content": p}])
        if not max_words or len(reply.split()) > max_words:
            return reply, i, False
    return SAMPLES["typical"], len(prompts), True


def part_b(cfg: dict, wav_path: str, turns: int, workdir: str) -> dict:
    from voice_assistant.assistant import clean_for_tts
    from voice_assistant.ollama_stt import OllamaSTT
    from voice_assistant.whisper_stt import WhisperSTT
    from voice_assistant.openwebui_client import OpenWebUIClient
    from voice_assistant.chotu_tts import ChotuTTSEngine
    from voice_assistant.audio_io import AudioIO

    rate = cfg["audio"]["rate"]
    convert = lambda pcm, r, ch: AudioIO._convert_pcm(pcm, r, ch, rate)
    stt = WhisperSTT(cfg["stt"]["whisper"])
    stt.compress_reply = OllamaSTT(cfg["stt"]["whisper"]["compress"]).compress_reply
    ow_cfg = dict(cfg["openwebui"])
    ow_cfg["chat_state_file"] = str(Path(workdir) / "compress-test-chat.json")
    client = OpenWebUIClient(ow_cfg)
    tts = ChotuTTSEngine(cfg["tts"]["chotu"], convert)
    for _ in tts.chunks("Ready."):
        pass                                   # prewarm, untimed
    max_words = cfg.get("server", {}).get("max_reply_words", 0)
    wav = Path(wav_path).read_bytes()

    out = {"max_reply_words": max_words, "wav": Path(wav_path).name, "turns": []}
    try:
        for i in range(turns):
            t0 = time.perf_counter()
            text = stt.transcribe(wav)
            t1 = time.perf_counter()
            reply, retries, synthetic = _chat_long_enough(client, text, max_words)
            t2 = time.perf_counter()
            words = len(reply.split())
            compressed = bool(max_words) and words > max_words
            if compressed:
                reply = stt.compress_reply(reply)
            t3 = time.perf_counter()
            spoken = clean_for_tts(reply)
            if not spoken:
                out["turns"].append({"turn": i + 1, "error": "empty TTS text"})
                continue
            gen = tts.chunks(spoken)
            next(gen)                           # first audio chunk
            t4 = time.perf_counter()
            for _ in gen:
                pass                           # drain: total synthesis
            t5 = time.perf_counter()
            out["turns"].append({
                "turn": i + 1,
                "transcript": text,
                "stt_s": round(t1 - t0, 3),
                "llm_s": round(t2 - t1, 3),
                "llm_retries": retries,
                "llm_reply_words": words,
                "llm_synthetic": synthetic,
                "compressed": compressed,
                "compress_s": round(t3 - t2, 3) if compressed else 0.0,
                "compressed_words": len(reply.split()),
                "tts_first_chunk_s": round(t4 - t3, 3),
                "tts_total_s": round(t5 - t3, 3),
                "e2e_first_audio_s": round(t4 - t0, 3),
            })
    finally:
        try:
            if client._chat_id:
                client.client.delete(f"/api/v1/chats/{client._chat_id}")
        except Exception as e:
            print(f"warning: test chat cleanup failed: {e}", file=sys.stderr)
        Path(ow_cfg["chat_state_file"]).unlink(missing_ok=True)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--wav", required=True, help="corpus WAV for the simulated turn")
    ap.add_argument("--samples", type=int, default=5, help="runs per Part A sample")
    ap.add_argument("--turns", type=int, default=3, help="simulated turns for Part B")
    ap.add_argument("--part", choices=["all", "a", "b"], default="all")
    ap.add_argument("--workdir", default="/tmp/agent-work")
    ap.add_argument("--out", help="write results JSON here")
    args = ap.parse_args()

    cfg_path = Path(args.config).resolve()
    src = cfg_path.parent / "src"
    if src.is_dir() and str(src) not in sys.path:
        sys.path.insert(0, str(src))
    from voice_assistant.assistant import load_config
    cfg = load_config(str(cfg_path))

    results = {"meta": {
        "date": datetime.now().isoformat(timespec="seconds"),
        "compress_model": cfg["stt"]["whisper"]["compress"]["model"],
        "max_reply_words": cfg.get("server", {}).get("max_reply_words", 0),
        "samples": args.samples, "turns": args.turns,
    }}
    if args.part in ("all", "a"):
        results["part_a_compression_step"] = part_a(cfg, args.samples)
    if args.part in ("all", "b"):
        results["part_b_simulated_turn"] = part_b(cfg, args.wav, args.turns, args.workdir)

    text = json.dumps(results, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n")


if __name__ == "__main__":
    main()
