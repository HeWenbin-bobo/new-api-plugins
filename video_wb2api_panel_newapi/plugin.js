// WorkBuddy's resolution ladder. Usage is only reported for these values so an
// unexpected upstream string can never invalidate the seconds/credit facts.
const USAGE_RESOLUTIONS = ["720P", "768P", "1080P", "2K", "1440P", "4K", "480P"];
const RESOLUTION_SET = new Set(USAGE_RESOLUTIONS);

const VIDEO_MODELS = [
  "minimax-video-h3",
  "global:minimax-video-h3",
  "kling-video-v3",
  "global:kling-video-v3",
  "global:minimax-h3",
  "wan-3.0",
  "global:wan-3.0",
  "custom-model-happywan",
  "global:custom-model-happywan",
  "custom-model-happywan-prime",
  "global:custom-model-happywan-prime",
  "seedance-2.5",
  "global:seedance-2.5",
  "pixverse-video-v7-f",
  "global:pixverse-video-v7-f",
  "cn:kling-video-v4",
  "cn:kling-video-v4-flash",
  "cn:kling-video-v4.5-preview",
  "cn:minimax-video-h3-highspeed",
  "cn:minimax-video-h3-lite",
  "cn:pixverse-video-v7",
];

const IMAGE_MODELS = [
  "hunyuan-image-alpha",
  "hunyuan-image-alpha-edit",
  "global:hy-image-3.5",
  "hy-image-3.5",
  "hy-image-3.5-official",
  "global:hy-image-3.5-official",
  "nano-banana-3",
  "global:nano-banana-3",
  "midjourney-v8.2",
  "global:midjourney-v8.2",
  "gpt-image-2.6-sunburst-f",
  "global:gpt-image-2.6-sunburst-f",
  "cn:hy-image-3.5-preview",
  "cn:kling-image-v4",
  "cn:minimax-image-h3",
  "cn:minimax-image-h3-highspeed",
];

const LEGACY_CN_MODELS = new Set([
  "minimax-video-h3",
  "kling-video-v3",
  "hunyuan-image-alpha",
  "hunyuan-image-alpha-edit",
]);

const IMAGE_USAGE_SCHEMA = {
  image_count: {
    type: "number",
    unit: "count",
    description: { en: "Generated image count", zh: "生成图片张数" },
  },
  credit: {
    type: "number",
    unit: "credit",
    description: { en: "WorkBuddy credit unit price", zh: "WorkBuddy 积分单价" },
  },
};

export const meta = {
  apiVersion: 1,
  key: "workbuddy-panel-video",
  name: "WorkBuddy Panel Video",
  icon: "Kling.Color",
  description: {
    en: "Video and image generation through a workbuddy2api-panel gateway, including miora models",
    zh: "通过 workbuddy2api-panel 网关生成视频和图片（含 miora 模型）",
  },
  version: "1.3.0",
  author: { name: "Local" },
  baseUrl: "http://127.0.0.1:7863",
  allowedHosts: [
    "aigc-output-video-1326893053.cos.ap-guangzhou.myqcloud.com",
    "cos.tj-global.qq.com",
  ],
  models: [...VIDEO_MODELS, ...IMAGE_MODELS],
  fetchMode: "per_task",
  protocols: [
    { name: "openai_video", models: VIDEO_MODELS },
    { name: "openai_image", models: IMAGE_MODELS },
  ],
  usageSchema: {
    seconds: {
      type: "number",
      unit: "second",
      description: { en: "Video generation unit price", zh: "视频生成单价" },
    },
    resolution: {
      enum: USAGE_RESOLUTIONS,
      description: { en: "Output video resolution", zh: "输出视频分辨率" },
    },
    credit: {
      type: "number",
      unit: "credit",
      description: { en: "WorkBuddy credit unit price", zh: "WorkBuddy 积分单价" },
    },
  },
  usageExamples: [
    { label: "720P · 5s", facts: { seconds: 5, resolution: "720P", credit: 1 } },
    { label: "1080P · 10s", facts: { seconds: 10, resolution: "1080P", credit: 1 } },
  ],
  usageProfiles: [
    {
      models: IMAGE_MODELS,
      schema: IMAGE_USAGE_SCHEMA,
      examples: [{ label: "1 image", facts: { image_count: 1, credit: 1 } }],
    },
  ],
};

const VIDEO_INPUT_IMAGE_BYTES = 2 * 1024 * 1024;
const IMAGE_INPUT_IMAGE_BYTES = 8 * 1024 * 1024;
const PANEL_VIDEO_BODY_BUDGET = 3_800_000; // Panel videoMaxBody = 4 MiB
const PANEL_IMAGE_BODY_BUDGET = 60 * 1024 * 1024; // Panel default 64 MiB
const MAX_IMAGE_INPUT_FILES = 14;
const IMAGE_AGGREGATE_RAW_BUDGET = 40 * 1024 * 1024;

// UTF-8 length without Buffer/TextEncoder (moejs has no Node/browser globals).
function utf8Length(value) {
  let length = 0;
  for (const char of value) {
    const cp = char.codePointAt(0);
    length += cp <= 0x7f ? 1 : cp <= 0x7ff ? 2 : cp <= 0xffff ? 3 : 4;
  }
  return length;
}

function assertPanelBodySize(body, image) {
  const limit = image ? PANEL_IMAGE_BODY_BUDGET : PANEL_VIDEO_BODY_BUDGET;
  const size = utf8Length(JSON.stringify(body));
  if (size > limit) {
    throw new Error("request body exceeds the Panel gateway limit after base64 expansion");
  }
}
const IMAGE_ACTIONS = new Set(["text_to_image", "image_to_image"]);
const IMAGE_BODY_FIELDS = [
  "prompt", "n", "image", "mask", "size", "resolution", "aspect_ratio",
  "quality", "background", "output_format", "footnote", "watermark",
];
const IMAGE_OPTIONAL_INPUT_FIELDS = [
  "size", "quality", "resolution", "aspect_ratio", "background",
  "output_format", "footnote", "watermark",
];
const IMAGE_REJECTED_FIELDS = [
  "complexity", "svg", "frame_count", "frame_duration_ms", "markup", "input_fidelity",
];
const IMAGE_FORMATS = new Set(["png", "jpeg", "jpg", "webp"]);

function text(value) {
  return typeof value === "string" ? value.trim() : "";
}

function object(value) {
  return value && typeof value === "object" && !Array.isArray(value) ? value : null;
}

function isImageAction(ctx) {
  if (IMAGE_ACTIONS.has(ctx.action)) return true;
  if (ctx.action) return false;
  const req = object(ctx.requestBody) || {};
  // Only explicit image payloads count as images when the persisted action is
  // unavailable. A video request without seconds/action must keep conservative
  // video reservation (seconds=5), not be misreported as one generated image.
  return req.image !== undefined || req.mask !== undefined;
}

function positiveInteger(value) {
  if (value === undefined || value === null || value === "") return undefined;
  if (typeof value === "string" && !/^\d+$/.test(value.trim())) {
    throw new Error("seconds must be a positive decimal integer (positive integer)");
  }
  if (typeof value !== "number" && typeof value !== "string") {
    throw new Error("seconds must be a positive integer");
  }
  const seconds = Number(value);
  if (!Number.isSafeInteger(seconds) || seconds <= 0) {
    throw new Error("seconds must be a positive integer");
  }
  return seconds;
}

function positiveSeconds(value) {
  if (value === undefined || value === null || value === "") return undefined;
  if (typeof value !== "number" && typeof value !== "string") return undefined;
  const seconds = Number(value);
  if (!Number.isInteger(seconds) || seconds <= 0) return undefined;
  return seconds;
}

function panelModel(model) {
  const trimmed = text(model);
  if (!trimmed) throw new Error("model is required");
  if (/^(?:cn|global|miora):/.test(trimmed)) return trimmed;
  return LEGACY_CN_MODELS.has(trimmed) ? "cn:" + trimmed : trimmed;
}

function multipartTextFields(body) {
  const fields = {};
  for (const name of Object.keys(body.fields || {})) {
    const values = body.fields[name];
    if (values.length !== 1) throw new Error(name + " must be provided once");
    fields[name] = values[0];
  }
  return fields;
}

function decodeVideoRequest(ctx) {
  const body = ctx.body;
  if (!body || (body.kind !== "json" && body.kind !== "multipart")) {
    throw new Error("JSON or multipart body required");
  }

  let req;
  let file;
  if (body.kind === "json") {
    req = object(body.value);
    if (!req) throw new Error("JSON object required");
  } else {
    req = multipartTextFields(body);
    for (const item of body.files || []) {
      if (item.field !== "input_reference") {
        throw new Error("unexpected file field: " + item.field);
      }
      if (file) throw new Error("input_reference must be provided once");
      file = item;
    }
  }

  if (!text(req.prompt)) throw new Error("prompt is required");
  const seconds = positiveInteger(req.seconds === undefined ? req.duration : req.seconds);
  const normalized = { ...req, model: ctx.model };
  delete normalized.duration;
  delete normalized.wait;
  if (seconds !== undefined) normalized.seconds = seconds;
  else delete normalized.seconds;

  if (file) {
    if (text(req.input_reference) || text(req.image)) {
      throw new Error("input_reference file and image URL are mutually exclusive");
    }
    // Panel's video route is JSON only with a 4 MiB body cap, so the decoded
    // first frame belongs under `image` as a small data URL, never a raw string
    // `input_reference` (which miora ignores and legacy forwards unwrapped).
    normalized.image = {
      __fileRef: file.ref,
      encoding: "dataUrl",
      maxBytes: VIDEO_INPUT_IMAGE_BYTES,
    };
    delete normalized.input_reference;
  } else if (normalized.image === undefined && req.input_reference !== undefined) {
    const reference = object(req.input_reference);
    const image = text(reference ? reference.image_url : req.input_reference);
    if (image) normalized.image = image;
    delete normalized.input_reference;
  } else {
    delete normalized.input_reference;
  }
  const action = normalized.image || normalized.first_frame || normalized.last_image ||
    normalized.reference_images || normalized.reference_videos || normalized.reference_audios
    ? "image_to_video" : "text_to_video";
  return { kind: "submit", model: ctx.model, action, requestBody: normalized };
}

function normalizeImageReference(value, field) {
  if (typeof value === "string") {
    if (!text(value)) throw new Error(field + " must not be blank");
    return [value];
  }
  if (!Array.isArray(value) || value.length === 0) {
    throw new Error(field + " must be a non-empty string or array of strings");
  }
  return value.map((item) => {
    if (typeof item !== "string" || !text(item)) {
      throw new Error(field + " items must be non-empty strings");
    }
    return item;
  });
}

function validateImageMask(ctx, mask) {
  if (!mask) return;
  const model = text(ctx.upstreamModel) || text(ctx.model);
  const bare = model.replace(/^miora:/, "");
  if (model.startsWith("miora:") || bare.replace(/^cn:/, "") !== "hunyuan-image-alpha-edit") {
    throw new Error("mask is only supported by hunyuan-image-alpha-edit on Panel");
  }
}

function isLegacyImageModelName(model) {
  const trimmed = text(model);
  if (trimmed.startsWith("miora:")) return false;
  return trimmed === "hunyuan-image-alpha" || trimmed === "cn:hunyuan-image-alpha" ||
    trimmed === "hunyuan-image-alpha-edit" || trimmed === "cn:hunyuan-image-alpha-edit" ||
    trimmed === "global:hy-image-3.5";
}

function validateImageSizeExclusion(ctx, req) {
  const size = text(req.size);
  if (!size || size.toLowerCase() === "auto") return;
  if (!text(req.resolution) && !text(req.aspect_ratio)) return;
  const model = text(ctx.upstreamModel) || text(ctx.model);
  if (!isLegacyImageModelName(model)) {
    throw new Error("size is mutually exclusive with resolution/aspect_ratio on miora models");
  }
}

function decodeImageRequest(ctx) {
  const body = ctx.body;
  if (!body || (body.kind !== "json" && body.kind !== "multipart")) {
    throw new Error("JSON or multipart body required");
  }
  const isEdit = ctx.operation === "edit";
  const normalized = { model: ctx.model };
  let imageFiles = [];
  let maskFile;

  let req;
  if (body.kind === "json") {
    req = object(body.value);
    if (!req) throw new Error("JSON object required");
  } else {
    if (!isEdit) throw new Error("image generation requires a JSON body");
    req = multipartTextFields(body);
    for (const item of body.files || []) {
      if (item.field === "image" || item.field === "image[]" || item.field === "images") {
        imageFiles.push(item);
      } else if (item.field === "mask") {
        if (maskFile) throw new Error("mask must be provided once");
        maskFile = item;
      } else {
        throw new Error("unexpected file field: " + item.field);
      }
    }
  }

  for (const field of IMAGE_REJECTED_FIELDS) {
    if (req[field] !== undefined && req[field] !== null) {
      throw new Error(field + " is not supported by the Panel gateway");
    }
  }
  const format = text(req.output_format).toLowerCase();
  if (req.output_format !== undefined && req.output_format !== null &&
      req.output_format !== "" && !IMAGE_FORMATS.has(format)) {
    throw new Error("output_format must be png, jpeg, jpg, or webp");
  }
  if (req.n !== undefined && req.n !== null && req.n !== "" &&
      (typeof req.n !== "number" && typeof req.n !== "string" || Number(req.n) !== 1)) {
    throw new Error("n must be 1 on the Panel gateway");
  }
  if (!text(req.prompt)) throw new Error("prompt is required");
  validateImageSizeExclusion(ctx, req);

  normalized.prompt = req.prompt;
  normalized.n = 1;
  for (const field of IMAGE_OPTIONAL_INPUT_FIELDS) {
    if (req[field] === undefined) continue;
    normalized[field] = field === "watermark" && typeof req[field] === "string"
      ? req[field] === "true"
      : req[field];
  }
  // response_format is host-owned; wait is never meaningful on a synchronous API.
  delete normalized.response_format;
  delete normalized.wait;

  if (isEdit) {
    const slots = imageFiles.length + (maskFile ? 1 : 0);
    if (slots > MAX_IMAGE_INPUT_FILES) {
      throw new Error("too many image inputs for the Panel gateway");
    }
    const perFileBytes = slots > 0
      ? Math.min(IMAGE_INPUT_IMAGE_BYTES, Math.floor(IMAGE_AGGREGATE_RAW_BUDGET / slots))
      : IMAGE_INPUT_IMAGE_BYTES;
    if (imageFiles.length > 0) {
      normalized.image = imageFiles.map((item) => ({
        __fileRef: item.ref,
        encoding: "dataUrl",
        maxBytes: perFileBytes,
      }));
    } else {
      const source = req.image !== undefined ? req.image : req.images;
      if (source === undefined) throw new Error("image is required for image edits");
      normalized.image = normalizeImageReference(source, "image");
    }
    if (maskFile) {
      normalized.mask = {
        __fileRef: maskFile.ref,
        encoding: "dataUrl",
        maxBytes: perFileBytes,
      };
    } else if (typeof req.mask === "string" && text(req.mask)) {
      normalized.mask = req.mask;
    } else if (req.mask !== undefined && req.mask !== null && req.mask !== "") {
      throw new Error("mask must be a data URL or HTTPS URL string");
    }
    delete normalized.images;
  }
  validateImageMask(ctx, normalized.mask);

  return {
    kind: "submit",
    model: ctx.model,
    action: isEdit ? "image_to_image" : "text_to_image",
    requestBody: normalized,
  };
}

function isAllowedArtifactHost(hostname) {
  return hostname === "myqcloud.com" || hostname.endsWith(".myqcloud.com") ||
    hostname === "cos.tj-global.qq.com" || hostname.endsWith(".cos.tj-global.qq.com");
}

function artifactUrl(value, label) {
  // moejs has no URL constructor: restricted absolute-HTTPS parsing only.
  const resultUrl = text(value);
  const match = /^https:\/\/([^/?#]+)(\/[^?#]*)?(\?[^#]*)?$/.exec(resultUrl);
  if (!match || (match[2] || "").includes("//")) {
    throw new Error(label + " must be an absolute HTTPS URL");
  }
  const authority = match[1];
  if (authority.includes("@") || !/^[A-Za-z0-9.-]+(?::\d+)?$/.test(authority)) {
    throw new Error(label + " host is not allowed");
  }
  const colon = authority.lastIndexOf(":");
  const hostname = (colon < 0 ? authority : authority.slice(0, colon)).toLowerCase();
  const port = colon < 0 ? "" : authority.slice(colon + 1);
  // Artifact hosts are Tencent COS endpoints reached over HTTPS. Standard COS
  // uses 443, but private gateways and isolated test fixtures legitimately use
  // other ports; rejecting a valid HTTPS port would break those deployments
  // without adding any security value (the COS hostname allowlist still applies).
  if ((port && (Number(port) < 1 || Number(port) > 65535)) || !isAllowedArtifactHost(hostname)) {
    throw new Error(label + " host is not allowed");
  }
  return resultUrl;
}

function findResultUrl(data, ctx = {}) {
  const videos = Array.isArray(data.videos) ? data.videos : [];
  const results = Array.isArray(data.data) ? data.data : [];
  return text(ctx.url) || text(ctx.resultUrl) || text(data.url) ||
    text(object(videos[0]) && videos[0].url) ||
    text(object(results[0]) && results[0].url);
}

function contentUrl(ctx) {
  const data = object(ctx.data) || {};
  const resultUrl = findResultUrl(data, ctx);
  if (!resultUrl) throw new Error("panel video result url is empty");
  return artifactUrl(resultUrl, "panel video result url");
}

function failureReason(data) {
  const error = object(data.error);
  const reason = text(error && error.message) || text(data.error) || "video generation failed";
  return reason
    .replace(/https?:\/\/[^\s<>"']+/gi, "[URL]")
    .replace(/\b(authorization\s*:\s*(?:bearer|basic)\s+|api[_-]?key\s*[:=]\s*|token\s*[:=]\s*)[^\s,;]+/gi, "$1[REDACTED]")
    .replace(/[\x00-\x20\x7f]+/g, " ").trim().slice(0, 300);
}

function validIpv6(host) {
  if (!/^\[[0-9A-Fa-f:.]+\]$/.test(host)) return false;
  let address = host.slice(1, -1);
  if (address.includes(".")) {
    const colon = address.lastIndexOf(":");
    const parts = address.slice(colon + 1).split(".");
    if (parts.length !== 4 || parts.some((part) =>
      !/^\d{1,3}$/.test(part) || Number(part) > 255 || (part.length > 1 && part.startsWith("0")))) {
      return false;
    }
    address = address.slice(0, colon + 1) + "0:0";
  }
  const halves = address.split("::");
  if (halves.length > 2) return false;
  const groups = halves.flatMap((half) => half ? half.split(":") : []);
  if (groups.some((group) => !/^[0-9A-Fa-f]{1,4}$/.test(group))) return false;
  return halves.length === 2 ? groups.length < 8 : groups.length === 8;
}

function gatewayUrl(baseUrl, path) {
  // moejs has no browser URL constructor; use deliberately restricted parsing.
  const raw = text(baseUrl);
  const match = /^(https?):\/\/([^/?#]+)([/?#].*)?$/.exec(raw);
  if (!match) throw new Error("panel base url must be an absolute HTTP(S) URL");
  const scheme = match[1], authority = match[2], suffix = match[3] || "";
  const parsedAuthority = /^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]+)(?::(\d+))?$/.exec(authority);
  const port = parsedAuthority && parsedAuthority[2];
  if (authority.includes("@") || !parsedAuthority ||
      (parsedAuthority[1].startsWith("[") && !validIpv6(parsedAuthority[1])) ||
      (port && (Number(port) < 1 || Number(port) > 65535)) ||
      suffix.includes("?") || suffix.includes("#")) {
    throw new Error("panel base url must be an absolute HTTP(S) URL without credentials");
  }
  return scheme + "://" + authority + suffix.replace(/\/+$/, "") + path;
}

function selectedModel(ctx) {
  const model = text(ctx.upstreamModel) || text(ctx.model);
  if (!model) throw new Error("model is required");
  return model;
}

function imageSubmitBody(ctx, requestBody) {
  // Defense in depth: direct submit callers (fixtures, generic task driver) may
  // bypass decodeRequest, so miora mask/size rules must also hold at submission.
  validateImageMask(ctx, requestBody.mask);
  validateImageSizeExclusion(ctx, requestBody);
  const body = { model: panelModel(selectedModel(ctx)) };
  for (const field of IMAGE_BODY_FIELDS) {
    if (requestBody[field] !== undefined) body[field] = requestBody[field];
  }
  body.n = 1;
  if (body.image !== undefined) {
    body.image = Array.isArray(body.image) ? [...body.image] : [body.image];
  }
  return body;
}

/** @param {object} ctx new-api DriverContext. @returns {object} request descriptor. */
export function buildSubmitRequest(ctx) {
  const requestBody = object(ctx.requestBody);
  if (!requestBody || !text(requestBody.prompt)) throw new Error("prompt is required");
  const image = isImageAction(ctx);
  const body = image ? imageSubmitBody(ctx, requestBody) : {
    ...requestBody,
    model: panelModel(selectedModel(ctx)),
    wait: false,
  };
  if (!image) {
    delete body.duration;
    delete body.response_format;
  }
  assertPanelBodySize(body, image);
  const path = image
    ? (ctx.action === "image_to_image" || (!ctx.action && requestBody.image !== undefined)
      ? "/v1/images/edits" : "/v1/images/generations")
    : "/v1/videos/generations";
  return {
    url: gatewayUrl(ctx.baseUrl, path),
    method: "POST",
    headers: {
      Authorization: "Bearer " + ctx.apiKey,
      "Content-Type": "application/json",
    },
    body,
    action: ctx.action,
  };
}

/** @param {object} ctx new-api DriverContext. @param {object} resp upstream response. */
export function parseSubmitResponse(ctx, resp) {
  const body = object(resp.body);
  if (IMAGE_ACTIONS.has(ctx.action)) {
    if (!body || !Array.isArray(body.data) || body.data.length === 0) {
      throw new Error("panel image response must contain a non-empty data array");
    }
    let firstUrl = "";
    for (const item of body.data) {
      const entry = object(item);
      if (!entry) throw new Error("panel image response items must be objects");
      if (text(entry.url)) {
        const url = artifactUrl(entry.url, "panel image result url");
        if (!firstUrl) firstUrl = url;
      } else if (!text(entry.b64_json)) {
        throw new Error("panel image response items require url or b64_json");
      }
    }
    const taskId = text(ctx.publicTaskId) || text(body.id) || text(body.task_id) || "immediate-image";
    return {
      taskId,
      taskData: body,
      immediate: {
        status: "SUCCESS",
        progress: "100%",
        ...(firstUrl ? { url: firstUrl } : {}),
      },
    };
  }
  const taskId = body && (text(body.id) || text(body.task_id));
  if (!taskId) throw new Error("upstream task id is empty");
  return { taskId, taskData: body };
}

/** @param {object} ctx new-api TaskQueryContext. @returns {object} request descriptor. */
export function buildQueryRequest(ctx) {
  return {
    url: gatewayUrl(ctx.baseUrl, "/v1/videos/" + encodeURIComponent(ctx.taskId)),
    method: "GET",
    headers: { Authorization: "Bearer " + ctx.apiKey },
  };
}

/** @param {object} ctx new-api TaskQueryContext. @param {object} body decoded upstream body. */
export function parseTaskResult(ctx, body) {
  const data = object(body);
  if (!data) return { status: "UNKNOWN", reason: "upstream response must be a JSON object" };
  const statuses = {
    queued: "QUEUED",
    pending: "QUEUED",
    submitted: "SUBMITTED",
    processing: "IN_PROGRESS",
    in_progress: "IN_PROGRESS",
    running: "IN_PROGRESS",
    completed: "SUCCESS",
    succeeded: "SUCCESS",
    failed: "FAILURE",
    rejected: "FAILURE",
    cancelled: "FAILURE",
    lost: "FAILURE",
  };
  const status = statuses[data.status];
  if (!status) {
    return { status: "UNKNOWN", reason: "unrecognized status: " + String(data.status || "") };
  }
  const result = { status };
  if (status === "SUCCESS") {
    const url = findResultUrl(data);
    if (url) result.url = url;
  }
  const progress = Number(data.progress);
  if (status !== "SUCCESS" && Number.isFinite(progress) && progress > 0 && progress < 100) {
    result.progress = String(progress) + "%";
  }
  if (status === "FAILURE") result.reason = failureReason(data);
  return result;
}

export function listArtifacts(task) {
  if (task.status !== "SUCCESS" || IMAGE_ACTIONS.has(task.action)) return [];
  return [{ key: "video", type: "video", mimeType: "video/mp4" }];
}

export function buildContentRequest(ctx) {
  if (ctx.artifactKey !== "video") throw new Error("artifact_not_found");
  const clientMethod = text(ctx.clientRequest && ctx.clientRequest.method).toUpperCase();
  return {
    url: contentUrl(ctx),
    method: clientMethod === "HEAD" ? "HEAD" : "GET",
    // Panel 成品是 COS 直链：零请求头、零凭据，Panel key 与客户端头都不出 New API。
    // New API 宿主的 media 代理自行转发客户端 Range/条件头。
    credentialless: true,
  };
}

function reportedCredit(value) {
  if (value === undefined || value === null || value === "") return undefined;
  const credit = Number(value);
  return Number.isFinite(credit) && credit >= 0 ? credit : undefined;
}

function isImageUsageBody(ctx, data) {
  if (IMAGE_ACTIONS.has(ctx.action)) return true;
  if (ctx.action) return false;
  return data.object !== "video" && Array.isArray(data.data) && data.status === undefined;
}

function completionUsage(ctx, body) {
  const data = object(body);
  if (!data) return {};
  const usage = {};
  if (isImageUsageBody(ctx, data)) {
    if (Array.isArray(data.data) && Number.isInteger(data.data.length) && data.data.length >= 1) {
      usage.image_count = data.data.length;
    }
  } else {
    const seconds = positiveSeconds(data.seconds) ??
      positiveSeconds(object(data.usage) && data.usage.output_video_duration);
    if (seconds !== undefined) usage.seconds = seconds;
    const resolution = text(data.resolution || data.size).toUpperCase();
    if (RESOLUTION_SET.has(resolution)) usage.resolution = resolution;
  }
  const credit = reportedCredit(object(data.usage) && data.usage.credit) ??
    reportedCredit(data.credit);
  if (credit !== undefined) usage.credit = credit;
  return usage;
}

export function extractUsage(ctx) {
  if (isImageAction(ctx)) return { image_count: 1 };
  const req = object(ctx.requestBody) || {};
  const usage = { seconds: positiveSeconds(req.seconds) ?? 5 };
  const resolution = text(req.resolution).toUpperCase();
  if (RESOLUTION_SET.has(resolution)) usage.resolution = resolution;
  return usage;
}

export function extractUsageOnComplete(ctx, result, body) {
  return completionUsage(ctx, body);
}

export function extractUsageOnSubmit(ctx, body) {
  return completionUsage(ctx, body);
}

function renderImage(ctx, task) {
  const data = object(task.data) || {};
  if (!Array.isArray(data.data) || data.data.length === 0) {
    throw new Error("panel image result must contain a non-empty data array");
  }
  const items = data.data.map((item) => {
    const entry = object(item);
    if (!entry || (!text(entry.url) && !text(entry.b64_json))) {
      throw new Error("panel image result items require url or b64_json");
    }
    const rendered = {};
    if (text(entry.url)) rendered.url = entry.url;
    if (text(entry.b64_json)) rendered.b64_json = entry.b64_json;
    if (typeof entry.revised_prompt === "string") rendered.revised_prompt = entry.revised_prompt;
    return rendered;
  });
  return {
    ...(typeof data.created === "number" ? { created: data.created } : {}),
    ...(typeof data.size === "string" && text(data.size) ? { size: data.size } : {}),
    data: items,
  };
}

export const protocols = {
  openai_video: {
    decodeRequest: decodeVideoRequest,
    render: function (ctx, task) {
      const data = object(task.data) || {};
      // Do not expose the upstream task id or expiring signed COS URL to clients.
      // Clients download through GET /v1/videos/{public-id}/content, whose target
      // is restricted to the COS suffix allowlist by contentUrl().
      const { id, task_id, poll, url, data: results, videos, ...extensions } = data;
      return { ...extensions, id: task.task_id };
    },
  },
  openai_image: {
    decodeRequest: decodeImageRequest,
    render: renderImage,
  },
};
