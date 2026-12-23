"""STT engine dispatch and Ollama voxtral payload shape."""
import base64

from voice_assistant.assistant import VoiceAssistant
from voice_assistant.ollama_stt import OllamaSTT


def test_default_stt_is_openwebui_none_client():
    va = object.__new__(VoiceAssistant)
    assert VoiceAssistant._make_stt({}) is None
    assert VoiceAssistant._make_stt({"stt": {"engine": "openwebui"}}) is None


def test_ollama_engine_selected():
    cfg = {"stt": {"engine": "ollama", "ollama": {
        "base_url": "http://gpu:11434/v1", "model": "voxtral-mini"}}}
    stt = VoiceAssistant._make_stt(cfg)
    assert isinstance(stt, OllamaSTT)
    assert stt.model == "voxtral-mini"
    assert stt.base == "http://gpu:11434/v1"


def test_unknown_engine_raises():
    try:
        VoiceAssistant._make_stt({"stt": {"engine": "magic"}})
    except ValueError as e:
        assert "magic" in str(e)
    else:
        raise AssertionError("expected ValueError")


def test_voxtral_payload_shape():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "gemma4:e4b"})
    wav = b"RIFFxxxx" * 100
    p = stt.payload(wav)
    assert p["model"] == "gemma4:e4b"
    assert p["keep_alive"] == "30m"
    msg = p["messages"][0]
    parts = msg["content"]
    assert msg["role"] == "user"
    assert parts[0]["type"] == "text"
    assert parts[1]["type"] == "input_audio"
    assert parts[1]["input_audio"]["format"] == "wav"
    assert base64.b64decode(parts[1]["input_audio"]["data"]) == wav


def test_keep_alive_configurable():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m", "keep_alive": "60m"})
    assert stt.payload(b"x")["keep_alive"] == "60m"


def test_vocabulary_hints_in_prompt():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m",
                     "hints": ["fitlen", "Ollama"]})
    parts = stt.payload(b"x")["messages"][0]["content"]
    assert "verbatim: fitlen, Ollama" in parts[0]["text"]
    no_hints = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m"})
    assert "verbatim" not in no_hints.prompt


def test_compress_reply_payload():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "gemma4:e4b",
                     "keep_alive": -1, "options": {"num_ctx": 32768, "num_predict": 256}})

    class FakeResponse:
        status_code = 200
        def json(self):
            return {"message": {"content": "Fitlen is your Fitlet2 mini-PC."}}

    captured = {}
    def fake_post(path, json=None):
        captured["path"] = path
        captured["payload"] = json
        return FakeResponse()

    stt.client = type("C", (), {"post": staticmethod(fake_post)})()
    out = stt.compress_reply("very long reply " * 50)
    assert out == "Fitlen is your Fitlet2 mini-PC."
    assert captured["path"].endswith("/api/chat")   # native endpoint (not /v1/...): honors think:false
    assert captured["path"].startswith("http://gpu:11434")
    assert captured["payload"]["think"] is False
    assert captured["payload"]["model"] == "gemma4:e4b"
    assert captured["payload"]["keep_alive"] == -1
    # runner options (num_ctx) forwarded so the server does not reload the
    # model when another client uses different options
    assert captured["payload"]["options"] == {"num_ctx": 32768, "num_predict": 256}
    assert "voice assistant" in captured["payload"]["messages"][0]["content"]


def test_transcribe_dispatch():
    va = object.__new__(VoiceAssistant)

    class FakeOllama:
        def transcribe(self, wav):
            return "B-transcript"

    class FakeClient:
        def transcribe(self, wav):
            return "A-transcript"

    va.stt, va.client = FakeOllama(), FakeClient()
    assert va._transcribe(b"w") == "B-transcript"
    va.stt = None
    assert va._transcribe(b"w") == "A-transcript"


def test_stt_timeout_default_raised_and_configurable():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m"})
    assert stt.client.timeout.read == 180.0   # covers a cold load on a busy GPU box
    assert stt.client.timeout.connect == 5.0
    stt2 = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m", "timeout": 300})
    assert stt2.client.timeout.read == 300.0


def test_keep_alive_ping_payload():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "gemma4:e4b",
                     "keep_alive": "45m"})

    class FakeResponse:
        status_code = 200
        def json(self):
            return {"done": True, "done_reason": "load"}

    captured = {}
    def fake_post(path, json=None):
        captured["path"] = path
        captured["payload"] = json
        return FakeResponse()

    stt.client = type("C", (), {"post": staticmethod(fake_post)})()
    out = stt.keep_alive_ping()
    assert out["done_reason"] == "load"
    assert captured["path"] == "http://gpu:11434/api/generate"  # native root, not /v1
    assert captured["payload"] == {"model": "gemma4:e4b", "keep_alive": "45m"}


def test_keep_alive_ping_error_raises():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m"})

    class FakeResponse:
        status_code = 500
        text = "boom"

    stt.client = type("C", (), {"post": staticmethod(lambda path, json=None: FakeResponse())})()
    try:
        stt.keep_alive_ping()
    except RuntimeError as e:
        assert "500" in str(e)
    else:
        raise AssertionError("expected RuntimeError")


def test_keep_alive_thread_pings_then_stops():
    import time
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m",
                     "keep_alive_interval": 0.05})
    calls = []
    stt.keep_alive_ping = lambda: calls.append(1)
    stt.start_keep_alive()
    stt.start_keep_alive()          # idempotent — no second thread
    time.sleep(0.22)
    stt.stop_keep_alive()
    n = len(calls)
    assert n >= 2, f"expected repeated pings, got {n}"
    assert stt._ka_thread is None
    time.sleep(0.12)
    assert len(calls) == n            # stopped — no further pings


def test_keep_alive_disabled_with_zero_interval():
    stt = OllamaSTT({"base_url": "http://gpu:11434/v1", "model": "m",
                     "keep_alive_interval": 0})
    stt.start_keep_alive()
    assert stt._ka_thread is None


def test_whisper_engine_selected():
    from voice_assistant.whisper_stt import WhisperSTT
    cfg = {"stt": {"engine": "whisper", "whisper": {
        "base_url": "http://app:8000/v1",
        "model": "Systran/faster-whisper-large-v3-turbo"}}}
    stt = VoiceAssistant._make_stt(cfg)
    assert isinstance(stt, WhisperSTT)
    assert stt.base == "http://app:8000/v1"
    assert stt.model == "Systran/faster-whisper-large-v3-turbo"
    assert stt.client.timeout.read == 60.0      # CPU inference default
    assert stt.client.timeout.connect == 5.0
    # no warm GPU model to reuse — reply compression falls back to OpenWebUI chat
    assert not hasattr(stt, "compress_reply")


def test_whisper_transcribe_payload():
    from voice_assistant.whisper_stt import WhisperSTT
    stt = WhisperSTT({"base_url": "http://app:8000/v1", "model": "m",
                      "language": "en", "hints": ["fitlen", "Ollama"]})
    assert "verbatim: fitlen, Ollama" in stt.prompt

    class FakeResponse:
        status_code = 200
        text = '{"text": "turn on fitlen"}'
        def json(self):
            return {"text": "turn on fitlen"}

    captured = {}
    def fake_post(path, files=None, data=None):
        captured["path"] = path
        captured["files"] = files
        captured["data"] = data
        return FakeResponse()

    stt.client = type("C", (), {"post": staticmethod(fake_post)})()
    out = stt.transcribe(b"RIFFxxxx")
    assert out == "turn on fitlen"
    assert captured["path"] == "/audio/transcriptions"   # under the /v1 base_url
    assert captured["files"]["file"] == ("utterance.wav", b"RIFFxxxx", "audio/wav")
    assert captured["data"]["model"] == "m"
    assert captured["data"]["language"] == "en"
    assert "fitlen" in captured["data"]["prompt"]        # hints → initial_prompt
    assert captured["data"]["hotwords"] == "fitlen, Ollama"
    assert captured["data"]["vad_filter"] == "true"      # server-side VAD on


def test_whisper_text_response_and_no_prompt_without_hints():
    from voice_assistant.whisper_stt import WhisperSTT
    stt = WhisperSTT({"base_url": "http://app:8000/v1", "model": "m"})
    assert stt.prompt == ""

    class FakeResponse:
        status_code = 200
        text = "plain transcript"
        def json(self):
            raise ValueError("not json")     # response_format=text server

    captured = {}
    def fake_post(path, files=None, data=None):
        captured["data"] = data
        return FakeResponse()

    stt.client = type("C", (), {"post": staticmethod(fake_post)})()
    assert stt.transcribe(b"w") == "plain transcript"    # plain-text fallback
    assert "prompt" not in captured["data"]
    assert "hotwords" not in captured["data"]
    assert captured["data"]["vad_filter"] == "true"


def test_whisper_engine_with_strata_compressor():
    from voice_assistant.whisper_stt import WhisperSTT
    cfg = {"stt": {"engine": "whisper", "whisper": {
        "base_url": "http://app:8070/v1", "model": "m",
        "compress": {"base_url": "http://gpu:8090/v1",
                     "model": "inkling-2-mini-sq-10",
                     "api_style": "openai"}}}}
    stt = VoiceAssistant._make_stt(cfg)
    assert isinstance(stt, WhisperSTT)
    assert hasattr(stt, "compress_reply")               # wired to the compress model
    assert stt.compress_reply.__self__.model == "inkling-2-mini-sq-10"
    assert stt.compress_reply.__self__.base == "http://gpu:8090/v1"
    assert stt.compress_reply.__self__.api_style == "openai"


def test_whisper_engine_without_compressor_has_no_compress_reply():
    cfg = {"stt": {"engine": "whisper", "whisper": {
        "base_url": "http://app:8070/v1", "model": "m"}}}
    stt = VoiceAssistant._make_stt(cfg)
    assert not hasattr(stt, "compress_reply")           # falls back to plain OpenWebUI chat


def test_whisper_error_raises():
    from voice_assistant.whisper_stt import WhisperSTT
    stt = WhisperSTT({"base_url": "http://app:8000/v1", "model": "m"})

    class FakeResponse:
        status_code = 500
        text = "boom"

    stt.client = type("C", (), {"post": staticmethod(
        lambda path, files=None, data=None: FakeResponse())})()
    try:
        stt.transcribe(b"w")
    except RuntimeError as e:
        assert "500" in str(e)
    else:
        raise AssertionError("expected RuntimeError")
