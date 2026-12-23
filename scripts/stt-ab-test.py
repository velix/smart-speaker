#!/usr/bin/env python3
"""A/B harness for STT engines.

Records a corpus of real utterances from the HAT mic ONCE, then runs BOTH
engines over the same audio files and prints/saves a transcript + latency
comparison. Switching the live daemon between A and B afterwards is a
one-line config change (stt.engine in config.yaml).

Engines are built from config.yaml; each is included when its block is set:

A = openwebui  (OpenWebUI audio endpoint; included when openwebui.base_url is set)
B = ollama     (audio-capable model via Ollama chat API; included when
                stt.ollama is configured — gemma4:e4b/12b are the audio-capable
                models)
C = whisper    (OpenAI-compatible /v1/audio/transcriptions endpoint; included
                when stt.whisper is configured — today the Parakeet server on
                smallthink, the production engine)

Usage (on the Pi, from /opt/voice-assistant):

  # 1. record a corpus (stops the daemon for exclusive mic access,
  #    restarts it afterwards; speak naturally at the HAT):
  uv run python scripts/stt-ab-test.py record --n 8

  # 2. compare both engines on the corpus (daemon may keep running):
  uv run python scripts/stt-ab-test.py compare

Results are printed and saved to stt-corpus/results-<timestamp>.md.
Requires at least one engine configured in config.yaml (openwebui.base_url,
stt.ollama, or stt.whisper).
"""
import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

CORPUS = Path(__file__).resolve().parent.parent / "stt-corpus"
SERVICE = "voice-assistant"


def _wait_mic_free(card, timeout=20):
    """Poll the ALSA capture subdevice until the daemon has released it.
    Must happen BEFORE importing sounddevice — PortAudio enumerates devices
    once at Pa_Initialize (import time) and permanently excludes devices
    that are busy at that moment."""
    status = Path(f"/proc/asound/card{card}/pcm0c/sub0/status")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if "closed" in status.read_text():
                return
        except FileNotFoundError:
            return
        time.sleep(0.25)
    raise RuntimeError(f"mic still busy after {timeout}s: {status.read_text()}")


def record(n: int):
    import yaml  # plain config read — no package imports before the mic is free
    with open(Path(__file__).resolve().parent.parent / "config.yaml") as f:
        card = yaml.safe_load(f)["audio"]["card"]

    active = subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0
    if active:
        print(f"stopping {SERVICE} for exclusive mic access...", flush=True)
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
    _wait_mic_free(card)

    # imports happen only now: Pa_Initialize sees a free capture device
    from voice_assistant.assistant import load_config
    from voice_assistant.audio_io import AudioIO
    from voice_assistant.vad import UtteranceRecorder

    try:
        cfg = load_config(str(Path(__file__).resolve().parent.parent / "config.yaml"))
        audio = AudioIO(cfg["audio"])
        recorder = UtteranceRecorder(audio, cfg["vad"])
        CORPUS.mkdir(exist_ok=True)
        i, skip = 1, 0
        while i <= n and skip < n * 2:
            print(f"\n=== Utterance {i}/{n} — speak NOW (max {recorder.max_s:.0f}s) ===", flush=True)
            wav = recorder.record_utterance()
            if wav is None:
                print("  no speech detected — say it again")
                skip += 1
                continue
            out = CORPUS / f"u{i:02d}.wav"
            out.write_bytes(wav)
            print(f"  saved {out} ({len(wav)} bytes)")
            i += 1
        audio.stop()
    finally:
        if active:
            print(f"restarting {SERVICE}...")
            subprocess.run(["sudo", "systemctl", "start", SERVICE], check=True)
    print(f"\ncorpus complete: {len(list(CORPUS.glob('*.wav')))} files in {CORPUS}")
    print("now run:  uv run python scripts/stt-ab-test.py compare")


def compare(model: str = None, only_files=None):
    from voice_assistant.assistant import load_config
    from voice_assistant.openwebui_client import OpenWebUIClient
    from voice_assistant.ollama_stt import OllamaSTT
    from voice_assistant.whisper_stt import WhisperSTT

    cfg = load_config(str(Path(__file__).resolve().parent.parent / "config.yaml"))
    stt_cfg = cfg.get("stt", {})
    engines = {}
    if cfg.get("openwebui", {}).get("base_url"):
        engines["A openwebui"] = OpenWebUIClient(cfg["openwebui"])
    if stt_cfg.get("ollama"):
        b_cfg = dict(stt_cfg["ollama"])
        if model:
            b_cfg["model"] = model  # e.g. --model gemma4:e4b (audio-capable chat models)
        engines["B ollama"] = OllamaSTT(b_cfg)
    if stt_cfg.get("whisper"):
        engines["C whisper"] = WhisperSTT(stt_cfg["whisper"])
    if not engines:
        sys.exit("no engines configured — need openwebui.base_url or stt.ollama / stt.whisper")

    files = sorted(CORPUS.glob("*.wav"))
    if only_files:
        files = [f for f in files if f.name in only_files]
    if not files:
        sys.exit(f"no corpus files in {CORPUS} — run the record command first")

    rows = []
    for f in files:
        data = f.read_bytes()
        row = {"file": f.name}
        for name, engine in engines.items():
            t0 = time.perf_counter()
            try:
                row[name] = engine.transcribe(data)
                row[name + " err"] = ""
            except Exception as e:
                row[name] = None
                row[name + " err"] = str(e)[:140]
            row[name + " s"] = time.perf_counter() - t0
        rows.append(row)
        parts = " ".join(
            f"{name}={row[name + ' s']:.2f}s {row[name]!r}"
            + (f" (ERR: {row[name + ' err']})" if row[name] is None else "")
            for name in engines)
        print(f"{f.name}: {parts}")

    cols = ["file"]
    for name in engines:
        cols += [f"{name} s", f"{name} transcript", f"{name} error"]
    lines = ["# STT A/B results", "",
             f"Corpus: {len(files)} utterances, {datetime.now().isoformat(timespec='seconds')}", "",
             "| " + " | ".join(cols) + " |",
             "|" + " --- |" * len(cols)]
    for r in rows:
        cells = [r["file"]]
        for name in engines:
            cells += [f"{r[name + ' s']:.2f}", str(r[name] or ""), r[name + " err"]]
        lines.append("| " + " | ".join(cells) + " |")
    lines.append("")
    for name in engines:
        ok = [r[name + " s"] for r in rows if r[name]]
        if ok:
            lines.append(f"- **{name}**: {len(ok)}/{len(rows)} succeeded, "
                         f"latency mean {sum(ok)/len(ok):.2f}s, min {min(ok):.2f}s, max {max(ok):.2f}s")
        else:
            lines.append(f"- **{name}**: 0/{len(rows)} succeeded")
    report = "\n".join(lines) + "\n"
    out = CORPUS / f"results-{datetime.now().strftime('%Y%m%d-%H%M%S')}.md"
    out.write_text(report)
    print("\n" + report)
    print(f"saved: {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("record").add_argument("--n", type=int, default=8,
                                          help="number of utterances to record")
    cmp = sub.add_parser("compare")
    cmp.add_argument("--model", default=None,
                     help="override the B ollama model (e.g. gemma4:e4b)")
    cmp.add_argument("--files", nargs="+", default=None, metavar="WAV",
                     help="only these corpus files (e.g. --files u01.wav u02.wav)")
    args = ap.parse_args()
    if args.cmd == "record":
        record(args.n)
    else:
        compare(args.model, args.files)


if __name__ == "__main__":
    main()
