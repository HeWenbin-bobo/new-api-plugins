# Implementation Plan: Panel miora Media Support

**Date:** 2026-12-31
**Spec:** `docs/superpowers/specs/2026-12-31-panel-miora-media-support-design.md`
**Branch:** `feat/panel-miora-and-media-models` (local commits on this branch only; do not push, do not merge to `main`).

## Parallel implementation lanes (disjoint file ownership)

1. **Lane A — Panel plugin (`video_wb2api_panel_newapi/`)** — Executor A owns ONLY files inside `video_wb2api_panel_newapi/`:
   - `plugin.js` (v1.2.0, dual protocol `openai_video` + `openai_image` with per-protocol model claims in `meta.protocols`, moejs-safe string-only URL parsing, `panelModel` rules, multipart/JSON normalization, `immediate` image results, `credentialless` content descriptors with COS suffix allowlist, `usageProfiles` + conservative `extractUsage` / `extractUsageOnComplete` / `extractUsageOnSubmit`).
   - `package.json` (`version` → `1.2.0`, description/keywords updated, scripts unchanged `npm test` = offline `node --test tests/*.test.js`, `check` = `node --check plugin.js`).
   - `tests/plugin.test.js` (all existing applicable tests updated + comprehensive new offline tests; `globalThis.URL = undefined` coverage on all request builders/parsers; manifest/hash-contract pins updated to 1.2.0).
   - `evals/plugin_fixture.json` (official New API plugin fixture cases for `new-api plugin test`; NOT added to client ZIP).
   - `README.md`, `CHANGELOG.md` updated; `video_wb2api_panel_newapi.zip` NOT touched by Executor A (main agent rebuilds after source freeze).
   - Gate: `cd video_wb2api_panel_newapi && npm test && npm run check` exit 0; zero skipped/todo.

2. **Lane B — `jihuarst-image/` Skill** — Executor B owns ONLY files inside `jihuarst-image/`:
   - `scripts/generate.py`, `tests/test_generate.py`, `SKILL.md`.
   - Keep Jihuarst default mode behavior unchanged (all pre-existing tests pass; minimal edits only where interface signature extended with backward-compatible defaults). Python 3.9+ stdlib only.
   - `jihuarst-image.zip` NOT touched by Executor B.
   - Gate: `PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_*.py'` OK with 0 failures/errors/skips.

3. **Lane C — `jihuarst-video/` Skill** — Executor C owns ONLY files inside `jihuarst-video/`:
   - `scripts/generate.py`, `tests/test_generate.py`, `SKILL.md`.
   - Keep Jihuarst default mode behavior unchanged (existing tests pass; `--model` accepts non-empty single-token model IDs via validation, preserving explicit `--model` pinning semantics). Python 3.9+ stdlib only.
   - `jihuarst-video.zip` NOT touched by Executor C.
   - Gate: `PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_*.py'` OK with 0 failures/errors/skips.

## Main-agent integration tasks (after lanes finish)

4. Verify lane diffs and run all product offline suites + `.githooks` push-guard suite.
5. Run official New API rc.53 CLI (`calciumion/new-api:latest`) in `--network none` throwaway containers on `plugin.js` + `evals/plugin_fixture.json` (`new-api plugin lint`, `new-api plugin test`).
6. Update root `index.json` (`workbuddy-panel-video` → 1.2.0, `models`, `protocols`, `usageSchema`/`usageExamples`/`usageProfiles`, `versions[0]` sha256 of LF bytes), root `README.md`, `AGENTS.md` (Panel realm/content rules + version-scoped rc.53 test-bed notes), `docs/PROJECT_STATUS.md` milestone entry.
7. Run upstream Panel Go tests in Docker (`wb-gonode:1.26` image) relevant packages (`internal/upstream`, `internal/server`) against fixed upstream commit `f0cf9e2` as baseline confirmation (read-only source mount, copy to container `/tmp`).
8. **Independent review lanes (authoring separated from review)**:
   - `oh-my-claudecode:code-reviewer` on full diff (contracts, moejs compatibility, Python 3.9 compatibility, quota reservation integrity, backward compatibility).
   - `oh-my-claudecode:security-reviewer` on full diff (SSRF/private base trust scope, credential boundaries to COS/panel/redirects, `__fileRef` usage & size caps, error redaction, `image`/`mask`/`n` validation bypasses, ZIP safety).
   - Fix all CRITICAL/HIGH (and sensible MEDIUM) findings via executors or focused edits, then re-review fixed diff.

## Docker isolated full-chain E2E (zero real Tencent calls, zero paid credits)

Test harness location: `video_wb2api_panel_newapi/tests/docker/` (tracked source scripts for reproducibility, excluded from the 5-file client ZIP and NOT invoked by `npm test`); runtime artifacts/state only in ignored `.omc/artifacts/`.

Components on a dedicated Docker bridge network + unique names (`wbmi-e2e-<runid>-*`):
1. **Mock Tencent WorkBuddy upstream + Mock COS HTTPS server** (stdlib Python or Node):
   - Serves miora `/miora/v1/capabilities` (CN and global groups with realistic constraints from spec: resolutions, secondsRange, sizeConstraint, aspectRatios, supportedTools, flags, `default_model`), `/miora/v1/uploads` (+ presigned PUT target verifying NO business `Authorization` on PUT), `/miora/v1/tasks` (requires `Idempotency-Key`; sync image returns terminal `succeeded` + artifacts + `billing.actual_credit` string; async video returns `mmt_...` `queued` and later `succeeded` via `/miora/v1/tasks/batch-get` with `next_poll_after_ms`), plus legacy `/v2/images/generations`, `/v2/images/edits`, `/v2/videos/generations`, `/v2/videos/tasks`, `/v3/config`.
   - Serves mock COS HTTPS bytes: valid MP4 with `ftyp` (and range requests honored with 206) and valid PNG/JPEG images; records all incoming headers per request to a queryable in-memory log (exposed on test-only inspection endpoint or dumped on teardown) so tests prove COS received NO `Authorization` header.
   - Negative scenario switches (triggered by special prompt tags in synthetic payloads, never affecting normal cases): return disallowed result host (`evil.example.com`, `attacker.qq.com`, `myqcloud.com.evil.example`), return empty `data` on image, terminal `failed` video task, etc.
2. **Real Panel Go server container** (`wb2api` binary built from pinned upstream `f0cf9e2` inside `wb-gonode:1.26`):
   - Config: `listen: 0.0.0.0:7863`, non-weak random test `api_key`, `cn.chat_base`/`cn.billing_base` and `global.chat_base`/`global.billing_base` → mock upstream URL, `global.enabled: true`, `upstream.miora_media_enabled: true`, scheduled tasks/auto-update/probe loops disabled per `config.example.json` keys, `auth_dir` with 1 synthetic CN account (`workbuddy-cn.json`, `domain: "www.workbuddy.cn"`) and 1 synthetic global account (matching global domain) with fake far-future tokens.
3. **Isolated New API rc.53 container** (`calciumion/new-api:latest`, fresh pulled image ID):
   - Own host port `127.0.0.1:<dynamic-port>`, own named volume or container-local SQLite, `SESSION_SECRET`/`CRYPTO_SECRET` test env if required, never sharing `new-api-slave` network, DB, users, tokens.
   - Initialize root admin / use local bootstrap token via isolated API/SQLite on that container's DB only; set user/token group `default` with synthetic quota; disable `fetch_setting.enable_ssrf_protection` ONLY in this isolated instance if needed for private mock COS host resolution (record exact setting and reason).
   - Test custom marketplace source install from served `index.json` (served by a tiny static HTTP server in the harness pointing at committed branch files) → verify sha256 checked, moejs compiled, plugin active; also verify tampered sha256 in index is rejected.
   - Type 61 channel bound to `workbuddy-panel-video`, Base URL `http://<panel-container>:7863`, group `default`; test model configuration (exact `meta.models` and subset — record actual rc.53 behavior in test report and docs/AGENTS notes).
4. **Full assertion matrix through New API**:
   - Video all declared `VIDEO_MODELS` (8) via `POST /v1/videos` → poll `GET /v1/videos/{publicId}` → `SUCCESS` with public `id` (not `mmt_...`) and no leaked raw URL array in render → `GET /v1/videos/{publicId}/content` MP4 bytes with `ftyp` check → `GET /v1/tasks/{publicId}/artifacts` + `/artifacts/video/content` download. Also negative `409` before ready on a still-queued task.
   - Video multipart `input_reference` file upload via New API `/v1/videos` (multipart) → prove Panel miora received uploaded `first_frame` file_key in `/miora/v1/tasks` params (reference image not dropped!). Also JSON `image` / `input_reference.image_url` / `input_reference` string cases, `seconds` int, `resolution`/`aspect_ratio` pass-through, legacy model with `cn:` prefix and `global:` pass-through, channel `model_mapping` alias test (`ctx.upstreamModel` used for Panel, origin alias preserved in New API response `model`).
   - Image all declared `IMAGE_MODELS` (8) via `POST /v1/images/generations` → HTTP 200 `data` length 1, `created` present; verify `b64_json` variant returns decodable PNG/JPEG signature; verify `other.image_count` / billing facts settled per rc.53 task billing (inspect consume logs / quota delta).
   - Image `POST /v1/images/edits` via plugin route: JSON `image` string/array, multipart single `image` file, multipart multiple `image[]` files (converted to JSON `image` array — verify N refs reached Panel), `mask` multipart on `hunyuan-image-alpha-edit` routed to legacy `/v2/images/edits` with `mask` present (verify mock legacy body).
   - Negative/pre-submit validation matrix: image `n:2` and `n:"2"` rejected before upstream; `mask` with miora model rejected before `/miora/v1/tasks` submit (assert mock upstream task-submit counter unchanged); `seconds:5.5` rejected; unsupported `complexity`/`svg`/`frame_count` on image rejected; missing `prompt` rejected; non-`b64_json` miora mask rejection from real Panel verified when bypassing plugin client check or direct Panel call to confirm upstream baseline behavior too.
   - Artifact security negative matrix: prompt tag instructs mock Panel/COS result URL on `https://evil.example.com/...`, `https://attacker.qq.com/...`, `https://bucket.myqcloud.com.evil.example/...` → plugin `contentUrl()` rejects; verify `GET /content` returns non-2xx error and zero connections reached attacker host, and COS mock log contains no Authorization header.
   - Auth/billing negatives: bad New API token → 401; model claimed by plugin without eligible enabled channel → 503 `model_not_found` (version-scoped observation recorded); insufficient quota on paid reservation → 403/pre-consume failure and zero upstream submission; upstream terminal failure task → task `FAILURE`, reservation refunded per host policy (record exact quota delta behavior, never fake refund claim).
5. **Skills E2E against the real running Panel container** (and also through New API endpoints where compatible):
   - Run real `jihuarst-image` and `jihuarst-video` production scripts (`scripts/generate.py` via CLI subprocess with `--base-url http://127.0.0.1:<panel-port> --gateway panel` using temp fake `config.json` — never real local configs!) covering: miora text-to-image, miora image edits (single & multi ref JSON), legacy `hunyuan-image-alpha-edit` mask edits, `midjourney-v8.2` 720P constraint + invalid size rejection, miora `minimax-h3` text-to-video and `-r` first-frame video (proving `image` field carries ref), `--last-image` / `--reference-image` mutual exclusion negatives, `n=2` pre-request rejection, cross-origin COS download delivery via test-scoped `allow_private=True` openers (documented fixture boundary: production connection classes/redirects/format validators unchanged, only private-IP resolution allowed for loopback mock COS; public-IP SSRF rejection under default openers proven separately in offline tests), and through New API rc.53 (`jihuarst-image` → New API `/v1/images/*` with New API token; `jihuarst-video` → New API `/v1/videos` with New API token — record compatibility and any protocol differences honestly).
6. **Teardown**: `docker rm -f` ONLY containers whose names start with this run's unique prefix, `docker network rm` only this run's network, `docker volume rm` only this run's volumes; kill only PIDs this runner started. Verify `docker ps` still shows pre-existing `new-api-slave` running untouched.

## Packaging, credential audit, and local commits

9. Rebuild the 3 client ZIPs from explicit allowlists (entry paths flat relative to owning product dir, exact 5/4/4 entry sets). Verify CRC, source blob parity (intended Git blob bytes — stage source first and compare `git show :<path>` blobs), clean-extraction offline tests (Panel `npm test`, both Skills Python unittest with fake configs), nested-archive/unsafe-path scan, and exact non-empty local credential value scan (0 matches, non-zero files/blobs scanned asserted).
10. Re-run full offline suites (all 10 products + `.githooks` 40 tests), official CLI lint/fixture in rc.53 container, `index.json` JSON & LF sha256 parity, `git diff --check`, and staged sensitive-data review.
11. Local commits on `feat/panel-miora-and-media-models` (Conventional Commits with reason, behavior changes, verification and limitations in body; source vs regenerated ZIP artifacts in separate commits per AGENTS.md). Include `.gitignore` `.superpowers/` rule appropriately (e.g. small `chore:` commit or folded into repo maintenance commit with clear body) and `docs/PROJECT_STATUS.md` updated milestone. Do NOT push or merge. Verify `git log` and clean `git status` on branch (ignored local files remain ignored in place), and verify DOCX still untracked/ignored at root.
