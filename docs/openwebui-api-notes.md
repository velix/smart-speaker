# OpenWebUI API Notes

Learned from integration with OpenWebUI 0.14.3 (smallthink:3020).

## Task Polling (Current Approach)

OpenWebUI 0.14.3 removed the `/api/tasks/chat/{id}` endpoint. The current approach:

1. POST `/api/chat/completions` with `chat_id` + `id` + `stream: true` + `session_id`
2. Server returns `{"status": true, "run_ids": [...]}` immediately
3. Reply generates as a background task
4. Poll `GET /api/v1/chats/{chat_id}` every 0.4s
5. Check `messages[assistant_id].done === true`
6. Read content from `messages[assistant_id].content`

### Why `session_id` is required

`session_id` is the switch for built-in tools (web_search, code_interpreter, etc. via `features`). Without it, built-in tools are silently disabled. MCP/workspace tools (via `tool_ids`) work with or without `session_id`.

With `session_id`: background task mode, returns `run_ids`, no SSE stream on HTTP response.
Without `session_id`: SSE stream on HTTP response, but built-in tools disabled.

## Parked: SSE Streaming (Option A)

Investigated 2026-12-23. Not implemented — would require dropping `session_id`, which disables built-in tools (web_search).

If `session_id` is omitted from the payload:
- POST `/api/chat/completions` returns an SSE stream directly on the HTTP response
- Format: OpenAI-compatible `data: {"choices":[{"delta":{"content":"..."}}]}` chunks, ending with `data: [DONE]`
- `tool_ids` (MCP servers, workspace tools) still work
- `features` (web_search, code_interpreter) do NOT work — they check for `session_id`
- Reply is still saved to the chat record

Tradeoff: eliminates ~20 polling GET requests per turn and 0.4s granularity wait, but loses web_search.

## Parked: Sentinel-Based Compression (Option C)

Idea: compress each sentence as it streams from the LLM, speak compressed sentences while later sentences are still generating.

```
LLM streams → buffer until sentence boundary → send to Strata → TTS speaks → repeat
```

Potential benefit: compression runs in parallel with generation, total latency approaches max(LLM, compression) instead of LLM + compression.

Challenges:
- Cross-sentence context lost (pronouns, references)
- Strata per-request overhead (~1-2s) may negate gains for short sentences
- Sentence boundary detection on streamed chunks is non-trivial
- Barge-in handling more complex with incremental TTS

## Parked: WebSocket Streaming (Option A3)

With `session_id`, OpenWebUI streams SSE to a WebSocket identified by `session_id` instead of the HTTP response. Could connect to that WebSocket to get streaming while keeping built-in tools. Requires managing a WS connection alongside the HTTP POST. Not investigated in depth.

## Key API Discoveries

- `features` in payload OVERRIDES admin panel settings for API requests
- `tool_ids` must be sent explicitly (read from model's `meta.toolIds`)
- `session_id` is the built-in-tools switch (web_search, code_interpreter, etc.)
- `chat_id` + `id` + `stream: true` required for any tool execution
- POST returns `run_ids` immediately when `session_id` is present (background task)
- Poll `GET /api/v1/chats/{id}` → `messages[id].done` for completion
- `ask_user` function calls leave the message with empty content and pending output — extract question text from `output[].arguments`
