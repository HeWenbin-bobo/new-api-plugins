# Panel stable media refresh Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Update the Panel Task Plugin and both Jihuarst Skills against Panel `803bdb7` and New API `v1.0.0`, verify all declared behavior offline and in isolated Docker, then perform exactly four approved live image/video cases without exposing real credentials.

**Architecture:** Keep the existing dual-protocol Task Plugin and the two independent Python 3.9 standard-library Skills. Make evidence-driven, test-first changes, use a compiled Panel with synthetic upstreams for full integration, and keep all real-account conversion/execution in a separate secret-safe local path owned by the main agent.

**Tech Stack:** ECMAScript Task Plugin API v1/moejs, Python 3.9 stdlib, Node `node:test`, Python `unittest`, Go 1.26, Docker, New API `v1.0.0`, wb2api Panel `803bdb7`.

## Global Constraints

- Work only on branch `feat/panel-stable-media-refresh`; preserve all ten product directories and exact client ZIP allowlists.
- Panel upstream is `803bdb71b4c72b5633501d68cad193a2323dcab8`; New API is `v1.0.0`, revision `6c4073c5522ea6324d5933aa2bce558573e1deda`.
- Preserve Jihuarst defaults and existing Panel routing. `cn:`/`global:`/`miora:` remain verbatim; only known bare legacy models receive `cn:`; `ctx.upstreamModel || ctx.model` is authoritative.
- No real credentials in offline tests, logs, commits, Docker release images, public documents or subagent prompts. Never call Panel non-dry-run import with the supplied authorization archive.
- Live scope is exactly: `global:gpt-image-2.6-sunburst-f`, `global:pixverse-video-v7-f`, `global:hy-image-3.5-official`, `global:minimax-h3`, one case each. No cross-model paid fallback or resubmission after task creation/uncertain submission.
- Every commit includes a detailed body: concrete changes, rationale, commands/counts, remaining limitations. Do not push or merge without explicit authorization.

---

### Task 1: Lock baselines and create regression tests for global default selection

**Files:**
- Modify: `jihuarst-image/tests/test_generate.py`
- Modify: `jihuarst-video/tests/test_generate.py`
- Modify: `jihuarst-image/SKILL.md`
- Modify: `jihuarst-video/SKILL.md`
- Modify: `video_wb2api_panel_newapi/tests/docker/README.md`

**Interfaces:**
- Consumes: existing `PANEL_MODELS`, `PANEL_EDIT_MODELS`, `PANEL_MODELS` in the Video Skill, and `_build_submit_request(..., mode="panel")`.
- Produces: explicit international models in the default Panel chains plus documentation that `--model` restricts execution to one model.

- [ ] **Step 1: Write failing tests for the international default candidates and strict explicit selection**

Add to the Image Skill tests:

```python
def test_panel_default_chains_include_global_candidates(self) -> None:
    expected_generation = [
        "global:hy-image-3.5-official", "hy-image-3.5-official", "hy-image-3.5",
        "global:nano-banana-3", "nano-banana-3", "global:midjourney-v8.2",
        "midjourney-v8.2", "global:gpt-image-2.6-sunburst-f",
        "gpt-image-2.6-sunburst-f", "hunyuan-image-alpha",
    ]
    self.assertEqual(expected_generation, self.module.PANEL_MODELS)
    self.assertNotIn("global:hy-image-3.5", self.module.PANEL_MODELS)
```

Add to the Video Skill tests:

```python
def test_panel_default_chain_has_global_miora_candidates_and_explicit_model_is_strict(self) -> None:
    self.assertEqual([
        "global:minimax-h3", "minimax-h3", "minimax-video-h3", "kling-video-v3",
        "global:wan-3.0", "wan-3.0", "global:custom-model-happywan",
        "custom-model-happywan", "global:custom-model-happywan-prime",
        "custom-model-happywan-prime", "global:seedance-2.5", "seedance-2.5",
        "global:pixverse-video-v7-f", "pixverse-video-v7-f",
    ], self.module.PANEL_MODELS)
    for model in ("global:minimax-h3", "global:pixverse-video-v7-f"):
        request = self.module._build_submit_request(
            "http://127.0.0.1:7863", model, "synthetic bird", "test-key", 4,
            None, None, mode="panel",
        )
        self.assertEqual(model, json.loads(request.data)["model"])
```

Do not add a `global:` legacy fallback to the Jihuarst chain. Default Panel selection may still choose CN when a bare miora ID has no matching global account; never claim that bare IDs guarantee international routing.

- [ ] **Step 2: Run the new tests and verify they fail for missing candidates**

Run from the owning Skill directories:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python -m unittest tests.test_generate.GenerateTests.test_panel_default_chains_include_global_candidates -v
PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python -m unittest tests.test_generate.GenerateTests.test_panel_default_chain_has_global_miora_candidates_and_explicit_model_is_strict -v
```

Expected: FAIL because the default constants lack the explicit global candidates; explicit `_build_submit_request` cases already pass.

- [ ] **Step 3: Implement only the constants and documentation needed by the tests**

Update the Image Skill lists in this order:

```python
PANEL_MODELS = [
    "global:hy-image-3.5-official", "hy-image-3.5-official", "hy-image-3.5",
    "global:nano-banana-3", "nano-banana-3", "global:midjourney-v8.2",
    "midjourney-v8.2", "global:gpt-image-2.6-sunburst-f",
    "gpt-image-2.6-sunburst-f", "hunyuan-image-alpha",
]
PANEL_EDIT_MODELS = [
    "global:hy-image-3.5-official", "hy-image-3.5-official", "hy-image-3.5",
    "global:nano-banana-3", "nano-banana-3", "global:gpt-image-2.6-sunburst-f",
    "gpt-image-2.6-sunburst-f", "hunyuan-image-alpha-edit",
]
```

Update the Video Skill list to the exact sequence in Step 1. Keep `MIORA_*` capability/validation lists as bare IDs: these are capability identifiers, not a realm selector. Add tests for global variants of every miora validation list before adding those variants if needed.

Update both SKILL documents with the exact new chains, dynamic capabilities caveat, and a warning that the default chain can try multiple billable combinations. Use `--model` for live or cost-sensitive calls. Update `tests/docker/README.md` with the exact upstream and New API revisions and run-scoped source/binary paths.

- [ ] **Step 4: Run both complete Skill suites**

Run:

```bash
cd jihuarst-image && PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python -m unittest discover -s tests -v
cd ../jihuarst-video && PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python -m unittest discover -s tests -v
```

Expected: all tests pass with zero failures/errors. Do not edit tests to accept missing global candidates or silently skip explicit-prefix validation.

- [ ] **Step 5: Commit the Skill default-chain change with a detailed body**

Include the test-first failure, exact final test counts, the default paid-fallback warning, unchanged Jihuarst behavior, and that no live call has run yet.

### Task 2: Validate and, if needed, correct the Panel plugin against New API v1.0.0

**Files:**
- Modify if evidence requires: `video_wb2api_panel_newapi/plugin.js`
- Modify if evidence requires: `video_wb2api_panel_newapi/tests/plugin.test.js`
- Modify if evidence requires: `video_wb2api_panel_newapi/evals/plugin_fixture.json`
- Modify if released: `video_wb2api_panel_newapi/package.json`, `README.md`, `CHANGELOG.md`, `index.json`

**Interfaces:**
- Consumes: `meta`, `buildSubmitRequest`, `parseSubmitResponse`, `parseTaskResult`, `buildContentRequest`, usage hooks and protocol decoders from the existing plugin.
- Produces: the same dual-protocol Task Plugin contract, with no new runtime globals and no unverified model declarations.

- [ ] **Step 1: Compare stable host behavior and add a failing test for any actual incompatibility**

Run official validation on the current source:

```bash
MSYS_NO_PATHCONV=1 docker run --rm --network none -v 'F:\Claude\new_api_plugins\video_wb2api_panel_newapi:/work:ro' -w /work calciumion/new-api:latest plugin lint plugin.js
MSYS_NO_PATHCONV=1 docker run --rm --network none -v 'F:\Claude\new_api_plugins\video_wb2api_panel_newapi:/work:ro' -w /work calciumion/new-api:latest plugin test plugin.js --fixture evals/plugin_fixture.json
```

Expected baseline: valid and 20/20. Inspect stable `pluginkit/v1.d.ts`, `routing.go`, image protocol and artifact adapter for changes to `usageProfiles`, `credentialless`, `upstreamModel`, immediate images and Range handling. If a behavior differs, first add a unit test of that exact public hook shape, for example:

```javascript
test('content request remains credentialless on the stable host contract', () => {
  const request = buildContentRequest({
    artifactKey: 'video', upstreamTaskId: 'upstream',
    data: { videos: [{ url: COS_URL }] }, clientRequest: { method: 'GET' },
  });
  assert.deepEqual(request, { url: COS_URL, method: 'GET', credentialless: true });
});
```

Only change production code after observing a failing test or an isolated integration failure. Do not bump the version merely because the host version changed.

- [ ] **Step 2: Run all offline plugin and fixture tests**

Run:

```bash
cd video_wb2api_panel_newapi && npm test && npm run check
```

Expected: 73/73 plus any newly justified tests, zero skipped/todo. If no production change is needed, retain 1.2.1 and record that the source was revalidated, not rewritten.

- [ ] **Step 3: If a source change is needed, synchronize the release surfaces**

Use the next patch version, update `meta.version` and `package.json`, replace only the Panel entry's `versions` in `index.json`, copy the actual manifest model/protocol/usageProfile arrays, and compute the SHA-256 of LF-normalized `plugin.js`. Add a changelog entry that names the exact behavior and evidence, not “updates and fixes”.

- [ ] **Step 4: Commit any justified plugin change separately**

Include the stable host evidence, red/green test results, version/hash if changed, and the fact that no production New API instance was modified.

### Task 3: Rebuild the isolated Panel/New API integration environment

**Files:**
- Modify: `video_wb2api_panel_newapi/tests/docker/e2e_env.py`
- Modify if needed: `video_wb2api_panel_newapi/tests/docker/panel_config.py`
- Modify: `video_wb2api_panel_newapi/tests/docker/mock_upstream.py` only for newly evidenced protocol shapes
- Modify: `video_wb2api_panel_newapi/tests/docker/newapi_e2e.py` for new assertions only
- Modify: `video_wb2api_panel_newapi/tests/docker/README.md`

**Interfaces:**
- Consumes: `start()`, `start_newapi(ca_cert)`, `set_newapi_test_quota()`, `run_matrix(api_key)` and `assert_global_model_realms()`.
- Produces: an isolated compiled Panel `803bdb7`, New API v1.0.0, synthetic CN/global accounts, HTTPS mock COS and full realm-aware protocol matrix.

- [ ] **Step 1: Make upstream source and binary paths explicit and fail closed**

Use a run-owned source checkout at the fixed `803bdb7` outside Git, with a binary path keyed by that revision rather than an unversioned `bin/wb2api`. For example:

```python
PANEL_SOURCE = Path(os.environ.get(
    "WBMI_PANEL_SOURCE", r"F:\Claude\workbuddy2api-panel-upstream-global-catalog"
))
PANEL_REVISION = "803bdb71b4c72b5633501d68cad193a2323dcab8"
binary = WORKSPACE / "bin" / PANEL_REVISION / "wb2api"
```

Before building, assert `git -C <source> rev-parse HEAD` equals `PANEL_REVISION`; do not silently use a stale or modified checkout. Never replace/delete another run's binary or workdir.

- [ ] **Step 2: Compile and run relevant upstream tests in Docker**

Run the Go build and `go test ./internal/upstream ./internal/server` in `wb-gonode:1.26` using only the fixed read-only source. Expected: build succeeds and both test packages pass. Do not execute any account login, refresh, check-in or production endpoint.

- [ ] **Step 3: Run the isolated New API matrix with sufficient synthetic quota**

Use the run-scoped Docker volume from the existing harness, wait on `/api/status`, initialize a fresh isolated root, install the actual plugin, create the type 61 channel, obtain the token via the management API and call `set_newapi_test_quota()` while stopped. Run all 15 video declarations, 11 generation-capable image declarations, edits-only legacy mask, and auxiliary cases.

Expected: 26 main model results plus auxiliary results. Require `ftyp` for video, valid image payloads, actual usage facts, and `realm=global` for every new task created by a `global:` request, including `global:hy-image-3.5`. Assert credentialless mock COS requests have no Authorization/Cookie headers.

- [ ] **Step 4: Run production Skill CLI scenarios against the same isolated Panel**

Run the existing image/video scenario containers with the run-specific Panel internal URL and synthetic config. Verify output signature/size, model, seconds, frames, references, watermark/output format, and zero submissions for rejected inputs. Preserve the no-resubmit-after-ID behavior.

- [ ] **Step 5: Commit harness changes with run ID, exact matrix counts and cleanup evidence**

Stop with the same run ID and assert its containers, network and New API volume are gone. No production `new-api-slave` or shared Panel resource is touched.

### Task 4: Package and run all offline/release checks

**Files:**
- Modify only if their source changed: `video_wb2api_panel_newapi/video_wb2api_panel_newapi.zip`, `jihuarst-image/jihuarst-image.zip`, `jihuarst-video/jihuarst-video.zip`
- Modify: `docs/PROJECT_STATUS.md`
- Modify: `AGENTS.md` only for durable newly verified rules

**Interfaces:**
- Consumes: final product sources and `rebuild_client_zips.py` exact allowlists.
- Produces: reproducible client archives with source parity and clean-extraction test evidence.

- [ ] **Step 1: Run every existing offline product suite**

Run the root push guard, Hub, Panel, both Jihuarst Skills, OCR plugin/Skill, Decisions plugin/Skill and MCP tests from their owning directories. Expected: all pass; report exact totals, not an extrapolated “full suite passed”.

- [ ] **Step 2: Rebuild and audit archives from staged final source**

Run:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8 python video_wb2api_panel_newapi/tests/docker/rebuild_client_zips.py
```

Require Panel 6 entries, each Skill 4 entries, CRC pass, exact source parity, no nested archives, no local credential values. Extract into a new ignored temporary directory and rerun Panel/Image/Video tests there.

- [ ] **Step 3: Inspect changes and secrets without reading the real authorization archive**

Run `git status`, `git diff --cached --check`, the complete staged file list, exact local-credential-value comparison, and `node .githooks/check-push.js --range main..HEAD` while still on the feature branch (before merging). Verify `wb-accounts-export.zip` and the DOCX remain ignored/untracked. No real task IDs, media or detailed live logs enter tracked files.

- [ ] **Step 4: Commit source/docs/archives in focused detailed commits**

Record exact commands, counts, archive hashes and unverified scope. Do not claim live inference succeeded before Task 5.

### Task 5: Secret-safe real-account capability check and exactly four approved cases

**Files:**
- Create outside Git: run-scoped converter/auth/config/output directories under `.omc/artifacts/` or `F:\Claude\_upstream_refs\live-<run-id>\`.
- Do not create tracked credential or live-output files. Redacted evidence goes only to `docs/PROJECT_STATUS.md` after successful verification.

**Interfaces:**
- Consumes: the user-approved archive, fixed compiled Panel and the four exact live model IDs in the approved spec.
- Produces: non-secret capability availability, one result per approved case with reported credit, output signature/bytes/SHA-256 and explicit failure if unsuccessful.

- [ ] **Step 1: Normalize credentials locally without exposing them**

Use a local converter that reads the ZIP only for the four approved cases, supports the exported `{account,auth}` and flat shapes, normalizes snake/camel token fields, chooses only required CN/global accounts, and writes `workbuddy-<safe-local-id>.json` to a fresh run-scoped directory outside Git. Console output is limited to counts and realm availability; never output token values, raw records or real UID.

- [ ] **Step 2: Start a separate live Panel with all unrelated account activity disabled**

Use a new synthetic gateway API key, run-specific network/containers/volume, and configuration with `checkin_enabled`, `travel_enabled`, `activity_enabled`, `keepalive_enabled`, `growth_enabled`, `balance_refresh_enabled`, watchdog, metrics and admin disabled. Mount only the normalized run-scoped auth directory. Do not use production Panel, `new-api-slave` or their configuration/database. Do not call Panel non-dry-run import.

- [ ] **Step 3: Perform read-only capability checks before any generation**

Confirm the global account is healthy enough for capability reads and that all four models are present in the relevant capability groups. Record only non-secret model IDs, allowed resolutions/durations and account availability. Stop and ask the user if credentials fail, token rotation is unexpected, a model is unavailable or the scope must change.

- [ ] **Step 4: Execute each approved case once, with fixed models and synthetic prompts**

Run free image, free video, paid image, paid video using only the four approved model IDs. Use minimum currently valid parameters. Do not use a default multi-model chain, do not retry after a task ID or uncertain submission outcome, and do not replace a failed case with another paid model.

- [ ] **Step 5: Validate actual delivery and preserve only redacted evidence**

For images, require valid PNG/JPEG/WebP signature and non-empty local file. For videos, require completed status and MP4 `ftyp`; record bytes and SHA-256. Record actual reported credit including zero and disclose unavailable codec/duration/visual-quality checks. Do not put real task IDs, account IDs, signed URLs, tokens or media in tracked documentation. Clean run-owned resources and temporary auth copies afterward.

- [ ] **Step 6: Record live results separately and commit detailed evidence summary**

State successes and failures accurately, including unexpected charging or unavailable cases. Never convert failure into success or expand the approved paid scope. Commit only the redacted summary and any necessary follow-up tests/source fixes, with actual counts and limitations.

### Task 6: Independent review and handoff

**Files:**
- Review all task diffs; modify only justified findings in owning files.
- Update `docs/PROJECT_STATUS.md` with final test evidence and remaining scope.

- [ ] **Step 1: Run independent code/security review**

Check model/protocol parity, default paid fallback risk, no-resubmit semantics, body/media budgets, private-origin redirect restrictions, credentialless artifact downloads, archive contents and all new tests. Do not send the real archive, real config or secret-bearing logs to reviewers.

- [ ] **Step 2: Fix findings test-first and rerun affected suites plus the relevant isolated matrix**

No skipped tests, suppressed findings or `--no-verify`. Record the actual review findings and remediation.

- [ ] **Step 3: Present completion evidence before asking about publication**

Include branch/commits, source/version/hash changes, offline/integration/live results, archive hashes, remaining limitations and production deployment status. Push/merge only if the user separately authorizes it.
