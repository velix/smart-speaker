#!/usr/bin/env python3
"""A/B harness for TTS engines — Chotu-TTS dual deployment (2026-12-22).

Context: Kokoro-FastAPI no longer fits in GPU VRAM (RTX 4070 12GB, only
~337MB free — strata-inkling holds 9.3GB). Chotu-TTS v0.3 is sub-1MB and
runs on CPU. Dual deployment:

  A = piper         (local on Pi, known baseline ~1.7s first audio)
  B = chotu-local   (in-process on Pi, primary engine)
  C = chotu-remote  (HTTP server on smallthink:8881, x86_64 4-core)

Previous Kokoro results (2026-11-01, KNOWLEDGE.md):
  first-chunk mean 0.95s, total 0.99s, voice af_heart, judged clearly
  better than piper in blind listening. RTF 0.021 on GPU.

Modes (run on the Pi, from /opt/voice-assistant):

  uv run python scripts/tts-ab-test-chotu.py synth
      Synthesize sample replies through all engines, save WAVs to
      tts-corpus/ + latency stats.

  uv run python scripts/tts-ab-test-chotu.py play
      Stop the daemon, play each sample through the speaker, restart.

  uv run python scripts/tts-ab-test-chotu.py report
      Print comparison table with historical Kokoro reference.
"""
import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CORPUS = Path(__file__).resolve().parent.parent / "tts-corpus"
SERVICE = "voice-assistant"

SAMPLE_REPLIES = [
    "Tomorrow looks sunny with a high near twenty degrees.",
    "Sure! What would you like to know?",
    "I have added milk and eggs to your shopping list.",
    "Your next meeting is at three thirty in the afternoon.",
    "The living room lights are now off.",
]

KOKORO_REFERENCE = {
    "first_chunk_mean_s": 0.95,
    "total_mean_s": 0.99,
    "rtf_gpu": 0.021,
    "voice": "af_heart",
    "verdict": "clearly better than piper (blind listening)",
}


def _wav(pcm: bytes) -> bytes:
    import io
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(pcm)
    return buf.getvalue()


def _engines():
    """Build engine dict from config. Returns {label: engine}."""
    from voice_assistant.assistant import load_config
    from voice_assistant.audio_io import AudioIO
    from voice_assistant.piper_engine import PiperEngine
    from voice_assistant.openai_tts import OpenAITTS
    from voice_assistant.chotu_tts import ChotuTTSEngine

    cfg = load_config(str(Path(__file__).resolve().parent.parent / "config.yaml"))
    convert = lambda p, r, c: AudioIO._convert_pcm(p, r, c, 16000)
    engines = {}
    tts_cfg = cfg.get("tts", {})

    # A: piper (local baseline)
    if tts_cfg.get("piper", {}).get("voice"):
        engines["A piper"] = PiperEngine(tts_cfg["piper"], convert)

    # B: chotu-local (in-process on Pi)
    if tts_cfg.get("chotu"):
        engines["B chotu-local"] = ChotuTTSEngine(tts_cfg["chotu"], convert)

    # C: chotu-remote (HTTP on smallthink)
    openai_cfg = tts_cfg.get("openai")
    if openai_cfg and openai_cfg.get("base_url"):
        import httpx
        try:
            r = httpx.get(f"{openai_cfg['base_url'].rstrip('/')}/audio/voices", timeout=3.0)
            if r.status_code == 200:
                engines["C chotu-remote"] = OpenAITTS(openai_cfg, convert)
            else:
                print(f"C chotu-remote: HTTP {r.status_code} — skipped")
        except Exception:
            print("C chotu-remote: unreachable — skipped (is smallthink up?)")

    return engines


def synth():
    engines = _engines()
    if not engines:
        sys.exit("no engines configured — check tts section in config.yaml")
    CORPUS.mkdir(exist_ok=True)

    for name, eng in engines.items():
        try:
            for _ in eng.chunks("Warm up."):
                pass
            print(f"{name}: warmed")
        except Exception as e:
            print(f"{name}: WARMUP FAILED: {str(e)[:120]}")

    rows = []
    for i, text in enumerate(SAMPLE_REPLIES, 1):
        row = {"n": i, "text": text}
        for name, eng in engines.items():
            t0 = time.perf_counter()
            first = None
            pcm = b""
            try:
                for ch in eng.chunks(text):
                    if first is None:
                        first = time.perf_counter() - t0
                    pcm += ch
                row[name] = (first, time.perf_counter() - t0, pcm)
            except Exception as e:
                print(f"{name} on sample {i} FAILED: {str(e)[:120]}")
                row[name] = None
        for name, v in row.items():
            if name in ("n", "text"):
                continue
            if v:
                label = name.split()[0]
                out = CORPUS / f"{label}-{i:02d}.wav"
                out.write_bytes(_wav(v[2]))
        parts = []
        for name in engines:
            v = row.get(name)
            parts.append(f"{name}: first={v[0]:.2f}s total={v[1]:.2f}s" if v else f"{name}: FAILED")
        print(f"sample {i}: " + " | ".join(parts))
        rows.append(row)

    print()
    for name in engines:
        ok = [r[name] for r in rows if r.get(name)]
        if ok:
            fm = sum(v[0] for v in ok) / len(ok)
            tm = sum(v[1] for v in ok) / len(ok)
            print(f"- {name}: first-chunk mean {fm:.2f}s, total mean {tm:.2f}s ({len(ok)}/{len(rows)})")

    print(f"\nWAVs saved in {CORPUS}")
    print(f"listen:  uv run python scripts/tts-ab-test-chotu.py play")
    print(f"report:  uv run python scripts/tts-ab-test-chotu.py report")


def play():
    import yaml
    with open(Path(__file__).resolve().parent.parent / "config.yaml") as f:
        card = yaml.safe_load(f)["audio"]["card"]

    pairs = sorted(CORPUS.glob("A-*.wav"))
    if not pairs:
        raise SystemExit("no A-*.wav in tts-corpus — run synth first")

    active = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0
    if active:
        print(f"stopping {SERVICE} for exclusive speaker access...", flush=True)
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
    status = Path(f"/proc/asound/card{card}/pcm0p/sub0/status")
    deadline = time.time() + 20
    while time.time() < deadline:
        if "closed" in status.read_text():
            break
        time.sleep(0.25)
    from voice_assistant.audio_io import AudioIO
    try:
        audio = AudioIO({"card": card, "rate": 16000, "channels": 2})
        for a in pairs:
            stem = a.name.replace("A-", "")
            labels = [("A (piper)", a)]
            for prefix, tag in [("B", "B (chotu-local)"), ("C", "C (chotu-remote)")]:
                b = a.with_name(f"{prefix}-{stem}")
                if b.exists():
                    labels.append((tag, b))
            for label, f in labels:
                print(f"playing {label}: {f.name} ...", flush=True)
                import wave
                with wave.open(str(f), "rb") as w:
                    pcm = w.readframes(w.getnframes())
                audio.play_pcm(pcm)
                time.sleep(1.0)
        audio.stop()
    finally:
        if active:
            print(f"restarting {SERVICE}...")
            subprocess.run(["sudo", "systemctl", "start", SERVICE], check=True)


def report():
    lines = [
        "# TTS A/B — Chotu-TTS dual deployment vs Piper vs Kokoro (ref)",
        "",
        f"Generated: {datetime.now().isoformat(timespec='seconds')}",
        "",
        "## Deployment topology (2026-12-22)",
        "",
        "- **A: piper** — local on Pi 3B (aarch64), RTF ~0.68, baseline",
        "- **B: chotu-local** — in-process on Pi 3B, ONNX/CPU, sub-1MB model",
        "- **C: chotu-remote** — HTTP server on smallthink (x86_64, 4 cores, 14GB RAM)",
        "",
        "## Historical Kokoro reference (2026-11-01 A/B, KNOWLEDGE.md)",
        "",
        f"- First-chunk mean: {KOKORO_REFERENCE['first_chunk_mean_s']}s",
        f"- Total mean: {KOKORO_REFERENCE['total_mean_s']}s",
        f"- RTF on GPU: {KOKORO_REFERENCE['rtf_gpu']}",
        f"- Voice: {KOKORO_REFERENCE['voice']}",
        f"- Verdict: {KOKORO_REFERENCE['verdict']}",
        "",
        "## Chotu-TTS v0.3 specs",
        "",
        "- Parameters: 792,489 (sub-1MB)",
        "- Backend: ONNX (CPU)",
        "- Claimed: ~125x real-time, ~5ms TTFA (x86)",
        "- Pi 3B estimate: ~12-25x real-time (Cortex-A53 ~5-10x slower than x86)",
        "- Sample rate: 24kHz",
        "- Voices: af_heart, af_bella, am_fenrir, am_michael, am_adam, bf_emma, bm_lewis, af_nicole",
        "- License: Apache 2.0",
        "",
        "## Next steps",
        "",
        "1. Install chotu-tts on the Pi: pip install 'chotu-tts[onnx]'",
        "2. Deploy Chotu server on smallthink (docs/chotu-tts-deploy.md)",
        "3. Run: uv run python scripts/tts-ab-test-chotu.py synth",
        "4. Run: uv run python scripts/tts-ab-test-chotu.py play (blind listening)",
        "5. Compare B (Pi) vs C (smallthink) — decide if remote is worth the network hop",
    ]
    print("\n".join(lines))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("synth")
    sub.add_parser("play")
    sub.add_parser("report")
    args = ap.parse_args()
    {"synth": synth, "play": play, "report": report}[args.cmd]()


if __name__ == "__main__":
    main()
