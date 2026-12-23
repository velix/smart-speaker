"""STT via an OpenAI-compatible /v1/audio/transcriptions endpoint.

Current target: the Parakeet TDT 0.6B v3 server (onnx-asr, CPU) on
smallthink. A standalone faster-whisper server works the same way. The
`prompt`/`hotwords` form fields map to whisper's initial_prompt and hotword
boost, which recover the proper nouns that cost accuracy with a bare
transcription; the Parakeet server accepts but ignores them.
"""
import logging

import httpx

log = logging.getLogger(__name__)


class WhisperSTT:
    def __init__(self, cfg):
        self.base = cfg["base_url"].rstrip("/")
        self.model = cfg["model"]
        self.language = cfg.get("language", "en")
        self.timeout = float(cfg.get("timeout", 60.0))
        # Domain vocabulary: biases the recognizer toward the user's proper
        # nouns (hostnames, projects, names) that generic ASR mangles.
        hints = cfg.get("hints") or []
        self.prompt = cfg.get("prompt", "")
        if hints:
            self.prompt = (self.prompt + " " if self.prompt else "") + (
                "The speaker may use these proper nouns, verbatim: "
                + ", ".join(hints) + ".")
        self.hotwords = ", ".join(hints) if hints else ""
        self.vad_filter = bool(cfg.get("vad_filter", True))
        self.client = httpx.Client(
            base_url=self.base, timeout=httpx.Timeout(self.timeout, connect=5.0))

    def transcribe(self, wav_bytes: bytes) -> str:
        data = {"model": self.model, "language": self.language,
                "vad_filter": "true" if self.vad_filter else "false"}
        if self.prompt:
            data["prompt"] = self.prompt       # initial_prompt on the server
        if self.hotwords:
            data["hotwords"] = self.hotwords    # token-level boost for the hints
        files = {"file": ("utterance.wav", wav_bytes, "audio/wav")}
        r = self.client.post("/audio/transcriptions", files=files, data=data)
        if r.status_code != 200:
            raise RuntimeError(f"whisper STT {r.status_code}: {r.text[:200]}")
        try:
            return r.json().get("text", "").strip()
        except ValueError:
            return r.text.strip()              # response_format=text servers
