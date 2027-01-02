import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import test from 'node:test';
import * as plugin from '../plugin.js';

const {
  buildContentRequest,
  buildQueryRequest,
  buildSubmitRequest,
  extractUsage,
  extractUsageOnComplete,
  extractUsageOnSubmit,
  listArtifacts,
  meta,
  parseSubmitResponse,
  parseTaskResult,
  protocols,
} = plugin;

// Load the fixture before any test removes the URL global.
const fixture = JSON.parse(readFileSync(new URL('../evals/plugin_fixture.json', import.meta.url), 'utf8'));

const GLOBAL_VIDEO_MODELS = [
  'minimax-video-h3', 'kling-video-v3', 'minimax-h3', 'wan-3.0',
  'custom-model-happywan', 'custom-model-happywan-prime', 'seedance-2.5', 'pixverse-video-v7-f',
];
const GLOBAL_IMAGE_MODELS = [
  'hy-image-3.5', 'hy-image-3.5-official', 'nano-banana-3', 'midjourney-v8.2', 'gpt-image-2.6-sunburst-f',
];
const CN_NEW_VIDEO_MODELS = [
  'kling-video-v4', 'kling-video-v4-flash', 'kling-video-v4.5-preview',
  'minimax-video-h3-highspeed', 'minimax-video-h3-lite', 'pixverse-video-v7',
].map((model) => `cn:${model}`);
const CN_NEW_IMAGE_MODELS = [
  'hy-image-3.5-preview', 'kling-image-v4', 'minimax-image-h3', 'minimax-image-h3-highspeed',
].map((model) => `cn:${model}`);
const VIDEO_MODELS = [
  'minimax-video-h3', 'global:minimax-video-h3', 'kling-video-v3', 'global:kling-video-v3',
  'global:minimax-h3', 'wan-3.0', 'global:wan-3.0',
  'custom-model-happywan', 'global:custom-model-happywan',
  'custom-model-happywan-prime', 'global:custom-model-happywan-prime',
  'seedance-2.5', 'global:seedance-2.5', 'pixverse-video-v7-f', 'global:pixverse-video-v7-f',
  ...CN_NEW_VIDEO_MODELS,
];
const IMAGE_MODELS = [
  'hunyuan-image-alpha', 'hunyuan-image-alpha-edit', 'global:hy-image-3.5', 'hy-image-3.5',
  'hy-image-3.5-official', 'global:hy-image-3.5-official', 'nano-banana-3', 'global:nano-banana-3',
  'midjourney-v8.2', 'global:midjourney-v8.2',
  'gpt-image-2.6-sunburst-f', 'global:gpt-image-2.6-sunburst-f',
  ...CN_NEW_IMAGE_MODELS,
];
const COS_HOST = 'aigc-output-video-1326893053.cos.ap-guangzhou.myqcloud.com';
const COS_URL = `https://${COS_HOST}/outputs/example.mp4?sign=fixture`;
const IMAGE_URL = 'https://bucket.cos.ap-hongkong.myqcloud.com/images/one.png?sign=fixture';
const driverContext = (requestBody) => ({
  requestBody,
  action: 'text_to_video',
  model: 'minimax-video-h3',
  upstreamModel: 'minimax-video-h3',
  baseUrl: 'http://127.0.0.1:7863',
  apiKey: 'test-key',
});
const imageContext = (requestBody, action = 'text_to_image', model = 'hunyuan-image-alpha') => ({
  requestBody,
  action,
  model,
  upstreamModel: model,
  publicTaskId: 'public-image-task',
  baseUrl: 'http://127.0.0.1:7863',
  apiKey: 'test-key',
});
const decodeVideo = (value, model = 'minimax-video-h3') => protocols.openai_video.decodeRequest({
  body: { kind: 'json', value }, model,
});
const decodeImage = (value, options = {}) => protocols.openai_image.decodeRequest({
  body: { kind: 'json', value },
  model: options.model || 'hunyuan-image-alpha',
  upstreamModel: options.upstreamModel,
  operation: options.operation || 'generate',
});
const decodeImageMultipart = (fields, files, options = {}) => protocols.openai_image.decodeRequest({
  body: { kind: 'multipart', fields, files },
  model: options.model || 'hunyuan-image-alpha',
  upstreamModel: options.upstreamModel,
  operation: 'edit',
});

test('manifest declares 1.3.0 dual protocols with disjoint model scopes', () => {
  assert.equal(meta.apiVersion, 1);
  assert.equal(meta.key, 'workbuddy-panel-video');
  assert.equal(meta.name, 'WorkBuddy Panel Video');
  assert.equal(meta.version, '1.3.0');
  assert.equal(meta.baseUrl, 'http://127.0.0.1:7863');
  assert.equal(meta.fetchMode, 'per_task');
  assert.equal(meta.icon, 'Kling.Color');
  assert.deepEqual(meta.author, { name: 'Local' });
  assert.deepEqual(meta.allowedHosts, [COS_HOST, 'cos.tj-global.qq.com']);
  assert.deepEqual(meta.models, [...VIDEO_MODELS, ...IMAGE_MODELS]);
  assert.equal(meta.models.length, 37);
  assert.equal(new Set(meta.models.map((model) => model.toLowerCase())).size, 37);
  assert.deepEqual(meta.protocols, [
    { name: 'openai_video', models: VIDEO_MODELS },
    { name: 'openai_image', models: IMAGE_MODELS },
  ]);
  for (const model of VIDEO_MODELS) assert.ok(!meta.protocols[1].models.includes(model));
  for (const model of IMAGE_MODELS) assert.ok(!meta.protocols[0].models.includes(model));
  assert.match(meta.description.en, /Video and image generation/);
  assert.match(meta.description.zh, /视频和图片/);
});

test('global catalog exposes every evidenced international model with its explicit realm prefix', () => {
  for (const model of GLOBAL_VIDEO_MODELS) {
    const globalModel = `global:${model}`;
    assert.ok(meta.protocols[0].models.includes(globalModel), globalModel);
    const request = buildSubmitRequest({
      ...driverContext({ prompt: 'A bird', seconds: 4 }), model: globalModel, upstreamModel: globalModel,
    });
    assert.equal(request.body.model, globalModel, globalModel);
  }
  for (const model of GLOBAL_IMAGE_MODELS) {
    const globalModel = `global:${model}`;
    assert.ok(meta.protocols[1].models.includes(globalModel), globalModel);
    assert.ok(meta.usageProfiles[0].models.includes(globalModel), globalModel);
    const request = buildSubmitRequest(imageContext({ prompt: 'A bird' }, 'text_to_image', globalModel));
    assert.equal(request.body.model, globalModel, globalModel);
  }
  assert.equal(meta.protocols[0].models.filter((model) => model.startsWith('global:')).length, 8);
  assert.equal(meta.protocols[1].models.filter((model) => model.startsWith('global:')).length, 5);
  assert.ok(!meta.protocols[1].models.includes('global:hunyuan-image-alpha'),
    'the upstream has no legacy international route for this model');
});

test('CN capability-observed miora models forward verbatim with cn realm and miora validation rules', () => {
  assert.equal(CN_NEW_VIDEO_MODELS.length, 6);
  assert.equal(CN_NEW_IMAGE_MODELS.length, 4);
  for (const model of CN_NEW_VIDEO_MODELS) {
    assert.ok(meta.protocols[0].models.includes(model), model);
    const request = buildSubmitRequest({
      ...driverContext({ prompt: 'A bird', seconds: 4 }), model, upstreamModel: model,
    });
    assert.equal(request.body.model, model, model);
  }
  for (const model of CN_NEW_IMAGE_MODELS) {
    assert.ok(meta.protocols[1].models.includes(model), model);
    assert.ok(meta.usageProfiles[0].models.includes(model), model);
    const request = buildSubmitRequest(imageContext({ prompt: 'A bird' }, 'text_to_image', model));
    assert.equal(request.body.model, model, model);
    assert.throws(() => buildSubmitRequest(imageContext({ prompt: 'A bird', mask: 'data:image/png;base64,AA==' }, 'image_to_image', model)), /mask is only supported/, model);
  }
});

test('manifest keeps video usage schema and adds an image-only usage profile', () => {
  assert.deepEqual(meta.usageSchema.resolution.enum, ['720P', '768P', '1080P', '2K', '1440P', '4K', '480P']);
  assert.equal(meta.usageSchema.seconds.unit, 'second');
  assert.equal(meta.usageSchema.credit.unit, 'credit');
  assert.equal(meta.usageExamples.length, 2);
  assert.equal(meta.usageProfiles.length, 1);
  const profile = meta.usageProfiles[0];
  assert.deepEqual(profile.models, IMAGE_MODELS);
  assert.equal(profile.schema.image_count.unit, 'count');
  assert.equal(profile.schema.credit.unit, 'credit');
  assert.deepEqual(profile.examples, [{ label: '1 image', facts: { image_count: 1, credit: 1 } }]);
  for (const model of profile.models) {
    assert.ok(IMAGE_MODELS.includes(model));
    assert.ok(!VIDEO_MODELS.includes(model));
  }
  assert.equal(meta.usageSchema.image_count, undefined);
  assert.equal(meta.usageProfiles[0].schema.seconds, undefined);
});

test('video decode maps duration to integer seconds and drops wait', () => {
  const decoded = decodeVideo({ prompt: 'A bird', seconds: '5', duration: 10, wait: true });
  assert.equal(decoded.action, 'text_to_video');
  assert.equal(decoded.model, 'minimax-video-h3');
  assert.equal(decoded.requestBody.seconds, 5);
  assert.equal(decoded.requestBody.duration, undefined);
  assert.equal(decoded.requestBody.wait, undefined);
  const durationOnly = decodeVideo({ prompt: 'A bird', duration: '8' });
  assert.equal(durationOnly.requestBody.seconds, 8);
});

test('video decode rejects non-positive and fractional seconds', () => {
  for (const seconds of [5.5, 0, -1, '5.5', '0', '-1', 'abc', NaN, Infinity, true, {}, []]) {
    assert.throws(() => decodeVideo({ prompt: 'A bird', seconds }), /positive integer/, String(seconds));
  }
  for (const seconds of [null, undefined, '']) {
    assert.equal(decodeVideo({ prompt: 'A bird', seconds }).requestBody.seconds, undefined);
  }
});

test('video decode normalizes JSON input_reference forms to image', () => {
  const stringRef = decodeVideo({ prompt: 'A bird', input_reference: 'https://cdn.invalid/ref.png' });
  assert.equal(stringRef.action, 'image_to_video');
  assert.equal(stringRef.requestBody.image, 'https://cdn.invalid/ref.png');
  assert.equal(stringRef.requestBody.input_reference, undefined);

  const objectRef = decodeVideo({ prompt: 'A bird', input_reference: { image_url: 'data:image/png;base64,AA==' } });
  assert.equal(objectRef.requestBody.image, 'data:image/png;base64,AA==');
  assert.equal(objectRef.requestBody.input_reference, undefined);

  const explicit = decodeVideo({ prompt: 'A bird', image: 'https://cdn.invalid/first.png', input_reference: 'ignored' });
  assert.equal(explicit.requestBody.image, 'https://cdn.invalid/first.png');
  assert.equal(explicit.requestBody.input_reference, undefined);
});

test('video action covers first/last frames and all reference media', () => {
  for (const field of ['image', 'first_frame', 'last_image', 'reference_images', 'reference_videos', 'reference_audios']) {
    const value = field.endsWith('s') && field !== 'last_image' && field !== 'first_frame' ? ['x'] : 'x';
    assert.equal(decodeVideo({ prompt: 'A bird', [field]: value }).action, 'image_to_video', field);
  }
  assert.equal(decodeVideo({ prompt: 'A bird' }).action, 'text_to_video');
});

test('video multipart places the file placeholder at image with a 2 MiB cap', () => {
  const decoded = protocols.openai_video.decodeRequest({
    body: {
      kind: 'multipart', fields: { prompt: ['Move'], seconds: ['5'] },
      files: [{ field: 'input_reference', ref: 'file-1', filename: 'a.png', size: 100 }],
    }, model: 'kling-video-v3',
  });
  assert.equal(decoded.action, 'image_to_video');
  assert.deepEqual(decoded.requestBody.image, {
    __fileRef: 'file-1', encoding: 'dataUrl', maxBytes: 2 * 1024 * 1024,
  });
  assert.equal(decoded.requestBody.input_reference, undefined);
  assert.equal(decoded.requestBody.seconds, 5);
});

test('video multipart rejects unexpected files and repeated fields', () => {
  assert.throws(() => protocols.openai_video.decodeRequest({
    body: {
      kind: 'multipart', fields: { prompt: ['Move'] },
      files: [{ field: 'image', ref: 'file-1', filename: 'a.png', size: 100 }],
    }, model: 'minimax-h3',
  }), /unexpected file field: image/);
  assert.throws(() => protocols.openai_video.decodeRequest({
    body: {
      kind: 'multipart', fields: { prompt: ['Move'] },
      files: [
        { field: 'input_reference', ref: 'file-1', filename: 'a.png', size: 100 },
        { field: 'input_reference', ref: 'file-2', filename: 'b.png', size: 100 },
      ],
    }, model: 'minimax-h3',
  }), /provided once/);
  assert.throws(() => protocols.openai_video.decodeRequest({
    body: { kind: 'multipart', fields: { prompt: ['a', 'b'] }, files: [] }, model: 'minimax-h3',
  }), /prompt must be provided once/);
  assert.throws(() => protocols.openai_video.decodeRequest({
    body: {
      kind: 'multipart', fields: { prompt: ['Move'], image: ['https://cdn.invalid/first.png'] },
      files: [{ field: 'input_reference', ref: 'file-1', filename: 'a.png', size: 100 }],
    }, model: 'minimax-h3',
  }), /mutually exclusive/);
});

test('video decode requires JSON/multipart and a non-blank prompt', () => {
  assert.throws(() => protocols.openai_video.decodeRequest({ body: { kind: 'none' }, model: 'minimax-h3' }), /JSON or multipart/);
  assert.throws(() => decodeVideo(null), /JSON object required/);
  assert.throws(() => decodeVideo([]), /JSON object required/);
  assert.throws(() => decodeVideo({ seconds: 5 }), /prompt is required/);
  assert.throws(() => decodeVideo({ prompt: '   ' }), /prompt is required/);
});

test('video submit applies the cn prefix once and wait=false', () => {
  const decoded = decodeVideo({ prompt: 'A bird', seconds: '5', duration: 10 });
  const request = buildSubmitRequest(driverContext(decoded.requestBody));
  assert.equal(request.url, 'http://127.0.0.1:7863/v1/videos/generations');
  assert.equal(request.method, 'POST');
  assert.equal(request.headers.Authorization, 'Bearer test-key');
  assert.equal(request.headers['Content-Type'], 'application/json');
  assert.equal(request.action, 'text_to_video');
  assert.equal(request.model, undefined);
  assert.deepEqual(request.body, {
    model: 'cn:minimax-video-h3', prompt: 'A bird', seconds: 5, wait: false,
  });
});

test('panel model mapping preserves realm prefixes and legacy/miora identities', () => {
  const cases = [
    ['minimax-video-h3', 'cn:minimax-video-h3'],
    ['kling-video-v3', 'cn:kling-video-v3'],
    ['hunyuan-image-alpha', 'cn:hunyuan-image-alpha'],
    ['hunyuan-image-alpha-edit', 'cn:hunyuan-image-alpha-edit'],
    ['cn:minimax-video-h3', 'cn:minimax-video-h3'],
    ['cn:kling-video-v3', 'cn:kling-video-v3'],
    ['global:hy-image-3.5', 'global:hy-image-3.5'],
    ['miora:minimax-h3', 'miora:minimax-h3'],
    ['miora:global:foo', 'miora:global:foo'],
    ['minimax-h3', 'minimax-h3'],
    ['wan-3.0', 'wan-3.0'],
    ['custom-model-happywan', 'custom-model-happywan'],
    ['custom-model-happywan-prime', 'custom-model-happywan-prime'],
    ['seedance-2.5', 'seedance-2.5'],
    ['pixverse-video-v7-f', 'pixverse-video-v7-f'],
    ['hy-image-3.5', 'hy-image-3.5'],
    ['hy-image-3.5-official', 'hy-image-3.5-official'],
    ['nano-banana-3', 'nano-banana-3'],
    ['midjourney-v8.2', 'midjourney-v8.2'],
    ['gpt-image-2.6-sunburst-f', 'gpt-image-2.6-sunburst-f'],
  ];
  for (const [model, expected] of cases) {
    const video = IMAGE_MODELS.includes(model) ? null : buildSubmitRequest({
      ...driverContext({ prompt: 'A bird' }), model, upstreamModel: model,
    });
    if (video) assert.equal(video.body.model, expected, model);
    if (IMAGE_MODELS.includes(model)) {
      const image = buildSubmitRequest(imageContext({ prompt: 'A bird' }, 'text_to_image', model));
      assert.equal(image.body.model, expected, model);
    }
  }
});

test('upstreamModel takes priority over model while decode echoes ctx.model', () => {
  const decoded = decodeVideo({ prompt: 'A bird', model: 'client-alias' }, 'client-alias');
  assert.equal(decoded.requestBody.model, 'client-alias');
  assert.equal(decoded.model, 'client-alias');
  const redirected = buildSubmitRequest({
    ...driverContext(decoded.requestBody), model: 'client-alias', upstreamModel: 'kling-video-v3',
  });
  assert.equal(redirected.body.model, 'cn:kling-video-v3');
  assert.equal(redirected.model, undefined);
  const fallback = buildSubmitRequest({
    ...driverContext(decoded.requestBody), model: 'client-alias', upstreamModel: '',
  });
  assert.equal(fallback.body.model, 'client-alias');
  const imageDecoded = decodeImage({ prompt: 'A bird', model: 'image-alias' }, { model: 'image-alias' });
  assert.equal(imageDecoded.model, 'image-alias');
  assert.equal(imageDecoded.requestBody.model, 'image-alias');
  const image = buildSubmitRequest({
    ...imageContext(imageDecoded.requestBody, 'text_to_image', 'image-alias'),
    upstreamModel: 'nano-banana-3',
  });
  assert.equal(image.body.model, 'nano-banana-3');
  assert.equal(image.model, undefined);
});

test('video submit preserves gateway path prefixes', () => {
  const baseUrl = 'https://gateway.invalid/proxy/';
  assert.equal(buildSubmitRequest({ ...driverContext({ prompt: 'A bird' }), baseUrl }).url,
    'https://gateway.invalid/proxy/v1/videos/generations');
  assert.equal(buildQueryRequest({ baseUrl, apiKey: 'test-key', taskId: 'task' }).url,
    'https://gateway.invalid/proxy/v1/videos/task');
});

test('rejects malformed channel base URLs and missing models before submission', () => {
  for (const baseUrl of [
    'not-a-url', 'file:///tmp/panel', 'https://user:pass@panel.invalid', 'http://panel.invalid?x=1',
    'https://panel.invalid:443abc', 'https://panel.invalid:443:80', 'https://panel.invalid:', 'https://[::1',
    'https://panel.invalid:65536', 'https://panel.invalid:999999999999', 'https://[::::]/', 'https://[1.2.3.4]/',
    'https://[1:2:3:4:5:6:7::8]/', 'https://[1:2:3:4:5:6::192.0.2.1]/',
  ]) {
    assert.throws(() => buildSubmitRequest({ ...driverContext({ prompt: 'A bird' }), baseUrl }), /base url/);
    assert.throws(() => buildQueryRequest({ baseUrl, apiKey: 'test-key', taskId: 'task' }), /base url/);
    assert.throws(() => buildSubmitRequest({ ...imageContext({ prompt: 'A bird' }), baseUrl }), /base url/);
  }
  assert.throws(() => buildSubmitRequest({ ...driverContext({ prompt: 'A bird' }), model: '', upstreamModel: '' }), /model is required/);
  assert.throws(() => buildSubmitRequest({ ...imageContext({ prompt: 'A bird' }), model: '', upstreamModel: '' }), /model is required/);
});

test('accepts structurally valid IPv6 channel addresses', () => {
  for (const host of ['::', '::1', '2001:db8::1', '::ffff:192.0.2.128', '2001:db8::192.0.2.1']) {
    const baseUrl = `https://[${host}]:443/proxy/`;
    assert.equal(buildSubmitRequest({ ...driverContext({ prompt: 'A bird' }), baseUrl }).url,
      `https://[${host}]:443/proxy/v1/videos/generations`);
    assert.equal(buildQueryRequest({ baseUrl, apiKey: 'test-key', taskId: 'task' }).url,
      `https://[${host}]:443/proxy/v1/videos/task`);
  }
});

test('parses the video task id from id or task_id and builds encoded queries', () => {
  const body = { id: 'panel-fixture-id', status: 'queued' };
  assert.deepEqual(parseSubmitResponse({}, { body }), { taskId: 'panel-fixture-id', taskData: body });
  assert.equal(parseSubmitResponse({ action: 'text_to_video' }, { body: { task_id: 'legacy-id' } }).taskId, 'legacy-id');
  assert.throws(() => parseSubmitResponse({}, { body: {} }), /task id is empty/);
  assert.throws(() => parseSubmitResponse({}, { body: 'queued' }), /task id is empty/);
  assert.deepEqual(buildQueryRequest({ baseUrl: meta.baseUrl, apiKey: 'test-key', taskId: 'panel/a' }), {
    url: 'http://127.0.0.1:7863/v1/videos/panel%2Fa', method: 'GET',
    headers: { Authorization: 'Bearer test-key' },
  });
});

test('maps all Panel and legacy task statuses with progress', () => {
  const statuses = {
    queued: 'QUEUED', pending: 'QUEUED', submitted: 'SUBMITTED',
    processing: 'IN_PROGRESS', in_progress: 'IN_PROGRESS', running: 'IN_PROGRESS',
    completed: 'SUCCESS', succeeded: 'SUCCESS',
    failed: 'FAILURE', rejected: 'FAILURE', cancelled: 'FAILURE', lost: 'FAILURE',
  };
  for (const [upstream, expected] of Object.entries(statuses)) {
    const result = parseTaskResult({}, { status: upstream, progress: 42 });
    assert.equal(result.status, expected, upstream);
    if (expected === 'IN_PROGRESS' || expected === 'QUEUED' || expected === 'SUBMITTED') {
      assert.equal(result.progress, '42%');
    }
  }
  assert.deepEqual(parseTaskResult({}, { status: 'processing', progress: 42 }), {
    status: 'IN_PROGRESS', progress: '42%',
  });
  assert.equal(parseTaskResult({}, { status: 'completed', progress: 42 }).progress, undefined);
  assert.equal(parseTaskResult({}, { status: 'processing', progress: 100 }).progress, undefined);
  assert.equal(parseTaskResult({}, { status: 'processing', progress: 0 }).progress, undefined);
  assert.equal(parseTaskResult({}, { status: 'mystery' }).status, 'UNKNOWN');
  assert.equal(parseTaskResult({}, 'not-json').status, 'UNKNOWN');
});

test('extracts videos[0].url and data[0].url on success', () => {
  assert.deepEqual(parseTaskResult({}, { status: 'completed', url: COS_URL }), {
    status: 'SUCCESS', url: COS_URL,
  });
  assert.deepEqual(parseTaskResult({}, { status: 'succeeded', data: [{ url: COS_URL }] }), {
    status: 'SUCCESS', url: COS_URL,
  });
  assert.deepEqual(parseTaskResult({}, { status: 'completed', videos: [{ url: COS_URL }] }), {
    status: 'SUCCESS', url: COS_URL,
  });
  assert.deepEqual(parseTaskResult({}, { status: 'failed', error: { message: 'denied' } }), {
    status: 'FAILURE', reason: 'denied',
  });
  assert.equal(parseTaskResult({}, { status: 'failed', error: 'denied' }).reason, 'denied');
});

test('redacts credentials and signed URLs from bounded failure reasons', () => {
  const result = parseTaskResult({}, {
    status: 'failed',
    error: { message: 'request https://example.com/video?token=fixture-secret failed\nAuthorization: Bearer fixture-secret ' + 'x'.repeat(400) },
  });
  assert.equal(result.status, 'FAILURE');
  assert.ok(result.reason.length <= 300);
  assert.ok(!result.reason.includes('fixture-secret'));
  assert.ok(result.reason.includes('[URL]'));
  assert.ok(result.reason.includes('[REDACTED]'));
});

test('image decode normalizes generation and drops response_format/wait', () => {
  const decoded = decodeImage({
    prompt: 'A bird', n: '1', response_format: 'b64_json', wait: true,
    size: '1024x1024', quality: 'high', watermark: false,
  });
  assert.equal(decoded.kind, 'submit');
  assert.equal(decoded.action, 'text_to_image');
  assert.equal(decoded.model, 'hunyuan-image-alpha');
  assert.deepEqual(decoded.requestBody, {
    model: 'hunyuan-image-alpha', prompt: 'A bird', n: 1,
    size: '1024x1024', quality: 'high', watermark: false,
  });
});

test('image decode accepts only n=1 in numeric or string form', () => {
  assert.equal(decodeImage({ prompt: 'A bird', n: 1 }).requestBody.n, 1);
  assert.equal(decodeImage({ prompt: 'A bird', n: '1' }).requestBody.n, 1);
  assert.equal(decodeImage({ prompt: 'A bird' }).requestBody.n, 1);
  for (const n of [2, '2', 0, '0', -1, true, false, {}, [], 1.5]) {
    assert.throws(() => decodeImage({ prompt: 'A bird', n }), /n must be 1/, JSON.stringify(n));
  }
});

test('image decode rejects Jihuarst-only fields and non-raster output formats', () => {
  for (const field of ['complexity', 'svg', 'frame_count', 'frame_duration_ms', 'markup', 'input_fidelity']) {
    assert.throws(() => decodeImage({ prompt: 'A bird', [field]: 'high' }), new RegExp(field + ' is not supported'), field);
  }
  for (const output_format of ['svg', 'gif', 'bmp', 'PNG8', 1, true]) {
    assert.throws(() => decodeImage({ prompt: 'A bird', output_format }), /output_format must be png, jpeg, jpg, or webp/);
  }
  for (const output_format of ['png', 'jpeg', 'jpg', 'webp', 'PNG', undefined, null, '']) {
    const decoded = decodeImage({ prompt: 'A bird', output_format });
    assert.equal(decoded.requestBody.prompt, 'A bird');
  }
});

test('image edit JSON normalizes image and images aliases into a copied array', () => {
  const single = decodeImage({ prompt: 'Edit', image: 'data:image/png;base64,AA==' }, { operation: 'edit' });
  assert.equal(single.action, 'image_to_image');
  assert.deepEqual(single.requestBody.image, ['data:image/png;base64,AA==']);
  const input = ['https://cdn.invalid/one.png', 'https://cdn.invalid/two.png'];
  const multiple = decodeImage({ prompt: 'Edit', image: input }, { operation: 'edit' });
  assert.deepEqual(multiple.requestBody.image, input);
  assert.notEqual(multiple.requestBody.image, input);
  const alias = decodeImage({ prompt: 'Edit', images: input }, { operation: 'edit' });
  assert.deepEqual(alias.requestBody.image, input);
  assert.equal(alias.requestBody.images, undefined);
});

test('image edit JSON rejects missing, blank, or non-string image inputs', () => {
  for (const image of [undefined, [], [''], ['ok', 2], [null], [{}], 42, true, {}, '']) {
    assert.throws(() => decodeImage({ prompt: 'Edit', image }, { operation: 'edit' }), /image/, JSON.stringify(image));
  }
});

test('image edit multipart combines image, image[], and images files in order', () => {
  const decoded = decodeImageMultipart(
    { prompt: ['Edit'], n: ['1'], watermark: ['false'], footnote: ['0'] },
    [
      { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
      { field: 'image[]', ref: 'file-2', filename: 'b.png', size: 100 },
      { field: 'images', ref: 'file-3', filename: 'c.png', size: 100 },
    ],
  );
  assert.equal(decoded.action, 'image_to_image');
  assert.deepEqual(decoded.requestBody.image, [
    { __fileRef: 'file-1', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024 },
    { __fileRef: 'file-2', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024 },
    { __fileRef: 'file-3', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024 },
  ]);
  assert.equal(decoded.requestBody.n, 1);
  assert.equal(decoded.requestBody.watermark, false);
  assert.equal(decoded.requestBody.footnote, '0');
});

test('image edit multipart converts watermark strings to native booleans', () => {
  const yes = decodeImageMultipart({ prompt: ['Edit'], watermark: ['true'] }, [
    { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
  ]);
  assert.equal(yes.requestBody.watermark, true);
  const no = decodeImageMultipart({ prompt: ['Edit'], watermark: ['false'] }, [
    { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
  ]);
  assert.equal(no.requestBody.watermark, false);
});

test('image edit multipart accepts a mask placeholder only on the legacy edit model', () => {
  const decoded = decodeImageMultipart({ prompt: ['Edit'] }, [
    { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
    { field: 'mask', ref: 'file-2', filename: 'mask.png', size: 100 },
  ], { model: 'hunyuan-image-alpha-edit' });
  assert.deepEqual(decoded.requestBody.mask, {
    __fileRef: 'file-2', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024,
  });
  assert.throws(() => decodeImageMultipart({ prompt: ['Edit'] }, [
    { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
    { field: 'mask', ref: 'file-2', filename: 'mask.png', size: 100 },
  ], { model: 'nano-banana-3' }), /mask is only supported/);
  assert.throws(() => decodeImageMultipart({ prompt: ['Edit'] }, [
    { field: 'image', ref: 'file-1', filename: 'a.png', size: 100 },
    { field: 'mask', ref: 'file-2', filename: 'mask.png', size: 100 },
    { field: 'mask', ref: 'file-3', filename: 'mask2.png', size: 100 },
  ], { model: 'hunyuan-image-alpha-edit' }), /mask must be provided once/);
  assert.throws(() => decodeImageMultipart({ prompt: ['Edit'] }, [
    { field: 'video', ref: 'file-1', filename: 'a.mp4', size: 100 },
  ]), /unexpected file field: video/);
});

test('image mask validation covers JSON and upstream-model selection', () => {
  assert.equal(decodeImage({ prompt: 'Edit', image: 'x', mask: 'data:image/png;base64,AA==' }, {
    operation: 'edit', model: 'hunyuan-image-alpha-edit',
  }).requestBody.mask, 'data:image/png;base64,AA==');
  assert.equal(decodeImage({ prompt: 'Edit', image: 'x', mask: 'data:image/png;base64,AA==' }, {
    operation: 'edit', model: 'image-alias', upstreamModel: 'cn:hunyuan-image-alpha-edit',
  }).requestBody.mask, 'data:image/png;base64,AA==');
  for (const model of ['hunyuan-image-alpha', 'nano-banana-3', 'miora:hunyuan-image-alpha-edit', 'global:hunyuan-image-alpha-edit']) {
    assert.throws(() => decodeImage({ prompt: 'Edit', image: 'x', mask: 'data:image/png;base64,AA==' }, {
      operation: 'edit', model,
    }), /mask is only supported by hunyuan-image-alpha-edit/, model);
  }
});

test('image generate rejects multipart and missing prompt', () => {
  assert.throws(() => protocols.openai_image.decodeRequest({
    body: { kind: 'multipart', fields: { prompt: ['A bird'] }, files: [] },
    model: 'hunyuan-image-alpha', operation: 'generate',
  }), /JSON body/);
  assert.throws(() => decodeImage({ n: 1 }), /prompt is required/);
  assert.throws(() => decodeImage({ prompt: '  ' }), /prompt is required/);
});

test('image submit uses whitelisted JSON and generation/edit endpoints', () => {
  const generated = buildSubmitRequest(imageContext({
    model: 'ignored', prompt: 'A bird', n: 2, size: '1024x1024', response_format: 'b64_json',
    input_reference: 'drop', unknown: 'drop', seconds: 30, wait: true,
  }));
  assert.equal(generated.url, 'http://127.0.0.1:7863/v1/images/generations');
  assert.equal(generated.method, 'POST');
  assert.deepEqual(generated.headers, { Authorization: 'Bearer test-key', 'Content-Type': 'application/json' });
  assert.deepEqual(generated.body, {
    model: 'cn:hunyuan-image-alpha', prompt: 'A bird', n: 1, size: '1024x1024',
  });

  const edited = buildSubmitRequest(imageContext({
    prompt: 'Edit', image: ['data:image/png;base64,AA=='], mask: 'data:image/png;base64,BB==',
    quality: 'high', response_format: 'url',
  }, 'image_to_image', 'hunyuan-image-alpha-edit'));
  assert.equal(edited.url, 'http://127.0.0.1:7863/v1/images/edits');
  assert.deepEqual(edited.body, {
    model: 'cn:hunyuan-image-alpha-edit', prompt: 'Edit', n: 1,
    image: ['data:image/png;base64,AA=='], mask: 'data:image/png;base64,BB==', quality: 'high',
  });
});

test('image submit preserves file placeholders inside body.image', () => {
  const placeholders = [
    { __fileRef: 'file-1', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024 },
    { __fileRef: 'file-2', encoding: 'dataUrl', maxBytes: 8 * 1024 * 1024 },
  ];
  const request = buildSubmitRequest(imageContext({ prompt: 'Edit', image: placeholders }, 'image_to_image'));
  assert.deepEqual(request.body.image, placeholders);
  assert.equal(request.body.image[0].__fileRef, 'file-1');
});

test('image submit preserves base URL path prefixes', () => {
  const request = buildSubmitRequest({ ...imageContext({ prompt: 'A bird' }), baseUrl: 'https://gateway.invalid/prefix/' });
  assert.equal(request.url, 'https://gateway.invalid/prefix/v1/images/generations');
});

test('image parseSubmitResponse returns immediate SUCCESS with public task id', () => {
  const body = { data: [{ url: IMAGE_URL }], size: '1024x1024' };
  const parsed = parseSubmitResponse(imageContext({ prompt: 'A bird' }), { body });
  assert.deepEqual(parsed, {
    taskId: 'public-image-task',
    taskData: body,
    immediate: { status: 'SUCCESS', progress: '100%', url: IMAGE_URL },
  });
});

test('image parseSubmitResponse accepts b64_json-only and mixed items', () => {
  const body = { data: [{ b64_json: 'AA==' }] };
  assert.deepEqual(parseSubmitResponse(imageContext({ prompt: 'A bird' }, 'image_to_image'), { body }), {
    taskId: 'public-image-task', taskData: body,
    immediate: { status: 'SUCCESS', progress: '100%' },
  });
  const mixed = { data: [{ b64_json: 'AA==' }, { url: IMAGE_URL, b64_json: 'BB==' }] };
  assert.equal(parseSubmitResponse(imageContext({ prompt: 'A bird' }), { body: mixed }).immediate.url, IMAGE_URL);
  assert.equal(parseSubmitResponse({ action: 'text_to_image' }, { body }).taskId, 'immediate-image');
});

test('image parseSubmitResponse rejects empty or malformed data', () => {
  for (const body of [null, {}, { data: [] }, { data: [{}] }, { data: ['x'] }, { data: [{ url: '' }] }, { data: [{ b64_json: ' ' }] }, 'ok']) {
    assert.throws(() => parseSubmitResponse(imageContext({ prompt: 'A bird' }), { body }), /panel image response/, JSON.stringify(body));
  }
});

test('image parseSubmitResponse rejects untrusted artifact URLs', () => {
  for (const url of [
    'http://bucket.myqcloud.com/a.png', 'https://evil.com/a.png',
    'https://attacker.qq.com/a.png', 'https://public.miora.qq.com/a.png',
    'https://evilmyqcloud.com/a.png', 'https://myqcloud.com.evil.com/a.png',
    'https://cos.tj-global.qq.com.evil.com/a.png', 'https://bucket.myqcloud.com:70000/a.png',
    'https://user@bucket.myqcloud.com/a.png', 'https://bucket.myqcloud.com//a.png',
  ]) {
    assert.throws(() => parseSubmitResponse(imageContext({ prompt: 'A bird' }), { body: { data: [{ url }] } }),
      /not allowed|absolute HTTPS/, url);
  }
  // A valid HTTPS non-standard port on an allowed COS host is accepted (private
  // gateways and isolated fixtures legitimately use ports other than 443).
  const accepted = parseSubmitResponse(imageContext({ prompt: 'A bird' }), {
    body: { data: [{ url: 'https://bucket.myqcloud.com:8443/a.png' }] },
  });
  assert.equal(accepted.immediate.status, 'SUCCESS');
  assert.equal(accepted.immediate.url, 'https://bucket.myqcloud.com:8443/a.png');
});

test('renderImage maps URL, b64_json, revised_prompt, size, and created', () => {
  assert.deepEqual(protocols.openai_image.render({}, {
    data: {
      created: 1700000000, size: '1024x1024',
      data: [{ url: IMAGE_URL, revised_prompt: 'better' }, { b64_json: 'AA==' }],
      extra: 'drop',
    },
  }), {
    created: 1700000000, size: '1024x1024',
    data: [{ url: IMAGE_URL, revised_prompt: 'better' }, { b64_json: 'AA==' }],
  });
  assert.deepEqual(protocols.openai_image.render({}, { data: { data: [{ url: IMAGE_URL }] } }), {
    data: [{ url: IMAGE_URL }],
  });
  assert.deepEqual(protocols.openai_image.render({}, { data: { data: [{ url: IMAGE_URL, b64_json: 'AA==' }] } }), {
    data: [{ url: IMAGE_URL, b64_json: 'AA==' }],
  });
});

test('renderImage throws on missing, empty, or malformed task data', () => {
  for (const data of [undefined, null, {}, { data: [] }, { data: [{}] }, { data: ['x'] }, 'ok']) {
    assert.throws(() => protocols.openai_image.render({}, { data }), /panel image result/, JSON.stringify(data));
  }
});

test('listArtifacts exposes video only for successful video tasks', () => {
  const video = [{ key: 'video', type: 'video', mimeType: 'video/mp4' }];
  assert.deepEqual(listArtifacts({ status: 'SUCCESS', action: 'text_to_video' }), video);
  assert.deepEqual(listArtifacts({ status: 'SUCCESS', action: 'image_to_video' }), video);
  assert.deepEqual(listArtifacts({ status: 'SUCCESS', action: '' }), video);
  assert.deepEqual(listArtifacts({ status: 'SUCCESS' }), video);
  assert.deepEqual(listArtifacts({ status: 'SUCCESS', action: 'text_to_image' }), []);
  assert.deepEqual(listArtifacts({ status: 'SUCCESS', action: 'image_to_image' }), []);
  assert.deepEqual(listArtifacts({ status: 'IN_PROGRESS', action: 'text_to_video' }), []);
  assert.deepEqual(listArtifacts({ status: 'FAILURE', action: 'text_to_video' }), []);
});

test('buildContentRequest accepts COS and miora hosts with exact credentialless shape', () => {
  const urls = [
    COS_URL,
    'https://x.cos.ap-hongkong.myqcloud.com/a.mp4',
    'https://myqcloud.com/a.mp4',
    'https://cos.tj-global.qq.com/a.mp4',
    'https://sub.cos.tj-global.qq.com/a.mp4',
  ];
  for (const url of urls) {
    assert.deepEqual(buildContentRequest({
      artifactKey: 'video', apiKey: 'test-key', data: { url },
      clientRequest: { method: 'GET', headers: { Range: 'bytes=0-99', Authorization: 'Bearer client-key' } },
    }), { url, method: 'GET', credentialless: true }, url);
  }
  assert.deepEqual(buildContentRequest({
    artifactKey: 'video', data: { url: COS_URL }, clientRequest: { method: 'HEAD', headers: {} },
  }), { url: COS_URL, method: 'HEAD', credentialless: true });
  assert.deepEqual(buildContentRequest({
    artifactKey: 'video', data: { url: `https://${COS_HOST}:443/video.mp4` }, clientRequest: { method: 'get' },
  }), { url: `https://${COS_HOST}:443/video.mp4`, method: 'GET', credentialless: true });
});

test('buildContentRequest reads nested videos/data URLs and rejects other artifact keys', () => {
  for (const data of [{ url: COS_URL }, { videos: [{ url: COS_URL }] }, { data: [{ url: COS_URL }] }]) {
    assert.equal(buildContentRequest({ artifactKey: 'video', data }).url, COS_URL);
  }
  assert.equal(buildContentRequest({ artifactKey: 'video', data: {}, url: COS_URL }).url, COS_URL);
  assert.equal(buildContentRequest({ artifactKey: 'video', data: {}, resultUrl: COS_URL }).url, COS_URL);
  const customPort = buildContentRequest({ artifactKey: 'video', data: { url: `https://${COS_HOST}:8443/video.mp4` } });
  assert.equal(customPort.url, `https://${COS_HOST}:8443/video.mp4`);
  assert.equal(customPort.credentialless, true);
  assert.equal(customPort.headers, undefined);
  assert.throws(() => buildContentRequest({ artifactKey: 'other', data: { url: COS_URL } }), /artifact_not_found/);
  assert.throws(() => buildContentRequest({ artifactKey: 'video', data: {} }), /url is empty/);
});

test('buildContentRequest rejects untrusted, non-HTTPS, credentialed, and malformed URLs', () => {
  for (const url of [
    `http://${COS_HOST}/video.mp4`,
    'https://127.0.0.1/video.mp4',
    'https://evil.com/video.mp4',
    'https://attacker.qq.com/video.mp4',
    'https://public.miora.qq.com/video.mp4',
    'https://evilmyqcloud.com/video.mp4',
    'https://myqcloud.com.evil.com/video.mp4',
    'https://cos.tj-global.qq.com.evil.com/video.mp4',
    `https://${COS_HOST}:70000/video.mp4`,
    `https://${COS_HOST}.attacker.invalid/video.mp4`,
    `https://user:pass@${COS_HOST}/video.mp4`,
    `https://${COS_HOST}./video.mp4`,
    `https://${COS_HOST}%2fattacker.invalid/video.mp4`,
    `https://${COS_HOST}//video.mp4`,
    `https://${COS_HOST}/a//b`,
    `https://${COS_HOST}/video.mp4//`,
    `https://${COS_HOST}/video.mp4#fragment`,
    '/relative/video.mp4',
  ]) {
    assert.throws(() => buildContentRequest({ artifactKey: 'video', data: { url } }), /not allowed|absolute HTTPS/, url);
  }
});

test('video usage reservation defaults to 5 seconds and never prices credit', () => {
  assert.deepEqual(extractUsage(driverContext({ seconds: '5', resolution: '768P' })), {
    seconds: 5, resolution: '768P',
  });
  assert.deepEqual(extractUsage(driverContext({})), { seconds: 5 });
  assert.deepEqual(extractUsage(driverContext({ seconds: 5.5 })), { seconds: 5 });
  assert.deepEqual(extractUsage(driverContext({ seconds: 0 })), { seconds: 5 });
  assert.deepEqual(extractUsage(driverContext({ seconds: -1 })), { seconds: 5 });
  assert.deepEqual(extractUsage(driverContext({ seconds: 'abc' })), { seconds: 5 });
  assert.deepEqual(extractUsage(driverContext({ seconds: 10, resolution: '480p' })), { seconds: 10, resolution: '480P' });
  assert.deepEqual(extractUsage(driverContext({ seconds: 10, resolution: '999P', credit: 99 })), { seconds: 10 });
  assert.equal(extractUsage(driverContext({ seconds: 10 })).credit, undefined);
  // Missing action + no seconds must stay conservative video reservation,
  // never be misclassified as a single generated image.
  assert.deepEqual(extractUsage({ requestBody: { prompt: 'A bird', model: 'minimax-video-h3' } }), { seconds: 5 });
  assert.deepEqual(extractUsage({ requestBody: { prompt: 'A bird', model: 'minimax-video-h3' }, action: 'text_to_video' }), { seconds: 5 });
  assert.deepEqual(extractUsage({ requestBody: { prompt: 'A bird' }, action: 'text_to_image' }), { image_count: 1 });
  assert.deepEqual(extractUsage({ requestBody: { prompt: 'A bird', image: 'data:image/png;base64,AA==' } }), { image_count: 1 });
});

test('miora image size is mutually exclusive with resolution/aspect_ratio, legacy allowed', () => {
  assert.throws(() => decodeImage({ prompt: 'A bird', size: '2048x2048', resolution: '2K' }, { upstreamModel: 'nano-banana-3' }), /mutually exclusive/);
  assert.throws(() => decodeImage({ prompt: 'A bird', size: '2048x2048', aspect_ratio: '16:9' }, { upstreamModel: 'hy-image-3.5-official' }), /mutually exclusive/);
  const legacyDecoded = decodeImage({ prompt: 'A bird', size: '1024x1024', aspect_ratio: '1:1' }, { upstreamModel: 'hunyuan-image-alpha' });
  assert.equal(legacyDecoded.action, 'text_to_image');
  const autoDecoded = decodeImage({ prompt: 'A bird', size: 'auto', aspect_ratio: '16:9' }, { upstreamModel: 'nano-banana-3' });
  assert.equal(autoDecoded.action, 'text_to_image');
});

test('image usage reservation is exactly one image', () => {
  assert.deepEqual(extractUsage(imageContext({ prompt: 'A bird', n: 99 })), { image_count: 1 });
  assert.deepEqual(extractUsage(imageContext({ prompt: 'Edit' }, 'image_to_image')), { image_count: 1 });
});

test('video completion usage reads seconds, size, output_video_duration, and credit zero', () => {
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: '5', size: '2K', usage: { credit: 1 } }), {
    seconds: 5, resolution: '2K', credit: 1,
  });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 8, resolution: '768P', usage: { credit: 0 } }), {
    seconds: 8, resolution: '768P', credit: 0,
  });
  assert.deepEqual(extractUsageOnComplete({}, {}, { usage: { output_video_duration: 12, credit: 0 }, size: '480P' }), {
    seconds: 12, resolution: '480P', credit: 0,
  });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, credit: 0 }), { seconds: 5, credit: 0 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, usage: { credit: '0' } }), { seconds: 5, credit: 0 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, usage: {} }), { seconds: 5 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5 }), { seconds: 5 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, credit: -1 }), { seconds: 5 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, credit: null }), { seconds: 5 });
  assert.deepEqual(extractUsageOnComplete({}, {}, { seconds: 5, credit: '' }), { seconds: 5 });
});

test('image completion usage counts delivered data items and preserves credit zero', () => {
  const ctx = { action: 'text_to_image' };
  assert.deepEqual(extractUsageOnComplete(ctx, {}, { data: [{ url: IMAGE_URL }], usage: { credit: 0 } }), {
    image_count: 1, credit: 0,
  });
  assert.deepEqual(extractUsageOnComplete(ctx, {}, { data: [{ b64_json: 'AA==' }], usage: {} }), { image_count: 1 });
  assert.deepEqual(extractUsageOnComplete(ctx, {}, { data: [{ b64_json: 'AA==' }] }), { image_count: 1 });
  assert.deepEqual(extractUsageOnComplete(ctx, {}, { data: [], usage: { credit: 1 } }), { credit: 1 });
  assert.deepEqual(extractUsageOnComplete({ action: 'image_to_image' }, {}, { data: [{ b64_json: 'AA==' }], usage: { credit: 2 } }), {
    image_count: 1, credit: 2,
  });
});

test('usage hooks handle non-object and immediate image bodies without crashing', () => {
  assert.deepEqual(extractUsageOnComplete({}, {}, null), {});
  assert.deepEqual(extractUsageOnComplete({}, {}, 'failed'), {});
  assert.deepEqual(extractUsageOnSubmit({}, null), {});
  assert.deepEqual(extractUsageOnSubmit({ action: 'text_to_image' }, { data: [{ b64_json: 'AA==' }], usage: { credit: 0 } }), {
    image_count: 1, credit: 0,
  });
  assert.deepEqual(extractUsageOnSubmit({}, { data: [{ url: IMAGE_URL }] }), { image_count: 1 });
  assert.deepEqual(extractUsageOnSubmit({}, { object: 'video', data: [{ url: COS_URL }], status: 'completed', seconds: '6', size: '768P' }), {
    seconds: 6, resolution: '768P',
  });
});

test('video render strips private ids and inline COS result arrays', () => {
  const rendered = protocols.openai_video.render({}, {
    task_id: 'public-id',
    data: {
      id: 'private-id', task_id: 'private-id', poll: 'x', url: COS_URL,
      data: [{ url: COS_URL }], videos: [{ url: COS_URL }],
      status: 'completed', progress: 100, seconds: '5', size: '768P',
    },
  });
  assert.equal(rendered.id, 'public-id');
  assert.equal(rendered.status, 'completed');
  assert.equal(rendered.progress, 100);
  assert.equal(rendered.seconds, '5');
  assert.equal(rendered.url, undefined);
  assert.equal(rendered.data, undefined);
  assert.equal(rendered.videos, undefined);
  assert.equal(rendered.task_id, undefined);
  assert.equal(rendered.poll, undefined);
});

test('forwards the actual MiniMax request to Panel and preserves the task response', async (t) => {
  let upstream;
  const server = createServer((req, res) => {
    let body = '';
    req.setEncoding('utf8');
    req.on('data', (chunk) => { body += chunk; });
    req.on('end', () => {
      upstream = { url: req.url, authorization: req.headers.authorization, body: JSON.parse(body) };
      res.writeHead(200, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify({ id: 'panel-fixture-id', status: 'queued' }));
    });
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const decoded = decodeVideo({ prompt: 'A bird' });
  const request = buildSubmitRequest({
    ...driverContext(decoded.requestBody), baseUrl: `http://127.0.0.1:${server.address().port}`,
  });
  const response = await fetch(request.url, {
    method: request.method, headers: request.headers, body: JSON.stringify(request.body),
  });
  assert.equal(response.status, 200);
  assert.equal(upstream.url, '/v1/videos/generations');
  assert.equal(upstream.authorization, 'Bearer test-key');
  assert.deepEqual(upstream.body, { model: 'cn:minimax-video-h3', prompt: 'A bird', wait: false });
  const body = await response.json();
  assert.equal(parseSubmitResponse({}, { body }).taskId, 'panel-fixture-id');
});

test('builds every request and decodes both protocols when moejs has no URL global', () => {
  const original = globalThis.URL;
  try {
    globalThis.URL = undefined;
    assert.equal(buildSubmitRequest(driverContext({ prompt: 'A bird' })).url,
      'http://127.0.0.1:7863/v1/videos/generations');
    assert.equal(buildSubmitRequest(imageContext({ prompt: 'A bird' })).url,
      'http://127.0.0.1:7863/v1/images/generations');
    assert.equal(buildSubmitRequest(imageContext({ prompt: 'Edit', image: ['x'] }, 'image_to_image')).url,
      'http://127.0.0.1:7863/v1/images/edits');
    assert.equal(buildQueryRequest({ baseUrl: meta.baseUrl, apiKey: 'test-key', taskId: 'task' }).url,
      'http://127.0.0.1:7863/v1/videos/task');
    assert.equal(buildContentRequest({ artifactKey: 'video', data: { url: COS_URL } }).url, COS_URL);
    assert.equal(decodeVideo({ prompt: 'A bird' }).action, 'text_to_video');
    assert.equal(decodeImage({ prompt: 'A bird' }).action, 'text_to_image');
    assert.equal(decodeImage({ prompt: 'Edit', image: 'x' }, { operation: 'edit' }).action, 'image_to_image');
    assert.equal(parseSubmitResponse(imageContext({ prompt: 'A bird' }), { body: { data: [{ url: IMAGE_URL }] } }).immediate.status, 'SUCCESS');
  } finally {
    globalThis.URL = original;
  }
});

test('official fixture cases pass with exact JSON equality or substring errors', async (t) => {
  assert.ok(Array.isArray(fixture.cases));
  assert.ok(fixture.cases.length >= 12);
  for (const fixtureCase of fixture.cases) {
    await t.test(fixtureCase.name, () => {
      const hook = plugin[fixtureCase.hook];
      assert.equal(typeof hook, 'function', fixtureCase.hook);
      if (fixtureCase.expectedError) {
        assert.throws(() => hook(...fixtureCase.args), (error) => {
          assert.ok(String(error.message).includes(fixtureCase.expectedError),
            `${error.message} must contain ${fixtureCase.expectedError}`);
          return true;
        });
      } else {
        assert.deepEqual(hook(...fixtureCase.args), fixtureCase.expected);
      }
    });
  }
});
