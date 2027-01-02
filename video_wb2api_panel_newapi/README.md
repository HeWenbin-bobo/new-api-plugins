# WorkBuddy Panel Video

用于 **New API** 的任务插件，把 **WorkBuddy2API Panel** 的视频与图片生成能力接入 OpenAI Video / Images 风格接口。

这是基于 Hub 版插件为 Panel 协议专门适配的独立插件，不是 New API 或 WorkBuddy 官方发布包。

## 版本

`1.3.0`

- 视频：`openai_video`，由 New API 提交、轮询并提供 `/content` 下载。
- 图片：`openai_image`，同步返回 OpenAI ImageResponse；Panel 本身没有图片任务轮询接口，插件用 `immediate` 完成任务。
- 同一渠道、同一插件 key：`workbuddy-panel-video`。

**前置要求：New API 必须支持 `openai_image`、按协议限定 `models`、`usageProfiles` 以及 `credentialless` 成品请求（本版本在 `v1.0.0` 正式版上验证；`openai_image` 与 `credentialless` 自 `v1.0.0-rc.53` 起具备）。旧版 New API 可能拒绝这些字段，不能按旧版 rc.48 的安装经验直接升级。**

## 支持模型

`meta.models` 共 37 个；`openai_video` 与 `openai_image` 的模型范围互不重叠。1.3.0 根据 2027-01-02 真实 CN 账号 `capabilities` 补入 10 个 CN miora 模型，保留此前全部 legacy、跨域兼容裸 ID 与 `global:` 声明。

### 视频模型（21 个）

| 类别 | 模型 |
|---|---|
| 国内版 legacy | `minimax-video-h3`、`kling-video-v3` |
| 国际版 legacy | `global:minimax-video-h3`、`global:kling-video-v3` |
| 国际版 miora（观测样例） | `global:minimax-h3`、`global:wan-3.0`、`global:custom-model-happywan`、`global:custom-model-happywan-prime`、`global:seedance-2.5`、`global:pixverse-video-v7-f` |
| 国内版 miora（2027-01-02 实测 CN capabilities） | `cn:kling-video-v4`、`cn:kling-video-v4-flash`、`cn:kling-video-v4.5-preview`、`cn:minimax-video-h3-highspeed`、`cn:minimax-video-h3-lite`、`cn:pixverse-video-v7`（`cn:minimax-h3` 为 CN 默认 miora，裸名不声明以避免内置冲突） |
| 跨域 miora 兼容名 | `wan-3.0`、`custom-model-happywan`、`custom-model-happywan-prime`、`seedance-2.5`、`pixverse-video-v7-f` |

注意 miora 的 `minimax-h3` 与 legacy 的 `minimax-video-h3` 是不同模型。市场清单不使用裸 `minimax-h3`（与内置 `hailuo` 的 `MiniMax-H3` 冲突），CN 默认 miora 可用 `cn:minimax-h3` 透传或用 `global:minimax-h3` 走国际版；CN 独有的新模型则直接声明 `cn:` 前缀版本。

### 图片模型（16 个）

| 类别 | 模型 |
|---|---|
| 国内版 legacy | `hunyuan-image-alpha`、`hunyuan-image-alpha-edit` |
| 国际版 legacy | `global:hy-image-3.5` |
| 国内版 miora | `hy-image-3.5` |
| 国内版 miora 新增（2027-01-02 实测 CN capabilities） | `cn:hy-image-3.5-preview`、`cn:kling-image-v4`、`cn:minimax-image-h3`、`cn:minimax-image-h3-highspeed` |
| 国际版 miora | `global:hy-image-3.5-official`、`global:nano-banana-3`、`global:midjourney-v8.2`、`global:gpt-image-2.6-sunburst-f` |
| 跨域 miora 兼容名 | `hy-image-3.5-official`、`nano-banana-3`、`midjourney-v8.2`、`gpt-image-2.6-sunburst-f` |

**miora 目录按域不同且动态变化。** 2027-01-02 实测：CN `image.generate` 与 global 目录**不同**——CN 没有 `gpt-image-2.6-sunburst-f` 等 global 专属 `-f` 模型，而 global 也没有 CN 的 `kling-image-v4` 等。`pixverse-video-v7-f` 在真实描述中是**参考生视频**模型（活动限免），首尾帧模式下不能传 `aspect_ratio`；`gpt-image-2.6-sunburst-f` 与 `pixverse-video-v7-f` 在本次两次实测中均返回上游 502「当前模型暂不可用」，`-f` 不保证可用或永久免费。miora 不支持 `mask`；图像提交前与提交钩子都会校验 mask 和 `size`/`resolution` 互斥。

### Panel 模型路由

- 已带 `cn:`、`global:`、`miora:` 的模型名原样转发。
- 裸 legacy 模型 `minimax-video-h3`、`kling-video-v3`、`hunyuan-image-alpha`、`hunyuan-image-alpha-edit` 补一次 `cn:`。
- 其他裸模型（主要是 miora ID）保持裸名，由 Panel 按 capabilities 做跨 realm 选择；**不再像 1.1.x 那样一律补 `cn:`**。
- 提交始终使用 New API 最终选择的 `ctx.upstreamModel || ctx.model`；decode/render 回显客户端 `ctx.model`。

## 协议适配

| 操作 | New API 客户端入口 | Panel 上游接口 |
|---|---|---|
| 创建视频任务 | `POST /v1/videos` | `POST /v1/videos/generations` |
| 查询视频任务 | `GET /v1/videos/{task_id}` | `GET /v1/videos/{upstream_task_id}` |
| 下载视频 | `GET/HEAD /v1/videos/{task_id}/content` | 完成响应中的 COS 直链 |
| 文生图 | `POST /v1/images/generations` | `POST /v1/images/generations` |
| 图生图 / 局部重绘 | `POST /v1/images/edits` | `POST /v1/images/edits` |

### 视频参数与首帧

- `prompt` 必须是非空字符串；`seconds`（兼容 `duration`）必须是正整数，`wait` 固定为 `false`。
- JSON `input_reference` 字符串或 `{image_url}` 会归一化为 `image`；也支持 `first_frame`、`last_image`、`reference_images`、`reference_videos`、`reference_audios`，动作记为 `image_to_video`。
- multipart 仅接受一个 `input_reference` 文件，插件将其放到 `image` 的 `__fileRef` data URL 占位符，**原始图片上限 2 MiB**。Panel 视频接口只收 JSON，且请求体上限为 4 MiB；2 MiB 原图经 base64 后仍能留在限制内。不要传超大 base64 首帧。
- miora 视频会忽略 `watermark`、`negative_prompt`、`n`、`seed`；legacy 的默认值和参数语义不同。不要假设同一可选参数在两类模型上效果一致。

### 图片参数与限制

- 每次只生成 **1 张**：`n` 只接受数值 `1` 或字符串 `"1"`，其他值在提交前拒绝。
- 支持 `size`、`quality`、`resolution`、`aspect_ratio`、`background`、`output_format`、`footnote`、`watermark`；`response_format` 由 New API 宿主管理，插件不转发。
- `output_format` 仅允许 `png` / `jpeg` / `jpg` / `webp`。Jihuarst 专用的 `complexity`、`svg`、`frame_count`、`frame_duration_ms`、`markup`、`input_fidelity` 会在付费请求前明确拒绝。
- `mask` 只允许 `hunyuan-image-alpha-edit`（含 `cn:` 形式）；miora 模型带 mask 会直接报错，不会静默忽略。
- JSON edits 的 `image` 可为一个字符串或非空字符串数组，也兼容 `images` 别名。multipart edits 接受 `image`、`image[]`、`images` 文件字段，统一转成 Panel 接受的 JSON `image` data URL 数组；每个图片/遮罩原文件上限 8 MiB。
- multipart 文本 `watermark: "true"/"false"` 会转为 JSON 布尔值，避免 Panel/miora 把字符串当默认开启。
- **miora 水印默认开启。** 对支持水印控制的模型，需要原生 JSON `watermark:false` 或合适的 `footnote` 才可能关闭；省略参数不会关闭水印。具体支持范围仍取决于该模型的 capabilities。

## 安装

### 1. 安装插件

将 `plugin.js` 作为 New API 的自定义 Task Plugin 上传/安装，插件 key 为：

```text
workbuddy-panel-video
```

版本为 `1.3.0`。数据库中的 `source` 必须是**完整 JS 源码**，不能只存 `file:///...` 路径。安装后检查运行日志没有 `compile task plugin` 错误。

### 2. 创建渠道

- 渠道类型：`Task Plugin (61)`
- Base URL：`http://wb2api-panel.local:7863`（或你的 Panel HTTP(S) 地址，不可嵌入凭据、查询参数或片段）
- 插件：`workbuddy-panel-video`
- 模型：把需要的 37 个声明模型加入渠道 `models`；只配置一部分也可以，但未配置的模型不会被该渠道服务
- abilities：按你的用户分组配置

视频示例：

```text
minimax-video-h3,global:minimax-video-h3,kling-video-v3,global:kling-video-v3,global:minimax-h3,wan-3.0,global:wan-3.0,custom-model-happywan,global:custom-model-happywan,custom-model-happywan-prime,global:custom-model-happywan-prime,seedance-2.5,global:seedance-2.5,pixverse-video-v7-f,global:pixverse-video-v7-f,cn:kling-video-v4,cn:kling-video-v4-flash,cn:kling-video-v4.5-preview,cn:minimax-video-h3-highspeed,cn:minimax-video-h3-lite,cn:pixverse-video-v7
```

图片示例：

```text
hunyuan-image-alpha,hunyuan-image-alpha-edit,global:hy-image-3.5,hy-image-3.5,hy-image-3.5-official,global:hy-image-3.5-official,nano-banana-3,global:nano-banana-3,midjourney-v8.2,global:midjourney-v8.2,gpt-image-2.6-sunburst-f,global:gpt-image-2.6-sunburst-f,cn:hy-image-3.5-preview,cn:kling-image-v4,cn:minimax-image-h3,cn:minimax-image-h3-highspeed
```

若 Panel 与 New API 在同一台主机，可以将 `wb2api-panel.local` 映射到 `127.0.0.1`。不要为了绕过 SSRF 而全局开放任意私有 IP。

## 计费表达式

视频模型沿用 `seconds` / `resolution` / `credit`，例如：

```text
u("seconds") * 0.01
u("resolution") == "768P" ? u("seconds") * 0.02 : u("seconds") * 0.03
u("credit") * 0.01
```

图片模型通过 `usageProfiles` 使用 `image_count` / `credit`，例如：

```text
u("image_count") * 0.01
u("credit") * 0.01
```

**任务插件表达式必须写成 `u("image_count")`，不要写裸 `image_count`。** 裸名字不是任务用量事实引用。`credit` 只在 Panel 实际报告时参与结算；未报告时不能凭空推断积分价格。视频提交时若未提供有效 `seconds`，预留按 5 秒计算，完成后再用上游实际秒数结算；这不是对上游真实时长的猜测性声明。

## COS 成品下载与安全

`buildContentRequest` 返回：

```text
{ url: <COS_HTTPS_URL>, method: GET|HEAD, credentialless: true }
```

**没有 `headers`，也没有 `body`。** 因此：

- Panel API key、客户端 `Authorization` 和其他客户端头都不会由插件发给 COS。
- New API 宿主的媒体代理仍按自身实现转发必要的 Range/条件请求头。
- `credentialless` 请求由 New API 执行全局媒体 SSRF 校验，而不是靠 `allowedHosts` 信任目标；私有/回环 COS 会被拦截。公网 COS 通常不需要关闭 `enable_ssrf_protection`。如果确有私有对象存储，应单独评估网络策略，不要全局关闭防护。
- 插件内再次强制校验：绝对 HTTPS、无 userinfo、合法 1–65535 端口、路径无 `//`，且主机名匹配 `myqcloud.com` / `*.myqcloud.com` / `cos.tj-global.qq.com` / `*.cos.tj-global.qq.com`。**不接受任意 `*.qq.com`**。标准 COS 生产端口为 443，私有网关或隔离测试环境也可使用其他合法 HTTPS 端口。
- `meta.allowedHosts` 仅保留两个精确主机展示条目；New API 的 `allowedHosts` 语法不能表达动态 COS bucket 后缀，真正动态范围由上述插件后缀校验和 `credentialless` 流程控制。

图片 `parseSubmitResponse` 对上游返回的 `data[].url` 也执行相同 COS 后缀与 HTTPS 校验，防止把不可信地址交给 New API 的 `b64_json` 下载器。

## 离线测试

```bash
npm test
npm run check
```

测试不连接 New API、Panel 或真实 COS，不使用真实凭据，不产生媒体生成费用。覆盖双协议 manifest、模型前缀、miora 裸模型、JSON/multipart 解码、图片 `n=1` 与 mask 限制、提交端点、immediate 完成、用量结算、COS 后缀白名单、零请求头下载，以及 `globalThis.URL = undefined` 的 moejs 兼容路径。

`evals/plugin_fixture.json` 含 20 个确定性官方便携 fixture case，可由支持 fixture 的 New API CLI 执行：

```bash
new-api plugin test plugin.js --fixture evals/plugin_fixture.json
```

1.2.0 的 `new-api plugin lint` 与 `plugin test --fixture` 已在 rc.53 隔离容器验证；1.2.1 在 `v1.0.0-rc.53` 与 `v1.0.0` 正式版均验证通过；1.3.0 在 `v1.0.0` 正式版通过（见下方对应版本记录）。Node 测试使用相同 fixture 和精确 JSON 等值/错误子串断言。

## 最小验证

视频：

```http
POST /v1/videos
Authorization: Bearer <NEW_API_TOKEN>
Content-Type: application/json

{
  "model": "minimax-video-h3",
  "prompt": "a small bird perched on a green leaf, gentle camera movement",
  "seconds": 5,
  "resolution": "768P"
}
```

然后轮询 New API 返回的公开任务 ID，完成后通过 `/v1/videos/{task_id}/content` 下载。应返回 `video/mp4`，且文件第 4–7 字节为 `ftyp`。

图片：

```http
POST /v1/images/generations
Authorization: Bearer <NEW_API_TOKEN>
Content-Type: application/json

{
  "model": "hunyuan-image-alpha",
  "prompt": "a small bird perched on a green leaf",
  "n": 1
}
```

**真实媒体生成可能产生费用。** 先用单模型、单入口、短时长/单图测试；不要一开始就跑所有模型/入口的回退组合。

## 已验证范围

以下历史结果只适用于当时的 1.1.x 代码与 legacy 视频路径，不是 1.2.0 miora 图片/视频的实测结论：

- 2026-11-05，在 New API rc.48 + 当时的 Panel 上，MiniMax H3 5 秒 768P 任务完成，COS MP4 下载与 `ftyp` 校验通过。
- 2026-11-06，用户报告 MiniMax H3 与 Kling V3 的真实任务及 MP4 下载成功；这是用户提供的时间点快照，不是本次重新付费复测。
- 1.1.2 后续 COS 兼容解析当时仅做了离线验证。

**1.2.0 的隔离端到端验证（2026-12-31，非真实付费调用）：** 在专用 Docker 网络中运行真实编译的 wb2api-panel（上游 `f0cf9e2`）、mock 腾讯 miora/legacy 上游和带自签 CA 的 HTTPS mock COS，并在隔离的 New API `v1.0.0-rc.53` 容器中安装本插件、创建 type 61 渠道后验证：全部 8 个声明视频模型完成提交→轮询→MP4 下载（`ftyp` 校验通过，含 `global:minimax-h3`、legacy `minimax-video-h3`/`kling-video-v3`、`wan-3.0`、`custom-model-happywan(-prime)`、`seedance-2.5`、`pixverse-video-v7-f`），7 个生图模型、图生图多参考图、legacy mask 局部重绘、`response_format=b64_json`、`n>1` 拒绝、miora mask 前置拒绝、`midjourney-v8.2` 2K 本地拒绝、Range 206 下载均通过；mock COS 收到的成品下载请求不含任何 `Authorization`/`Cookie` 头。官方 `new-api plugin lint` 与 `plugin test --fixture`（20/20）也在 rc.53 容器内通过。

**1.2.1 的隔离端到端验证（2026-12-31，非真实付费调用）：** 使用 run ID `global-catalog-final-1798731043-2261600`，在真实编译的 wb2api-panel、mock 腾讯上游/HTTPS COS 和隔离 New API `v1.0.0-rc.53` 中安装本插件并创建 type 61 渠道。**15/15 视频模型**完成提交→轮询→MP4 下载（`ftyp` 校验通过），**11/11 文生图模型**返回有效图片；第 12 个图片声明 `hunyuan-image-alpha-edit` 仅 edits，由 legacy mask 场景覆盖。13 个 `global:` 模型逐一断言当次上游任务选择国际账号，裸 miora ID 兼容路径也通过。b64_json、参数拒绝、multipart 视频参考图、legacy mask、miora 多图 edits、miora mask 拒绝和 Range 206 均通过。官方 `new-api plugin lint` 与 `plugin test --fixture`（20/20）通过。

**仍未验证的范围：** 未抽取的其余模型真实出图/出片质量、所有模型的长期可用性、真实积分退款/对账、公网 Raw 索引一键安装、用户的生产 `new-api-slave` 部署。隔离 mock 验证只证明插件与 New API/Panel 协议、参数、下载与凭据隔离行为正确，不等于真实模型的输出质量或实际费用已被实测；历史报告与单次真实结果均不能外推为永久可用保证。

**1.3.0 的验证记录（2027-01-02，详见根 `docs/PROJECT_STATUS.md`）：**
- 离线 `npm test` **74/74** 通过（含提交钩子直接调用时的 miora mask/size 纵深校验回归）；固定 New API `v1.0.0`（digest `sha256:bfe5e40a…`，revision `6c4073c`）容器内官方 `plugin lint` 通过、`plugin test --fixture` **20/20** 通过。
- 隔离全矩阵 run `v130-iso-1798906163-3020932`（真实编译 Panel `803bdb7` + mock 腾讯上游/自签 HTTPS COS + 隔离 New API `v1.0.0`）：**44/44** 项通过——21/21 声明视频模型完成提交→轮询→MP4 `ftyp` 下载、15/15 生图模型返回有效 `data`（`hunyuan-image-alpha-edit` 由 legacy mask 场景覆盖），以及 b64_json、参数拒绝、multipart 视频参考图、legacy mask、miora 多图 edits、miora mask 拒绝、Range 206 共 7 个边界场景与 realm 路由断言；10 个新增 `cn:` 模型均验证当次上游任务 `realm=cn`，所有 `global:` 模型均验证当次新增任务 `realm=global`。生产 Skill CLI 场景 Image **12/12**、Video **13/13** 通过，另加两个 CN 新模型显式调用场景通过（上游记录 `realm=cn`）。
- 真实账号能力目录更正与最小复测：此前记录的“CN `capabilities` 401”来自根目录旧导出 `wb-accounts-export.zip`（2027-01-02 00:58 导出）中已过期的 CN token，**不是**用户本机新登录的 CN 账号。改用用户本机 Panel 登录目录的最新 auth 副本（CN 10:43、global 10:36 更新，复制到独立临时目录、只读原目录）后，CN 与 global `capabilities` 均正常返回，且目录**按域不同**：CN 图像 5 个（`hy-image-3.5`、`hy-image-3.5-preview`、`kling-image-v4`、`minimax-image-h3`、`minimax-image-h3-highspeed`）、视频 9 个（新增 `kling-video-v4`/`v4-flash`/`v4.5-preview`、`minimax-video-h3-highspeed`/`lite`、`pixverse-video-v7` 等）；global 图像 4 个、视频 6 个（含两个 `-f` 促销模型）。据此 1.3.0 补入 10 个显式 `cn:` 模型。

## 安全说明

- 仓库不包含 API key、Token、真实任务 ID、签名 URL、账号配置或测试媒体。
- `ctx.apiKey` 只用于访问 Panel，绝不转发到 COS。
- 视频 render 去除上游 `id`、`task_id`、`url`、`data`、`videos` 等私有/过期字段；客户端经公开任务 ID 下载。
- 任务失败原因会移除 HTTP(S) URL 和明显凭据字段，并限制为 300 字符。
- 保持 New API 的私有 IP 禁止策略；不要全局关闭 SSRF。
- 视频和图片直链通常有时效，请及时保存需要的成品。
- Panel 的账号选择、限流、水印、促销价格由其实现决定；插件不绕过账号或限流。

## 文件

- `plugin.js`：完整插件源码。
- `package.json`：包信息和离线测试、JS 语法检查命令。
- `tests/plugin.test.js`：离线契约与安全测试。
- `evals/plugin_fixture.json`：官方 fixture 格式的确定性用例。
- `README.md`：安装、协议、计费与安全说明。
- `CHANGELOG.md`：版本记录。
- `.gitignore`：排除本地配置、密钥、日志与媒体产物。

## 维护提示

修改源码后，需让 New API 重新编译插件。数据库直改不一定触发热重载；可通过正规插件管理接口激活，或在维护窗口重启 master。不要误以为更新了文件就自动更新了运行时。
