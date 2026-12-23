# OpenWebUI API Notes

These notes were learned from an integration with OpenWebUI 0.14.3 (smallthink:3020).

## Task Polling (Current Approach)

The `/api/tasks/chat/{id}` endpoint was removed in OpenWebUI 0.14.3. The current approach:

1. A POST is sent to `/api/chat/completions` with `chat_id` + `id` + `stream: true` + `session_id`
2. `{"status": true, "run_ids": [...]}` is returned immediately by the server
3. The reply is generated as a background task
4. `GET /api/v1/chats/{chat_id}` is polled every 0.4s
5. `messages[assistant_id].done === true` is checked
6. Content is read from `messages[assistant_id].content`

### Why `session_id` is required

`session_id` is the switch for built-in tools (web_search, code_interpreter, etc. via `features`). Without it, built-in tools are silently disabled. MCP/workspace tools (via `tool_ids`) work with or without `session_id`.

With `session_id`, background task mode is used. `run_ids` are returned. No SSE stream appears on the HTTP response. Without `session_id`, an SSE stream appears on the HTTP response. Built-in tools are disabled in that case.

## Parked: SSE Streaming (Option A)

This was investigated on 2026-12-23. It was not implemented. It would require dropping `session_id`, which disables built-in tools (web_search).

If `session_id` is omitted from the payload:

- An SSE stream is returned directly on the HTTP response by the POST to `/api/chat/completions`
- The format is OpenAI-compatible `data: {"choices":[{"delta":{"content":"..."}}]}` chunks, ending with `data: [DONE]`
- `tool_ids` (MCP servers, workspace tools) still work
- `features` (web_search, code_interpreter) do NOT work. They check for `session_id`
- The reply is still saved to the chat record

Tradeoff: ~20 polling GET requests per turn and the 0.4s granularity wait are eliminated, but web_search is lost.

## Parked: Sentinel-Based Compression (Option C)

Idea: each sentence is compressed as it streams from the LLM. Compressed sentences are spoken while later sentences are still generating.

```
LLM streams → buffer until sentence boundary → send to Strata → TTS speaks → repeat
```

Potential benefit: compression runs in parallel with generation. Total latency approaches max(LLM, compression) instead of LLM + compression.

Challenges:

- Cross-sentence context is lost (pronouns, references)
- Strata per-request overhead (~1-2s) may negate gains for short sentences
- Sentence boundary detection on streamed chunks is non-trivial
- Barge-in handling is more complex with incremental TTS

## Parked: WebSocket Streaming (Option A3)

With `session_id`, SSE is streamed by OpenWebUI to a WebSocket identified by `session_id` instead of the HTTP response. A connection to that WebSocket could provide streaming while built-in tools are kept. Managing a WS connection alongside the HTTP POST is required. This was not investigated in depth.

## Key API Discoveries

- `features` in the payload OVERRIDES admin panel settings for API requests
- `tool_ids` must be sent explicitly (read from model's `meta.toolIds`)
- `session_id` is the built-in-tools switch (web_search, code_interpreter, etc.)
- `chat_id` + `id` + `stream: true` are required for any tool execution
- `run_ids` are returned immediately by the POST when `session_id` is present (background task)
- `GET /api/v1/chats/{id}` → `messages[id].done` is polled for completion
- `ask_user` function calls leave the message with empty content and pending output. Question text is extracted from `output[].arguments`
