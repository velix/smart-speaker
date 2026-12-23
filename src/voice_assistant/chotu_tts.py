"""Chotu-TTS v0.3 via the chotu-tts Python package (in-process, ONNX/CPU).

Runs locally on the Pi — no network dependency, no VRAM. The model is
sub-1MB and loads in milliseconds. Audio streams at sentence granularity
through a feeder thread (same pipelining as piper_engine).

API (chotu-tts 0.3.1, discovered by inspection on smallthink):
  OnnxBackend(model_path, vocab_path, sample_rate=24000)
  .stream(text, voice=<name>, voice_path=<path>) -> Iterable[np.ndarray float32]

Deployed as the primary TTS engine (2026-12-22) because Kokoro-FastAPI no
longer fits in GPU VRAM on gpu-machine. smallthink runs a remote Chotu
server as the warm fallback / manual override (see docs/chotu-tts-deploy.md).
"""
import logging
import queue
import threading

import numpy as np

log = logging.getLogger(__name__)

from .piper_engine import split_sentences

SAMPLE_RATE = 24000


class ChotuTTSEngine:
    def __init__(self, cfg: dict, convert_fn):
        """cfg: {voice?, model?}. convert_fn(pcm, rate, channels) -> playback PCM."""
        self.voice = cfg.get("voice", "af_bella")
        self.model_name = cfg.get("model", "int8_mm")
        self.convert_fn = convert_fn
        self._backend = None
        self._voice_path = None
        self._lock = threading.Lock()
        self._active_stop = None

    def _ensure(self):
        with self._lock:
            if self._backend is None:
                from chotu_tts import (
                    OnnxBackend, get_onnx_model_path, get_vocab_path, get_voice_path,
                )
                log.info("tts: loading chotu model %s (voice=%s)",
                         self.model_name, self.voice)
                model_path = get_onnx_model_path(self.model_name)
                vocab_path = get_vocab_path()
                self._voice_path = str(get_voice_path(self.voice))
                self._backend = OnnxBackend(model_path, vocab_path, sample_rate=SAMPLE_RATE)
            return self._backend

    @staticmethod
    def _to_int16(chunk: np.ndarray) -> bytes:
        """float32 [-1,1] -> int16 PCM bytes."""
        clipped = np.clip(chunk, -1.0, 1.0)
        return (clipped * 32767.0).astype(np.int16).tobytes()

    def chunks(self, text: str):
        """Yield playback-rate PCM chunks, synthesized ahead of the consumer."""
        q = queue.Queue()
        stop = threading.Event()

        def feed():
            try:
                backend = self._ensure()
                for sent in split_sentences(text) or [text]:
                    if stop.is_set():
                        break
                    for chunk in backend.stream(
                        sent, voice=self.voice, voice_path=self._voice_path
                    ):
                        if stop.is_set():
                            return
                        pcm = self._to_int16(chunk)
                        q.put(self.convert_fn(pcm, SAMPLE_RATE, 1))
            except Exception:
                if not stop.is_set():
                    log.exception("chotu synthesis failed")
                    q.put(RuntimeError("chotu synthesis failed"))
            finally:
                q.put(None)

        with self._lock:
            self._active_stop = stop
        threading.Thread(target=feed, daemon=True).start()
        while True:
            item = q.get()
            if item is None:
                return
            if isinstance(item, Exception):
                raise item
            yield item

    def prewarm(self):
        """Load the model at daemon start so the first turn doesn't pay for it."""
        try:
            for _ in self.chunks("Ready."):
                pass
        except Exception:
            log.exception("chotu prewarm failed")

    def stop(self):
        """Abandon the active synthesis (barge-in). The model stays loaded."""
        with self._lock:
            stop = self._active_stop
        if stop is not None:
            stop.set()

    def close(self):
        self.stop()
