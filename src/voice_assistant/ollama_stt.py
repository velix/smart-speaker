"""STT via Ollama's chat endpoint, plus the reply-compression client.

transcribe() serves the dormant stt.engine: "ollama" path (OpenAI-style
`input_audio` content parts on POST /v1/chat/completions; voxtral/gemma4
audio models transcribe the clip). compress_reply() is the production
over-budget reply compressor: the Strata engine on gpu-machine
(api_style "openai") or a native Ollama /api/chat model (api_style
"ollama"). The keep-alive pinger is disabled by config
(keep_alive_interval: 0).
"""
import base64
import logging
import threading

import httpx

log = logging.getLogger(__name__)


class OllamaSTT:
    def __init__(self, cfg):
        self.base = cfg["base_url"].rstrip("/")
        self.model = cfg["model"]
        self.prompt = cfg.get("prompt", "Transcribe this audio. Reply with only the transcript.")
        # Domain vocabulary: biases the LLM transcriber toward the user's
        # proper nouns (hostnames, projects, names) that generic ASR mangles.
        hints = cfg.get("hints") or []
        if hints:
            self.prompt += (" The speaker may use these proper nouns, verbatim: "
                            + ", ".join(hints) + ".")
        self.keep_alive = cfg.get("keep_alive", "30m")
        # Per-request options forwarded to the native /api/chat compress call.
        # NOTE: num_ctx is a RUNNER option — it must match every other client
        # of the same model on the server, else ollama tears down and reloads
        # the model per request ("runner options changed" in the journal).
        # Sampling options (num_predict, stop, seed, temperature) are
        # per-request and do not trigger reloads.
        self.options = cfg.get("options") or {}
        # Read timeout must cover a COLD model load under GPU contention —
        # measured >60 s on a busy gpu-machine, which turned the old 60 s
        # default into httpx.ReadTimeout mid-turn.
        self.timeout = float(cfg.get("timeout", 180.0))
        # Background ping interval (seconds) that refreshes keep_alive so user
        # turns don't pay the cold load; 0 disables the pinger.
        self.ping_interval = float(cfg.get("keep_alive_interval", 600))
        # API style: "ollama" (native /api/chat) or "openai" (/v1/chat/completions).
        # Strata engine and other OpenAI-compatible servers use "openai".
        self.api_style = cfg.get("api_style", "ollama")
        # API key for servers that require Bearer auth (e.g. Strata engine).
        self.api_key = cfg.get("api_key", "")
        headers = {}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        self.client = httpx.Client(
            base_url=self.base, headers=headers,
            timeout=httpx.Timeout(self.timeout, connect=5.0))
        self._ka_stop = threading.Event()
        self._ka_thread = None

    def payload(self, wav_bytes: bytes) -> dict:
        audio_b64 = base64.b64encode(wav_bytes).decode()
        return {
            "model": self.model,
            "keep_alive": self.keep_alive,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": self.prompt},
                    {"type": "input_audio",
                     "input_audio": {"data": audio_b64, "format": "wav"}},
                ],
            }],
        }

    def transcribe(self, wav_bytes: bytes) -> str:
        r = self.client.post("/chat/completions", json=self.payload(wav_bytes))
        if r.status_code != 200:
            # Ollama returns e.g. 404 {"error":{"message":"model 'x' not found"}}
            raise RuntimeError(f"ollama STT {r.status_code}: {r.text[:200]}")
        return r.json()["choices"][0]["message"]["content"].strip()

    def compress_reply(self, reply: str) -> str:
        """Compress an over-long LLM reply for speech. Reuses the (warm)
        STT model — a general chat model that happens to be in VRAM.

        api_style="ollama": Uses Ollama's NATIVE /api/chat — the OpenAI-compatible
        endpoint ignores `think: false`, and gemma4 otherwise randomly spends
        200-600 thinking tokens (2-7 s) on this rewrite task.

        api_style="openai": Uses /v1/chat/completions — for Strata engine and
        other OpenAI-compatible servers. No think/keep_alive/options fields.
        """
        prompt = ("Summarize this answer for a voice assistant. Keep all key facts, "
                  "names, and numbers. Aim for roughly half the original length. "
                  "Do not add any information that is not in the original. "
                  "No lists, no markdown, no bullet points. Answer:\n" + reply)

        if self.api_style == "openai":
            r = self.client.post("/chat/completions", json={
                "model": self.model,
                "stream": False,
                "max_tokens": 512,
                "messages": [{"role": "user", "content": prompt}],
            })
            if r.status_code != 200:
                raise RuntimeError(f"compress {r.status_code}: {r.text[:200]}")
            return r.json()["choices"][0]["message"]["content"].strip()

        # Ollama native API
        api_root = self.base.removesuffix("/v1")   # native API is NOT under /v1
        r = self.client.post(api_root + "/api/chat", json={
            "model": self.model,
            "think": False,
            "keep_alive": self.keep_alive,
            "stream": False,
            "options": self.options,
            "messages": [{"role": "user", "content": prompt}],
        })
        if r.status_code != 200:
            raise RuntimeError(f"ollama compress {r.status_code}: {r.text[:200]}")
        return r.json()["message"]["content"].strip()

    # ---------- keep-alive pinger ----------

    def keep_alive_ping(self):
        """Load/refresh the model in VRAM without generating anything.

        A bare native /api/generate with only model+keep_alive returns
        done_reason="load" immediately when warm (verified on Ollama 0.40.x);
        a cold load still takes its time, but here in the background instead
        of blowing the read timeout on a user turn."""
        api_root = self.base.removesuffix("/v1")   # native API is NOT under /v1
        r = self.client.post(api_root + "/api/generate", json={
            "model": self.model, "keep_alive": self.keep_alive})
        if r.status_code != 200:
            raise RuntimeError(f"ollama keep-alive {r.status_code}: {r.text[:200]}")
        return r.json()

    def start_keep_alive(self):
        """Ping now, then every ping_interval s, until stop_keep_alive()."""
        if self.ping_interval <= 0 or self._ka_thread is not None:
            return

        def _loop():
            while not self._ka_stop.is_set():
                try:
                    self.keep_alive_ping()
                    log.info("stt: keep-alive ping — %s stays in VRAM (keep_alive=%s)",
                             self.model, self.keep_alive)
                except Exception as e:
                    log.warning("stt: keep-alive ping failed: %s", e)
                self._ka_stop.wait(self.ping_interval)

        self._ka_thread = threading.Thread(
            target=_loop, name="stt-keep-alive", daemon=True)
        self._ka_thread.start()

    def stop_keep_alive(self):
        self._ka_stop.set()
        if self._ka_thread is not None:
            self._ka_thread.join(timeout=5)
            self._ka_thread = None
