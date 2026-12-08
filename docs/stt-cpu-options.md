# CPU-only STT server options (research, 2026-12-06)

Goal: a pullable Docker image for app_server or gpu-machine, CPU-only, with
transcription latency comparable to gemma4:e4b (warm ~0.29-0.38 s on the
8-utterance corpus), actively maintained. The earlier suggestion
("Systran image") was invalid: `systran/faster-whisper` does not exist on
Docker Hub, `fedirz/faster-whisper-server` is archived (redirects to
speaches), and the HF repo `Systran/faster-whisper-large-v3-turbo` now
returns 401 (gated/removed).

## Option 1 (recommended): speaches — faster-whisper (CT2) behind an OpenAI-compatible API

- Image: `ghcr.io/speaches-ai/speaches:latest-cpu` (documented CPU tag in
  `docs/installation.md`; compose.cpu.yaml exists). Port 8000 inside the
  container; HF cache volume at `/home/ubuntu/.cache/huggingface/hub`.
  amd64/arm64. MIT license.
- Activity: repo `speaches-ai/speaches` pushed 2026-12-06 (same day as this
  research); releases v0.9.0-rc.3 (2025-12-27) and earlier; 3.8k stars. It is
  the official successor of the archived fedirz server (the old repo
  redirects here). Not abandoned.
- API: `POST /v1/audio/transcriptions`, form fields (from the repo's
  `docs/openapi.json`): `file, model, language, prompt, response_format,
  temperature, timestamp_granularities, stream, hotwords,
  without_timestamps`. `response_format=json` (default) returns
  `{"text": ...}`. `prompt` (whisper initial_prompt) and `hotwords` are
  supported, so the vocabulary-hints mechanism in `stt.whisper.hints` drops
  in unchanged — this is the `WhisperSTT` client already in this repo, no
  code change needed. No `vad_filter` field in this schema (VAD would be a
  server-side config).
- Model: any HF CT2 repo id can be sent per request in `model`. Official
  `Systran/faster-whisper-large-v3-turbo` is 401 now; public mirror:
  `deepdml/faster-whisper-large-v3-turbo-ct2` (fp16 weights, model.bin
  1.62 GB; quantized to int8 at load via the server compute-type config).
  Smaller/faster alternative still public: `Systran/faster-distil-whisper-large-v3`.
- Expected latency on 4 vCPU: large-v3-turbo int8 ~0.4-0.8 s per short
  utterance (whisper-base on the same class of box measured 1.91 s mean),
  i.e. within ~2x of gemma4:e4b warm 0.32 s. Confirm with
  `scripts/stt-ab-test.py compare`.
- Run (example; pick a free host port — 8000 is commonly taken):

  ```bash
  docker run -d --name speaches \
    -p <free-host-port>:8000 \
    -v /home/velix/speaches-hf-cache:/home/ubuntu/.cache/huggingface/hub \
    --restart unless-stopped \
    ghcr.io/speaches-ai/speaches:latest-cpu
  ```

  Model/compute settings go in the container env per
  `docs/configuration.md` (nested `WhisperConfig`, e.g.
  `WHISPER__MODEL`, `WHISPER__COMPUTE_TYPE=int8`,
  `WHISPER__INFERENCE_DEVICE=cpu`); the per-request `model` field also
  works. First request downloads the model (~1.6 GB); `/health` is the
  healthcheck.

## Option 2: whisper.cpp (different implementation, fastest CPU whisper)

- Repo `ggml-org/whisper.cpp`: MIT, 56k stars, commits as of 2026-12-01.
- Image: `ghcr.io/ggml-org/whisper.cpp:main` (amd64; the docker workflow
  publishes only `main*` tags now — `main`, `main-cuda`, `main-vulkan`, …;
  the CPU build is `main`). Run the `whisper-server` binary inside.
- Model: HF `ggerganov/whisper.cpp` — `ggml-large-v3-turbo-q8_0.bin`
  (874 MB) or full `ggml-large-v3-turbo.bin` (1.6 GB).
- API: `POST /inference` (multipart), JSON response contains `text`
  (OpenAI-whisper-like shape). NOT `/v1/audio/transcriptions` — needs a
  small client change (path + form params) versus the current `WhisperSTT`.
- Latency: turbo q8_0 on 4 threads is among the fastest CPU whisper
  paths; expected to meet or beat gemma warm 0.32 s on short clips.

## Option 3 (non-faster-whisper model): NVIDIA Parakeet TDT 0.6B v3

- HF `nvidia/parakeet-tdt-0.6b-v3` (public, license CC-BY-4.0 — attribution
  required, commercial OK; not Apache). NeMo repo `NVIDIA-NeMo/Speech`
  pushed 2026-12-06.
- TDT models are designed for real-time; typically faster than
  large-v3-turbo at similar accuracy on short clips.
- Serving: no clean single public image with an OpenAI API. Options:
  sherpa-onnx runtime (`k2-fsa/sherpa-onnx`, pushed 2026-12-05, Apache-2.0)
  with ONNX exports, or NVIDIA NeMo microservices from nvcr.io (heavy,
  NGC account). A small custom server/adapter is needed either way.
- Use only if whisper turbo misses the latency target.

## Option 4: Moonshine (moonshine-ai)

- Repo `moonshine-ai/moonshine` (moved from UsefulSensors), commits
  2026-11; HF models under `moonshine-ai` (`moonshine-tiny`, `-base`,
  streaming variants). Tiny/base are edge-CPU-oriented and very fast, but
  English-command-focused with lower general-sentence accuracy than
  whisper turbo. No official server image; needs custom ONNX glue.

## Option 5: Vosk (Kaldi-based, classic CPU ASR)

- Repo `alphacep/vosk-api` pushed 2026-12-02, Apache-2.0. Very fast, small
  models (e.g. vosk-model-small-en-us ~40 MB, downloaded from
  alphacephei.com, not HF). No official Docker Hub image anymore
  (`alphacep/vosk-server` not found; community images only). Accuracy below
  whisper on general speech. Fallback only.

## Deployed 2026-12-06 (gpu-machine, CUDA)

Final setup: `latest-cuda-12.6.3` via `compose.gpu.yaml` in the NAS appdata
stacks dir, `WHISPER__INFERENCE_DEVICE=cuda`, `WHISPER__COMPUTE_TYPE=int8`,
`WHISPER__TTL=-1` (this pinned build reads `whisper.ttl`, NOT the top-level
`STT_MODEL_TTL`; set both), GPU reservation via compose `deploy.resources`.
Model `deepdml/faster-whisper-large-v3-turbo-ct2` preloaded with
`POST /api/ps/{model}`. Results on the 8-utterance corpus: 8/8 correct,
mean 0.49 s (0.43-0.55 s), speaches process ~1.2 GB VRAM resident (peak
~2.6 GB during encode when the GPU was crowded; fits with ease when free).
gemma4:e4b reference: 0.32 s warm, 6-of-8. So the speed bar is met and VRAM
stays small. LAN was renumbered to 192.168.10.0/24 the same day — gpu-machine
and app_server keep their hostnames; see config.yaml for current endpoints.
Re-run `scripts/stt-ab-test.py compare` under varying GPU load to characterize
latency/contention behavior of the GPU setup. Measured 2026-12-06/08 on the
corpus (8 utterances, all correct both runs):

- GPU mostly free (9 GB free): mean 0.35 s (0.29-0.42 s)
- GPU busy (92-95 % util, 3.2 GB free, ornith:9b + kokoro resident): mean
  0.52 s (0.47-0.66 s) — still 8/8, no OOM
- gemma4:e4b (ollama, 9.6 GB) under the same busy conditions could not load
  at all (read timeout after minutes) — the whisper setup degrades gracefully
  where gemma fails hard.
- With ornith:9b kept resident on the GPU (5.6 GB VRAM, as intended for
  graphify) and the GPU at 88-98 % util: two corpus runs, 8/8 correct both,
  mean 0.53 s and 0.48 s (max 0.66 s), no OOM, VRAM stable (speaches holds
  ~1.2 GB, ornith untouched). Coexistence confirmed.

## Deployment on this homelab (app_server, 2026-12-06)

Host: `app_server` (4 vCPU; keeps gpu-machine free for GPU work). Portainer
occupies 8000 there, so the container publishes host port 8070 → container
8000. A hand-written compose file on the box is preferred over Portainer's
stack-from-URL: the upstream `compose.yaml` binds 8000 and creates a
root-owned named volume, which the uid-1000 container user cannot write to.

`compose.yaml` lives on the NAS mount (the valuable artifact — see
"Disposability" below), e.g. `/mnt/nas-stt/speaches/compose.yaml`; the model
cache stays on local disk:

```yaml
services:
  speaches-stt:
    image: ghcr.io/speaches-ai/speaches:latest-cpu
    container_name: speaches-stt
    restart: unless-stopped
    ports:
      - "8070:8000"            # 8000 is Portainer on app_server
    environment:
      WHISPER__INFERENCE_DEVICE: cpu     # WHISPER__* nested env, per docs/configuration.md
      WHISPER__COMPUTE_TYPE: int8
      WHISPER__CPU_THREADS: "4"
      STT_MODEL_TTL: "-1"    # never unload the model from RAM — explicit, so a
                             # default change upstream can't reintroduce per-turn
                             # cache reads (critical if the cache is on CIFS)
      # no WHISPER__MODEL: the model is chosen per request (stt.whisper.model)
    volumes:
      # bind mount, not a named volume: named volumes are root-owned and the
      # container runs as uid 1000 (ubuntu). Requires `id -u` == 1000 on the host.
      - /home/velix/speaches-hf-cache:/home/ubuntu/.cache/huggingface/hub
    healthcheck:
      test: ["CMD", "curl", "--fail", "http://127.0.0.1:8000/health"]
      interval: 30s
      timeout: 10s
      retries: 3
      start_period: 10s
```

Steps on app_server (NAS share mounted at `/mnt/nas-stt`, e.g. fstab entry
with `_netdev`, plus `RequiresMountsFor=/mnt/nas-stt` in a docker.service
drop-in so Docker starts after the mount):

```bash
id -u                                   # must be 1000, else chown the cache dir once
mkdir -p /home/velix/speaches-hf-cache   # local model cache (disposable)
mount | grep nas-stt                     # compose file lives here: /mnt/nas-stt/speaches/compose.yaml
ss -ltn | grep -E ':(8000|8070)'        # 8000 = Portainer; pick another host port if 8070 is taken
docker pull ghcr.io/speaches-ai/speaches:latest-cpu
cd /mnt/nas-stt/speaches && docker compose up -d
docker logs -f speaches-stt             # first request downloads the model (~1.6 GB)
# warm-up (model download + load can take minutes):
curl --max-time 900 -X POST http://127.0.0.1:8070/v1/audio/transcriptions \
  -F file=@/path/to/u01.wav \
  -F model=deepdml/faster-whisper-large-v3-turbo-ct2 -F language=en
curl http://127.0.0.1:8070/health
```

Client side: `stt.whisper` in config.yaml already points at
`http://<app_server>:8070/v1` with that model; `WhisperSTT` posts
`/v1/audio/transcriptions` with model/language/prompt/hotwords — all declared
form fields of current speaches. The client also sends `vad_filter=true`,
which speaches simply ignores (not a declared field; VAD is built in
server-side via silero on every request in current speaches). Validate with
`scripts/stt-ab-test.py compare` over `stt-corpus/`, then flip
`stt.engine: "whisper"`. Image updates via `docker compose pull && docker
compose up -d` keep the bind-mounted model cache; the model re-downloads only
if the HF repo revision changed.

### Model cache on a NAS (CIFS) instead of local disk

Disposability: the image is re-pullable from ghcr.io and the model + HF cache
under `/home/ubuntu/.cache/huggingface/hub` are re-downloadable from HF — all
losable without issue (cost: download time + first-load latency only). The
only hand-written artifact is the compose file (plus any env_file containing
secrets — keep those out of NAS/git or protect them). So NAS (or better, a
private git repo) is for the compose file; the cache location only affects
speed and availability, not durability.

Works: mount the share on the host (systemd mount unit or fstab with
`_netdev`), bind-mount the path into the container, and mount with
`uid=1000,gid=1000,dir_mode=0775,file_mode=0664` (container runs as uid 1000).
Caveats, from this homelab's own incident history:

- Set `STT_MODEL_TTL=-1` (never unload the model). Default ttl is 300 s, which
  would re-read the 1.6 GB model from CIFS on every post-idle turn
  (gpu-machine measured 43 s cold load for 9.6 GB from NAS CIFS).
- HF cache uses file locks; CIFS oplocks are flaky. Never point two hosts at
  the same cache path — use one subdir per host on the share.
- If the share drops, model load fails mid-turn (no daemon fallback). Make
  docker wait for the mount: `systemctl edit docker` →
  `[Unit]` `RequiresMountsFor=/mnt/nas-stt`, plus the mount-retry/watchdog
  timers pattern from the littlewyse CIFS incident (2026-12-03).
- Default recommendation: compose file on NAS is fine; keep the 1.6 GB model
  cache on local disk unless that disk is tight, then rsync to NAS as backup.

## Measured on this homelab (app_server, 2026-12-06, speaches latest-cpu deployed at /mnt/cifs/appdata/stacks/speaches)

- Container healthy; env/ports/bind-mount as in the compose above; CIFS mounts fine.
- **Preload requirement (current speaches)**: transcription 404s with "not installed
  locally" until the model is downloaded. `POST /v1/models/{id}` works but first
  lists the whole HF registry (slow); faster: `POST /api/ps/{id}` downloads from HF
  directly AND loads into RAM (62 s for the 1.6 GB turbo model here). After the
  first download, later requests auto-load from the persistent cache.
  Client should handle the 404 by calling `POST /api/ps/{model}` then retrying.
- GUI errors seen are UI-tab only, not API-path: Audio Chat tab spams
  `APIConnectionError` because `chat_completion_base_url` defaults to
  `http://localhost:11434/v1` (nothing there in-container; set
  `CHAT_COMPLETION_BASE_URL` to the real LLM endpoint if that tab is wanted);
  `Value 0 is less than minimum 8000` is a gradio field validation quirk; the
  streaming tab's SSEError (got application/json) is an upstream UI quirk. The
  GUI's own transcribe attempts got 422 (empty model dropdown) / 404 (model not
  installed) for the reasons above.
- A/B over stt-corpus (results-20261206-202724.md): C whisper turbo int8 = 8/8
  succeeded, **8/8 transcripts correct** (beats gemma 6/8 and whisper-base 5/8 on
  2026-11-01), but mean latency **12.64 s** on app_server (Intel Broadwell 4
  vCPU, no AVX512/VNNI — CT2 int8 is slow there; whisper-base was 1.91 s on the
  same box, turbo is ~10x bigger). gemma warm on GPU was 0.41-0.6 s. So
  large-v3-turbo does NOT meet the speed bar on Broadwell-class CPUs; gpu-machine
  (i7-6950X, 8c, also Broadwell) would only be ~2x better. Options: smaller model
  (base ~1.9 s known, distil-small.en), whisper.cpp q8_0 (GGML AVX2 int8 path is
  usually much faster than CT2 int8 on pre-VNNI CPUs), compute_type int8_float16
  test, or parakeet-tdt-0.6b ONNX via sherpa-onnx.
- `STT_MODEL_TTL=-1` confirmed working: model stays in RAM (1.78 GiB), per-turn
  cost is pure inference.

## GPU backend + VRAM budget (speaches on gpu-machine, RTX 4070 12 GB)

- CUDA image exists and is current: `ghcr.io/speaches-ai/speaches:latest-cuda-12.6.3`
  (also `latest-cuda`, `latest-cuda-12.4.1`). GPU access via compose
  `deploy.resources.reservations.devices` (driver nvidia, capabilities [gpu]) —
  see upstream `compose.cuda.yaml`. Device config: `WHISPER__INFERENCE_DEVICE`
  is `Literal["cpu","cuda","auto"]`; set `cuda` explicitly.
- VRAM is dominated by model weights, loaded fully at model-load time; short-clip
  activations are tiny and there is no dynamic growth for non-streaming requests.
  Fixed CUDA context/cuDNN workspace ≈ 0.3-0.5 GB. So peak ≈ weights + ~0.5 GB:

  | model | params | fp16 weights | int8 weights | fp16 peak | int8 peak |
  |---|---|---|---|---|---|
  | large-v3-turbo | 809M | 1.62 GB | 0.81 GB | ~2.0 GB (borderline) | ~1.1-1.4 GB OK |
  | distil-large-v3 | 756M | 1.51 GB | 0.76 GB | ~1.9 GB (borderline) | ~1.1 GB OK |
  | large-v3 | 1.55B | 3.1 GB | 1.55 GB | over 2 GB | ~1.9 GB borderline |
  | medium / small | 769M / 244M | 1.54 / 0.49 GB | 0.77 / 0.25 GB | — | ~1.1 / ~0.7 GB |

- For a hard <=2 GB VRAM guarantee: **large-v3-turbo with `WHISPER__COMPUTE_TYPE:
  int8` on cuda** (~1.1-1.4 GB peak). Do not use fp16 turbo (≈2 GB + context,
  borderline). gpu-machine currently has 4.7 GB free (ornith:9b 5.5 GB + kokoro
  0.8 GB in use of 12.3 GB), so it fits. On a 4070, turbo int8 runs ~0.05-0.2 s
  per short clip — beats gemma4:e4b's 0.32 s while using ~1 GB instead of 9.6 GB.
- Keep `STT_MODEL_TTL: "-1"` so the model stays loaded (no unload/reload churn).
- Empirical check after deploy: `nvidia-smi --query-compute-apps=pid,used_memory`
  during an inference request.
- Measured on gpu-machine 2026-12-06 (turbo int8, CUDA): model **resident
  ≈ 1.2 GB** (under the 2 GB budget), but the **transient encode peak pushed
  the process to ≈ 2.6 GB** and OOM'd while the GPU had < 1.3 GB free
  (Skyrim 2.2 GB + ollama/ornith 5.8 GB + kokoro 0.8 GB in use). So plan for
  ~2.6 GB peak with turbo on CUDA, not 1.4 GB; with the GPU otherwise idle
  (4.7 GB free) it fits comfortably.

## gpu-machine deployment findings (2026-12-06, latest-cuda-12.6.3)

- `POST /api/ps/{model}` downloads via faster-whisper's allow_patterns
  (config/model.bin/tokenizer/vocabulary — **no README.md**) and returns 201,
  but transcription then 500s with "model repository does not contain a valid
  model card": this build validates the cached repo's README card
  (library_name=ctranslate2 + asr tag) before transcribing. Fix: re-download via
  the registry so README.md lands in the cache —
  `DELETE /v1/models/{id}` then `POST /v1/models/{id}` (the POST first lists the
  whole HF registry, slow, then downloads all files). Quick alternative: drop
  the README into the snapshot dir inside the container (see below).
- This pinned cuda-12.6.3 build reads the model TTL from `WHISPER__TTL`
  (whisper.ttl, default 300) — the top-level `STT_MODEL_TTL` env is NOT wired in
  this build, so a model loaded via /api/ps unloads after 5 min idle
  (`/api/ps` goes empty). Keep it resident with `WHISPER__TTL: "-1"` in the
  compose (set both env vars; newer master builds use STT_MODEL_TTL).
- Quick README fix without the slow registry listing:
  `docker exec speaches-stt sh -c 'S=$(ls -d /home/ubuntu/.cache/huggingface/hub/models--deepdml--faster-whisper-large-v3-turbo-ct2/snapshots/*/); curl -sL https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2/raw/main/README.md -o "$S/README.md"'`

## Reply compression via resident ornith:9b (2026-12-08)

With `stt.engine: "whisper"` there is no warm LLM STT model to also compress
over-budget replies, so `stt.whisper.compress` points at the always-resident
`ornith:9b` on gpu-machine's ollama (native `/api/chat`, `think:false`,
`keep_alive:-1`, `num_predict: 256`, `stop: <|im_end|>`).

Gotcha (measured 2026-12-08): `options.num_ctx` is an ollama RUNNER option.
The batch extraction job on the same model uses `num_ctx: 32768`; any other
client using the ollama default (4096) makes the server tear down and reload
the whole model per request (`reloading model — reason="runner options
changed"`, 7 reloads in 7 min, plus aborted loads). The compress path must
send the same `num_ctx: 32768`. Sampling options (num_predict, stop, seed,
temperature) are per-request and do not trigger reloads. Never set
`temperature: 0` on ornith — it repetition-loops to the output cap; the
Modelfile default 0.6 stops cleanly.

Measured on the Pi (production `_make_stt` path): correct 1-2-sentence
compression, 31.6 s while the GPU was 93% busy with the extraction job
(queued behind it on the single runner — no reload), vs 68-109 s before the
num_ctx fix (reload thrash). Idle-GPU single calls are a few seconds.

## Sources

- github.com/speaches-ai/speaches (pushed_at, releases, README, docs/installation.md, docs/openapi.json, compose.cpu.yaml)
- ghcr.io/speaches-ai/speaches tag list (latest-cpu, 0.8.0-rc.1-cpu, …)
- github.com/ggml-org/whisper.cpp (commits 2026-12-01, MIT, examples/server/README.md + server.cpp routes, .github/workflows/docker.yml tag matrix)
- huggingface.co/ggerganov/whisper.cpp (ggml-large-v3-turbo-q8_0.bin 874 MB)
- huggingface.co/nvidia/parakeet-tdt-0.6b-v3 (public, CC-BY-4.0)
- github.com/NVIDIA-NeMo/Speech, github.com/k2-fsa/sherpa-onnx (activity)
- github.com/moonshine-ai/moonshine, huggingface.co moonshine-ai org
- github.com/alphacep/vosk-api; hub.docker.com search (no official vosk-server image)
- Docker Hub / GHCR checks: `systran/faster-whisper` not found; `fedirz/faster-whisper-server` archived; HF `Systran/faster-whisper-large-v3-turbo` -> 401; mirror `deepdml/faster-whisper-large-v3-turbo-ct2` -> 200
