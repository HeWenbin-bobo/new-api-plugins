# Panel stable media refresh design

**Date:** 2027-01-01
**Branch:** `feat/panel-stable-media-refresh`

## Approved objective

Update `video_wb2api_panel_newapi/`, `jihuarst-image/`, and `jihuarst-video/` against the user's current wb2api Panel deployment and the latest New API. Preserve Jihuarst defaults and existing Panel compatibility; make evidence-driven changes rather than rewriting working protocol code or advertising unverified models.

## Fixed evidence baseline

- Panel upstream: `https://github.com/HeWenbin-bobo/workbuddy2api-panel-latest` at `803bdb71b4c72b5633501d68cad193a2323dcab8`.
  - Its miora media implementation is unchanged from the earlier `f0cf9e2` E2E baseline; later commits change login, rate-limit, streaming and billing behavior. Recompile and test this exact newer revision rather than assuming media behavior changed.
  - International miora observations in upstream documentation are dated 2026-12-30 and account-specific. Dynamic `capabilities` is authoritative for a live account, not the static plugin list.
- New API: freshly pulled `calciumion/new-api:latest`, image digest `sha256:bfe5e40a3e03e2289857f2976ae91501c2af3f8710ae6e88bdc143d1f51241f4`, **`v1.0.0`**, revision `6c4073c5522ea6324d5933aa2bce558573e1deda`, matching the GitHub `v1.0.0` release tag.
  - Current Panel 1.2.1 already passes this image's `plugin lint` and all 20 official fixture cases. Full isolated host behavior still requires verification.
  - `pluginkit` retains synchronous ECMAScript modules, per-protocol model scopes, `usageProfiles`, `credentialless`, and host-owned polling/billing. Do not add Node/browser globals or asynchronous JS APIs.
- Current product baseline: Panel 1.2.1 with 27 declarations (15 video, 12 image), including 8 explicit `global:` video and 5 explicit `global:` image routes. Existing bare miora IDs remain supported for backwards compatibility.

## Implementation decisions

### 1. Panel Task Plugin

Keep one `workbuddy-panel-video` Task Plugin with independent `openai_video` and `openai_image` scopes.

- Compare current behavior with the fixed Panel and New API sources. Make only demonstrated compatibility, model-routing, parameter, billing or security changes.
- Preserve `ctx.upstreamModel || ctx.model`; keep `cn:`, `global:` and `miora:` verbatim and add `cn:` only to bare known legacy models. Bare miora IDs remain eligible for Panel capability-based cross-realm selection.
- Keep explicit international declarations. Do not advertise `global:hunyuan-image-alpha*` while upstream documents no international legacy route. Do not advertise bare `minimax-h3` because of New API's case-insensitive built-in model conflict.
- Preserve synchronous image `immediate` completion, video polling, conservative quota reservation, image `image_count`/`credit` usage profile, video `seconds`/`resolution`/`credit`, strict positive integer seconds, image `n=1`, legacy-only mask, miora raster formats and size/resolution/aspect-ratio rules.
- Keep credentialless COS descriptors with no plugin-supplied headers/body, strict HTTPS and COS host suffix checks. New API host SSRF checks are not a substitute for plugin allowlisting.
- If source changes require a release, use a new semantic version and synchronize `plugin.js`, `package.json`, `index.json`, model scopes, `usageProfiles`, documentation, LF SHA-256 and exact client ZIP. Never reuse 1.2.1 for different source.

### 2. Image Skill

Preserve existing Jihuarst URL/model chains and behavior. Panel remains a separate gateway mode with local input validation before submission.

- Support explicit CN/global selection and document the full international miora model IDs; `--model` remains a strict single-model restriction. Do not add paid fallback combinations silently.
- Preserve JSON generations and JSON `image` array edits, `n=1`, legacy mask only, miora PNG/JPEG/WebP reference signatures, body/aggregate media budgets, parameter exclusions, `response_format`, native watermark types and output validation.
- Keep private `--base-url` access scoped to the explicitly selected origin with same-origin-only redirects; cross-origin artifact retrieval retains public-IP checks and no Panel credentials.
- Keep sanitized errors that redact tokens and signed URLs. Do not claim output format, watermark or visual-quality behavior without live evidence.

### 3. Video Skill

Preserve Jihuarst defaults and Panel's integer JSON `seconds`, model forwarding and asynchronous polling.

- Support explicit `global:` model selection and document current international miora models; `--model` never expands into other paid models.
- Preserve first/last frame normalization to `image`/`last_image`, mutually exclusive `reference_*` arrays, optional resolution/aspect-ratio/audio and aggregate body budgets before reading/base64 encoding.
- After a public/upstream task ID exists, do not resubmit because polling, unknown status, timeout or artifact download fails. Preserve the ID in a redacted form and the explicit failure. Never silently substitute `minimax-video-h3` for `minimax-h3`.
- Download only validated output with bounded size, `ftyp` signature and atomic replacement. Keep COS credential isolation and private-origin redirect restrictions.

### 4. Test harness and evidence

- Compile Panel `803bdb7` in `wb-gonode:1.26`; run relevant upstream Go tests.
- Use isolated run-scoped Docker containers/network/volume and synthetic Panel accounts for mock E2E. New API uses the pinned v1.0.0 image and its own database. Never use `new-api-slave`, its database, production Panel or shared credentials for mock tests.
- Run the full declared video/image model matrix, protocol decoders, missing/malformed parameters, model aliases, multipart/JSON references, edits/mask, `b64_json`, usage reservation/settlement including zero credit, failure/unknown statuses, Range 206, untrusted artifact URLs and credentialless COS requests.
- Verify both production Skill CLIs through request-shape and output-signature assertions, not just exit codes. Test preflight rejection without upstream submission, retry/no-resubmit boundaries and sanitized errors.
- Run all existing product offline suites, official lint/fixture, clean ZIP extraction tests, archive CRC/source parity, exact local-credential scans and outgoing push guard. Record actual counts and remaining unverified scope.
- Keep generated media, real task identifiers, configuration and detailed live logs only under ignored `.omc/artifacts/` or run-scoped external directories. Do not put them in tracked documentation or release ZIPs.

## Approved live verification

The user explicitly selected **four minimum real-account cases**:

1. Free image: `global:gpt-image-2.6-sunburst-f`, one image.
2. Free video: `global:pixverse-video-v7-f`, minimum observed duration/resolution (3s/480P unless current capabilities differ).
3. Paid image: `global:hy-image-3.5-official`, one default-valid image.
4. Paid video: `global:minimax-h3`, shortest valid duration (4s/768P unless current capabilities differ).

Use only synthetic non-private prompts and generated reference material if required. `-f` denotes an observed promotion, not a permanent free guarantee; upstream historical paid observations (4.06 and 40.64 credits) are estimates, not a price cap. Record actual reported credit, output signature/size/hash and any unavailable codec/duration/visual-quality validation.

Before live inference, perform read-only capability/account selection checks. Run each selected case at most once with a fixed model, no cross-model paid fallback and no resubmission after a task ID or uncertain submission outcome. A failed case remains failed and is not replaced with another paid case.

### Credential handling

- The root `wb-accounts-export.zip` remains ignored, untracked and outside all public artifacts. Never print, quote, upload, commit or expose account tokens, refresh tokens, UIDs or full account records. It is forbidden in offline/mock tests and release packaging; secret-safe local conversion is permitted **only** for the four approved live cases below.
- Do **not** call Panel's non-dry-run import API: its overwrite verification can refresh/rotate tokens and import can trigger account side effects.
- If normalized auth files are required, generate them locally from the archive with a secret-safe converter that outputs only non-secret counts/realm availability to the console. Use a run-scoped credential directory outside Git with restrictive permissions. Do not print raw input or parsed records.
- Start a separate Panel with those local auth copies, its own synthetic gateway API key, disabled check-in/travel/activity/keepalive/growth/balance-refresh/watchdog/metrics/admin features, and no production configuration. Do not mount the real archive into release images.
- New API, when used for live plugin-path tests, is isolated and uses synthetic user/token/quota configuration; only the separate Panel holds the user-provided upstream account authorization.
- Remove run-owned containers, network, volumes and temporary credential copies after the approved tests. Keep only redacted summaries and user-approved private artifacts in ignored storage. Any unexpected token rotation, account warning, or scope change stops live testing for user review.

## Delivery and review

- Use separate implementation lanes for the Panel plugin, Image Skill and Video Skill if independent changes are needed; independent review/security checks follow implementation.
- Keep source, harness, documentation and archive updates focused and traceable. Every commit has a detailed body covering changes, rationale, verification commands/counts and remaining limitations.
- Do not push, merge or publish real account artifacts without explicit authorization. This design approval authorizes the branch/design commit and subsequent implementation planning, not additional paid models or production deployment.
