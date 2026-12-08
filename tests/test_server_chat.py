"""Path A server-side chat: full loop against a mocked OpenWebUI."""
import json

import httpx

from voice_assistant.openwebui_client import OpenWebUIClient


def _client(state_path, **cfg):
    base = {"base_url": "http://owui.test", "api_key": "k", "model": "jarvis",
            "chat_state_file": str(state_path)}
    base.update(cfg)
    return OpenWebUIClient(base)


def _handler(captured, state):
    def handler(request):
        path = request.url.path
        if path == "/api/v1/chats/new":
            captured["chat_new"] = json.loads(request.read())
            state["chat_id"] = "chat-1"
            state["missing"] = False           # the new chat now exists
            return httpx.Response(200, json={"id": "chat-1"})
        if path.startswith("/api/v1/chats/") and request.method == "GET":
            if state.get("missing"):
                return httpx.Response(404, json={"detail": "not found"})
            aid = captured["completion"]["id"]
            return httpx.Response(200, json={"chat": {"history": {
                "currentId": aid,
                "messages": {aid: {"id": aid, "content": "The answer."}}}}})
        if path == "/api/chat/completions":
            captured["completion"] = json.loads(request.read())
            return httpx.Response(200, json={"status": True, "task_ids": ["t1"]})
        if path.startswith("/api/tasks/chat/"):
            return httpx.Response(200, json={"task_ids": []})
        return httpx.Response(404)
    return handler


def test_full_loop_and_chat_persistence(tmp_path):
    captured, state = {}, {}
    c = _client(tmp_path / "chat.json")
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(_handler(captured, state)))

    out = c.chat([{"role": "user", "content": "turn one?"}])
    assert out == "The answer."
    assert state["chat_id"] == "chat-1"
    assert json.loads((tmp_path / "chat.json").read_text())["chat_id"] == "chat-1"

    # second turn: same chat reused (no new /api/v1/chats/new call)
    c.chat([{"role": "user", "content": "turn two?"}])
    assert "chat_new" in captured                      # still only from turn one
    p = captured["completion"]
    assert p["chat_id"] == "chat-1"
    assert p["messages"] == [{"role": "user", "content": "turn two?"}]
    assert p["user_message"]["content"] == "turn two?"
    assert p["stream"] is True                         # tools only run on the stream path
    assert p["session_id"].startswith("speaker-")      # the built-in-tools switch
    assert p["background_tasks"]["title_generation"] is False


def test_missing_chat_is_recreated(tmp_path):
    captured, state = {}, {}
    c = _client(tmp_path / "chat.json")
    # simulate a stored chat id that no longer exists on the server
    (tmp_path / "chat.json").write_text(json.dumps({"chat_id": "gone"}))
    c._chat_id = "gone"
    state["missing"] = True
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(_handler(captured, state)))

    out = c.chat([{"role": "user", "content": "hello?"}])
    assert out == "The answer."
    assert captured["chat_new"]["chat"]["title"]        # a fresh chat was created
    assert c._chat_id == "chat-1"                      # and stored for next time


def test_terminal_id_opt_in(tmp_path):
    """terminal_id only sent when configured — the docs require it explicitly
    for API callers, and it is security-sensitive (voice-triggered shell)."""
    captured, state = {}, {}
    c = _client(tmp_path / "c1.json", terminal_id="term-123")
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(_handler(captured, state)))
    c.chat([{"role": "user", "content": "hi"}])
    assert captured["completion"]["terminal_id"] == "term-123"

    captured2, state2 = {}, {}
    c2 = _client(tmp_path / "c2.json")
    c2.client = httpx.Client(base_url=c2.base, transport=httpx.MockTransport(_handler(captured2, state2)))
    c2.chat([{"role": "user", "content": "hi"}])
    assert "terminal_id" not in captured2["completion"]


def _model_meta_handler(captured, state, meta):
    inner = _handler(captured, state)
    def handler(request):
        if request.url.path == "/api/v1/models/model":
            return httpx.Response(200, json={"id": "jarvis", "meta": meta})
        return inner(request)
    return handler


def test_tool_ids_auto_mirrors_model_attachment(tmp_path):
    """Default (tool_ids: auto): the model's attached toolIds (meta) are sent as
    tool_ids — the browser chat sends them automatically, raw API callers must
    include them or the model never sees the tool on voice turns (docs:
    Server-Side Tool Calling)."""
    captured, state = {}, {}
    c = _client(tmp_path / "c1.json")          # no tool_ids key → "auto"
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(
        _model_meta_handler(captured, state, {"toolIds": ["print_message", "print_task"]})))
    c.chat([{"role": "user", "content": "print this"}])
    assert captured["completion"]["tool_ids"] == ["print_message", "print_task"]
    c.chat([{"role": "user", "content": "again"}])   # cached, still sent
    assert captured["completion"]["tool_ids"] == ["print_message", "print_task"]


def test_tool_ids_explicit_list_overrides_auto(tmp_path):
    captured, state = {}, {}
    c = _client(tmp_path / "c1.json", tool_ids=["server:mcp:nas"])
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(
        _model_meta_handler(captured, state, {"toolIds": ["print_message"]})))
    c.chat([{"role": "user", "content": "hi"}])
    assert captured["completion"]["tool_ids"] == ["server:mcp:nas"]


def test_tool_ids_empty_list_sends_none(tmp_path):
    captured, state = {}, {}
    c = _client(tmp_path / "c1.json", tool_ids=[])
    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(
        _model_meta_handler(captured, state, {"toolIds": ["print_message"]})))
    c.chat([{"role": "user", "content": "hi"}])
    assert "tool_ids" not in captured["completion"]


def test_server_chat_failure_falls_back_to_plain_completion(tmp_path):
    c = _client(tmp_path / "chat.json")
    captured = {}

    def handler(request):
        if request.url.path == "/api/v1/chats/new":
            return httpx.Response(500, json={"error": "boom"})
        if request.url.path == "/api/chat/completions":
            captured["plain"] = json.loads(request.read())
            return httpx.Response(200, json={"choices": [{"message": {"content": "plain reply"}}]})
        return httpx.Response(404)

    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler))
    out = c.chat([{"role": "user", "content": "hi"}])
    assert out == "plain reply"
    assert captured["plain"]["stream"] is False         # fallback = old plain mode


def test_plain_chat_never_touches_the_tool_loop(tmp_path):
    # reply compression uses plain_chat: must hit /api/chat/completions directly,
    # even with server_chat enabled — no chat creation, no Path A loop.
    c = _client(tmp_path / "chat.json")          # server_chat defaults to True
    captured = {}

    def handler(request):
        if request.url.path == "/api/chat/completions":
            captured["plain"] = json.loads(request.read())
            return httpx.Response(200, json={"choices": [{"message": {"content": "short"}}]})
        captured.setdefault("other", []).append(request.url.path)
        return httpx.Response(500, json={"error": "must not be called"})

    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler))
    out = c.plain_chat([{"role": "user", "content": "Rewrite: ..."}])
    assert out == "short"
    assert captured["plain"] == {"model": "jarvis", "stream": False,
                                 "messages": [{"role": "user", "content": "Rewrite: ..."}]}
    assert captured.get("other", []) == []        # no /api/v1/chats/* calls at all


def test_server_chat_disabled_uses_plain_mode(tmp_path):
    c = _client(tmp_path / "chat.json", server_chat=False)
    captured = {}

    def handler(request):
        if request.url.path == "/api/chat/completions":
            captured["plain"] = json.loads(request.read())
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        return httpx.Response(404)

    c.client = httpx.Client(base_url=c.base, transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "hi"}]) == "ok"
    assert captured["plain"].get("chat_id") is None


def _ask_user_handler(captured, output):
    """Mock where the Path A record holds an assistant message with empty
    content and the given output items (e.g. a pending ask_user call)."""
    def handler(request):
        path = request.url.path
        if path == "/api/v1/chats/new":
            return httpx.Response(200, json={"id": "chat-1"})
        if path.startswith("/api/v1/chats/") and request.method == "GET":
            aid = captured["completion"]["id"]
            return httpx.Response(200, json={"chat": {"history": {
                "currentId": aid,
                "messages": {aid: {"id": aid, "role": "assistant", "content": "",
                                   "done": False, "output": output}}}}})
        if path == "/api/chat/completions":
            captured["completion"] = json.loads(request.read())
            if "chat_id" in captured["completion"]:
                return httpx.Response(200, json={"status": True})
            captured["plain"] = True
            return httpx.Response(200, json={"choices": [{"message": {"content": "plain reply"}}]})
        if path.startswith("/api/tasks/chat/"):
            return httpx.Response(200, json={"task_ids": []})
        return httpx.Response(404)
    return handler


def test_pending_ask_user_question_is_spoken(tmp_path):
    """Empty content + pending ask_user call (approval mode "full" leaves it
    pending over the API): the question becomes the reply instead of raising
    into the plain-completion fallback."""
    ask_args = json.dumps({"questions": [
        {"id": "project_ideas", "header": "Project Planning",
         "question": "Would you like me to outline a basic plan for the RSS move?"}]})
    output = [{"type": "function_call", "name": "list_available_skills",
               "status": "completed", "arguments": "{}"},
              {"type": "function_call", "name": "ask_user",
               "status": "pending", "arguments": ask_args}]
    captured = {}
    c = _client(tmp_path / "chat.json")
    c.client = httpx.Client(base_url=c.base,
                            transport=httpx.MockTransport(_ask_user_handler(captured, output)))
    out = c.chat([{"role": "user", "content": "vague project idea"}])
    assert out == "Would you like me to outline a basic plan for the RSS move?"
    assert "plain" not in captured          # no fallback was used


def test_empty_content_without_ask_user_still_falls_back(tmp_path):
    captured = {}
    c = _client(tmp_path / "chat.json")
    c.client = httpx.Client(base_url=c.base,
                            transport=httpx.MockTransport(_ask_user_handler(captured, [])))
    out = c.chat([{"role": "user", "content": "hi"}])
    assert out == "plain reply"
    assert captured.get("plain") is True


def test_ask_user_question_helper():
    msg = {"output": [{"type": "function_call", "name": "ask_user",
                       "arguments": json.dumps({"questions": [
                           {"question": "First?"}, {"question": "Second?"},
                           {"question": "  "}]})}]}
    assert OpenWebUIClient._ask_user_question(msg) == "First? Second?"
    assert OpenWebUIClient._ask_user_question({"output": []}) == ""
    assert OpenWebUIClient._ask_user_question({}) == ""
    assert OpenWebUIClient._ask_user_question({"output": [
        {"type": "function_call", "name": "ask_user", "arguments": "{bad json"}]}) == ""
    assert OpenWebUIClient._ask_user_question({"output": [
        {"type": "function_call", "name": "other_tool", "arguments": "{}"}]}) == ""
