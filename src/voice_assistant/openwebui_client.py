"""HTTP client for OpenWebUI: STT, chat, TTS. Persistent connection, warmed on wake."""
import json
import logging
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

log = logging.getLogger(__name__)


class OpenWebUIClient:
    def __init__(self, cfg):
        self.base = cfg["base_url"].rstrip("/")
        self.model = cfg["model"]
        self.language = cfg.get("language", "en")
        self.headers = {"Authorization": f"Bearer {cfg['api_key']}"}
        self.client = httpx.Client(
            base_url=self.base, headers=self.headers,
            timeout=httpx.Timeout(60.0, connect=10.0),
        )
        self._stt_path = "/api/v1/audio/transcriptions"   # some builds use /api/audio/transcriptions
        # Server-side chat (docs: "Server-Side Tool Calling (API)" / Path A):
        # without chat_id+id+stream:true+session_id, OpenWebUI runs NO tools —
        # workspace-model knowledge would silently never trigger.
        self.server_chat = cfg.get("server_chat", True)
        self.server_chat_timeout = cfg.get("server_chat_timeout", 90)
        # OpenTerminal: API callers must send terminal_id explicitly — the
        # model's UI-configured terminal is NOT applied to API requests
        # (docs: Server-Side Tool Calling). Empty = no terminal tools.
        self.terminal_id = cfg.get("terminal_id", "") or None
        # Workspace tools / MCP servers: the browser UI sends the model's
        # attached tool ids in the request; raw API callers must send
        # `tool_ids` explicitly or the tools are never offered to the model
        # (docs: Server-Side Tool Calling). "auto" mirrors the UI by reading
        # meta.toolIds off the model; a list overrides; [] sends none.
        self.tool_ids_cfg = cfg.get("tool_ids", "auto")
        self._tool_ids = None          # resolved cache for "auto"
        # Feature flags sent in the chat completion payload. These OVERRIDE
        # the OpenWebUI admin panel settings for API requests — the daemon
        # must explicitly enable what it wants. Default: all enabled.
        features_cfg = cfg.get("features", {})
        self.features = {
            "code_interpreter": features_cfg.get("code_interpreter", True),
            "web_search": features_cfg.get("web_search", True),
            "image_generation": features_cfg.get("image_generation", True),
            "memory": features_cfg.get("memory", True),
        }
        # One persistent chat (kept in the OpenWebUI sidebar for reference);
        # the id survives daemon restarts via this state file.
        self._state_file = cfg.get("chat_state_file", ".speaker-chat.json")
        self._chat_id = self._load_chat_id()
        self._session_id = f"speaker-{uuid.uuid4()}"

    def _load_chat_id(self):
        try:
            return json.loads(Path(self._state_file).read_text())["chat_id"]
        except Exception:
            return None

    def _store_chat_id(self, chat_id):
        self._chat_id = chat_id
        try:
            Path(self._state_file).write_text(json.dumps({"chat_id": chat_id}))
        except Exception:
            log.warning("could not persist chat id to %s", self._state_file)

    def warm(self):
        """Fire on wake to pre-open TCP connection while the user speaks."""
        try:
            self.client.get("/api/models")
        except Exception as e:
            log.debug("warm-up failed (ok): %s", e)

    def _resolve_tool_ids(self) -> list:
        """tool_ids for the Path A payload: "auto" (default) = the model's
        attached tools (meta.toolIds — what the chat UI sends automatically);
        an explicit list overrides; [] sends none. Resolved once, cached."""
        if self.tool_ids_cfg != "auto":
            return list(self.tool_ids_cfg or [])
        if self._tool_ids is None:
            try:
                r = self.client.get("/api/v1/models/model", params={"id": self.model})
                r.raise_for_status()
                self._tool_ids = list(r.json().get("meta", {}).get("toolIds") or [])
                log.info("model %s has %d attached tool id(s): %s",
                         self.model, len(self._tool_ids), self._tool_ids)
            except Exception:
                log.exception("could not read meta.toolIds of model %s — sending no tool_ids",
                              self.model)
                self._tool_ids = []
        return self._tool_ids

    def transcribe(self, wav_bytes: bytes) -> str:
        files = {"file": ("utterance.wav", wav_bytes, "audio/wav")}
        data = {"language": self.language}
        r = self.client.post(self._stt_path, files=files, data=data)
        if r.status_code == 404:
            # retry legacy path once
            self._stt_path = "/api/audio/transcriptions"
            r = self.client.post(self._stt_path, files=files, data=data)
        r.raise_for_status()
        return r.json().get("text", "").strip()

    def chat(self, messages: list) -> str:
        if self.server_chat:
            try:
                return self._server_chat(messages)
            except Exception:
                log.exception("server-side chat failed — falling back to plain completion")
        return self.plain_chat(messages)

    def plain_chat(self, messages: list) -> str:
        """Plain completion, no server-side tool loop (Path A). For mechanical
        calls like reply compression, where tools/RAG are not wanted and the
        full loop would only add latency (up to server_chat_timeout)."""
        r = self.client.post("/api/chat/completions", json={
            "model": self.model, "messages": messages, "stream": False,
        })
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()

    # ---------- server-side chat (Path A: full tool loop incl. knowledge) ----

    def _server_chat(self, messages: list) -> str:
        """chat_id + id + stream + session_id → OpenWebUI executes the model's
        tool calls (knowledge lookup etc.) server-side; we poll the task and
        read the answer from the persistent chat record."""
        user_id, assistant_id = str(uuid.uuid4()), str(uuid.uuid4())
        ts = int(time.time())
        user_msg = {"id": user_id, "role": "user", "content": messages[-1]["content"],
                    "parentId": None, "childrenIds": [assistant_id],
                    "timestamp": ts, "models": [self.model]}
        chat_id, tail_id = self._ensure_chat(user_msg, assistant_id, ts)
        if tail_id:
            user_msg["parentId"] = tail_id     # keep the tree linear
        tool_ids = self._resolve_tool_ids()
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,                      # required: tools only run on the stream path
            "chat_id": chat_id,
            "id": assistant_id,
            "user_message": user_msg,
            "session_id": self._session_id,     # THE built-in-tools switch
            **({"terminal_id": self.terminal_id} if self.terminal_id else {}),
            **({"tool_ids": tool_ids} if tool_ids else {}),
            "background_tasks": {"title_generation": False, "tags_generation": False,
                                 "follow_up_generation": False},
            "features": self.features,
            "variables": {"{{CURRENT_DATETIME}}": datetime.now().isoformat(timespec="seconds"),
                         "{{USER_LANGUAGE}}": self.language},
        }
        r = self.client.post("/api/chat/completions", json=payload)
        r.raise_for_status()
        # OpenWebUI 0.14.3: POST returns immediately with run_ids — the
        # response is generated as a background task. Poll the chat record
        # and wait for the assistant message's `done` field to become true.
        # (The old /api/tasks/chat/{id} endpoint was removed in 0.14.x.)
        deadline = time.time() + self.server_chat_timeout
        while time.time() < deadline:
            c = self.client.get(f"/api/v1/chats/{chat_id}")
            c.raise_for_status()
            msg = c.json()["chat"]["history"]["messages"].get(assistant_id, {})
            if msg.get("done"):
                break
            time.sleep(0.4)
        content = (msg.get("content") or "").strip()
        if not content:
            # No text but a pending ask_user call: the model wants a
            # clarification answered first, and tool_approval_mode "full"
            # leaves the call pending over the API. Speak the question
            # instead of failing the turn.
            content = self._ask_user_question(msg)
        if not content:
            raise RuntimeError("empty assistant message in chat record")
        return content

    @staticmethod
    def _ask_user_question(msg: dict) -> str:
        """Question text from an ask_user function call in the message output.
        arguments is a JSON string: {"questions": [{"question": ...}, ...]}."""
        for item in msg.get("output") or []:
            if item.get("type") == "function_call" and item.get("name") == "ask_user":
                try:
                    args = json.loads(item.get("arguments") or "{}")
                except ValueError:
                    continue
                questions = [q.get("question", "").strip()
                             for q in args.get("questions") or []]
                questions = [q for q in questions if q]
                if questions:
                    return " ".join(questions)
        return ""

    def _ensure_chat(self, user_msg: dict, assistant_id: str, ts: int):
        """Return (chat_id, tail_message_id). Reuses the persistent chat;
        creates a fresh one if the stored id no longer exists."""
        if self._chat_id:
            r = self.client.get(f"/api/v1/chats/{self._chat_id}")
            if r.status_code == 200:
                history = r.json()["chat"]["history"]
                return self._chat_id, history.get("currentId")
            log.warning("stored chat %s not found (%s) — creating a new one",
                        self._chat_id, r.status_code)
        chat_id = self._create_chat(user_msg, assistant_id, ts)
        self._store_chat_id(chat_id)
        return chat_id, None

    def _create_chat(self, user_msg: dict, assistant_id: str, ts: int) -> str:
        history = {
            "currentId": assistant_id,
            "messages": {
                user_msg["id"]: user_msg,
                assistant_id: {"id": assistant_id, "role": "assistant", "content": "",
                               "parentId": user_msg["id"], "childrenIds": [],
                               "model": self.model, "modelName": self.model,
                               "modelIdx": 0, "done": False, "timestamp": ts + 1},
            },
        }
        r = self.client.post("/api/v1/chats/new", json={
            "chat": {"title": "Smart speaker", "models": [self.model], "history": history}})
        r.raise_for_status()
        return r.json()["id"]

    def synthesize(self, text: str) -> bytes:
        r = self.client.post("/api/v1/audio/speech", json={"input": text})
        r.raise_for_status()
        return r.content  # WAV/MP3 bytes
