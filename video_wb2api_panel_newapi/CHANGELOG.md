# Changelog

## 1.3.0 — 2027-01-02

- 根据 2027-01-02 真实 CN 账号 `capabilities` 补入 10 个 CN miora 模型：6 个视频（`cn:kling-video-v4`、`cn:kling-video-v4-flash`、`cn:kling-video-v4.5-preview`、`cn:minimax-video-h3-highspeed`、`cn:minimax-video-h3-lite`、`cn:pixverse-video-v7`）和 4 个图像（`cn:hy-image-3.5-preview`、`cn:kling-image-v4`、`cn:minimax-image-h3`、`cn:minimax-image-h3-highspeed`）；`meta.models` 现为 37 个（21 视频 + 16 图片），已确认与 New API v1.0.0 全部 17 个内置插件无大小写路由冲突。
- 增加提交钩子的纵深校验：`imageSubmitBody` 直接提交时也检查 `mask`（仅 legacy `hunyuan-image-alpha-edit` 允许，拒绝 `miora:` 与 miora 新模型）与 miora `size`/`resolution`/`aspect_ratio` 互斥，防止绕过 decode 的直接调用把无效参数发给上游。
- 记录实测边界：miora 目录按域不同；`pixverse-video-v7-f` 是参考生视频模型且首尾帧不支持显式 `aspect_ratio`；`-f` 促销模型在当前环境实测返回上游 502「当前模型暂不可用」，不保证可用或永久免费。
- 验证结果：离线 `npm test` **74/74**；New API `v1.0.0`（固定 digest）官方 `plugin lint` 通过、`plugin test --fixture` **20/20**；隔离全矩阵 **44/44**（含 10 个新 `cn:` 模型 realm 断言），Skill 场景 Image 12/12、Video 13/13 及 CN 新模型补充场景通过；真实账号最小复测与未验证范围见 `docs/PROJECT_STATUS.md`。

## 1.2.1 — 2026-12-31

- 修复国际版模型声明不全：显式补齐 8 个 `global:` 视频模型（2 个 legacy + 6 个 miora）和 5 个 `global:` 图片模型（1 个 legacy + 4 个 miora）；此前除 `global:minimax-h3`、`global:hy-image-3.5` 外，国际版 miora 模型仅以裸 ID 出现在市场清单中。
- 新增上游已验证的国际版 legacy `global:minimax-video-h3`、`global:kling-video-v3`。保留现有裸 miora ID 兼容已有渠道；`global:` 明确选择国际版账号，裸 ID 仍由 Panel 按 capabilities 跨域选号。未加入上游明确无国际版 legacy 路由的 `global:hunyuan-image-alpha*`。
- `meta.models` 现为 27 个（15 视频 + 12 图片），同步双协议模型范围、图片 `usageProfiles`、市场 `index.json` 和文档；插件转发逻辑不变，所有 `global:` 名称原样发送给 Panel。
- 新增国际版目录回归测试，逐一断言 13 个 `global:` 模型的协议归属、图片计费 profile 和提交模型名；Node 离线测试 **73/73** 通过（含 20 个官方 fixture 子测试）。隔离 New API rc.53 全矩阵 **15/15 视频 + 11/11 文生图**通过（仅 edits 的 `hunyuan-image-alpha-edit` 另由 mask 场景覆盖），并逐一验证 `global:` 当次任务选择国际账号。

## 1.2.0 — 2026-12-31

- 新增 `openai_image` 协议，支持 Panel 文生图、图生图和 legacy mask 局部重绘；图片同步结果通过 `immediate` SUCCESS 返回，视频仍由 New API 轮询。
- 模型扩展到 8 个视频模型和 8 个图片模型，包括观测到的 miora ID；按协议分别声明 `models`，并新增图片专用 `usageProfiles`（`image_count` / `credit`）。miora 目录是动态观测样例，不承诺永久可用。
- 模型路由改为 realm-aware：`cn:` / `global:` / `miora:` 原样保留，只有裸 legacy 模型补一次 `cn:`，裸 miora 模型保持原样，修复旧版对所有模型强制加 `cn:` 的问题。
- 视频 `seconds` 严格要求正整数；multipart `input_reference` 改放到 Panel 兼容的 `image` data URL 占位符，原始文件上限 2 MiB，以适配 Panel 仅 JSON、4 MiB 请求体限制。
- 图片请求仅允许 `n=1`，拒绝 Jihuarst 专用字段与非栅格输出格式；multipart 图片统一归一化为 JSON `image` 数组，`watermark` 字符串转布尔值，mask 仅允许 `hunyuan-image-alpha-edit`。
- 图片提交使用字段白名单，剔除 `response_format` 和未知字段；图片响应验证非空 `data` 及 COS URL 后缀，支持 `url` / `b64_json` 混合结果。
- 模型清单中使用 Panel 原生的 `global:minimax-h3` 形式，避免裸 `minimax-h3` 与 New API 内置 `hailuo` 插件的 `MiniMax-H3` 发生大小写不敏感的路由冲突；`cn:minimax-h3` 仍可显式透传，但不作为市场默认声明模型。
- 视频下载改为 `credentialless: true`，返回对象不含 `headers` 或 `body`，不向 COS 发送 Panel key 或客户端头；COS 校验扩展为 `myqcloud.com` 与 `cos.tj-global.qq.com` 的严格主机/后缀白名单，要求 HTTPS、合法 1–65535 端口，拒绝 HTTP、userinfo 和双斜杠路径。
- 视频完成用量读取 `seconds`、`size`、`usage.output_video_duration` 和 `usage.credit`，保留真实 `credit: 0`；图片完成按实际 `data.length` 结算，非对象结果安全返回空事实。
- 独立评审修复：私网/回环 `--base-url` 的 opener 现在限制为**同源重定向**（跨源重定向拒绝，跨源 COS 下载仍走公网 IP 限制与凭据隔离）；Panel 本地媒体在 base64 编码前做聚合预算预检，JSON/multipart 展开后的请求体大小按 Panel 4 MiB/64 MiB 上限校验；缺省 action 且缺省 `seconds` 时仍按视频保守预留 `seconds=5`，不再误判为 `image_count`；miora 图片 `size` 与 `resolution`/`aspect_ratio` 互斥校验、`seconds` 严格十进制正整数校验、上游错误中的签名 URL 一并脱敏。
- 新增 72 项离线测试（含 fixture 子测试）及 20 个官方 fixture case，覆盖 moejs 无 `URL` 全局的提交、查询、解码和下载路径；官方 `new-api plugin lint` 与 `plugin test --fixture`（20/20）在 rc.53 容器内通过。
- 2026-12-31 在隔离的 New API rc.53 容器、真实编译的 wb2api-panel（上游 `f0cf9e2`）和 mock 腾讯上游/HTTPS COS 环境中完成端到端验证：全部 8 个声明视频模型完成提交→轮询→MP4 下载，7 个生图模型、图生图、legacy mask、b64_json、参数边界与 COS 零凭据下载均通过。该验证不含真实腾讯账号或付费调用，真实 miora 计费与输出质量仍未实测；历史 1.1.x MiniMax/Kling 实测范围不覆盖新增代码路径。

## 1.1.2 — 2026-11-06

- 按用户提供的 New API 实测源码，将渠道地址和 COS 成品地址解析改为 moejs 兼容的受限字符串解析，不再依赖 `URL` 构造器。
- 保留绝对 HTTP(S)、无嵌入凭据、无 query/fragment 的渠道校验，以及 COS 精确域名、默认 HTTPS 端口和路径边界校验。
- 用户报告 MiniMax H3 与 Kling V3 的真实任务及 MP4 下载均已在 New API rc.48 实测；这些结果对应实测快照，不是本次额外付费复测。

## 1.1.1 — 2026-11-05

- 失败原因限制为 300 字符，移除 HTTP(S) URL、明显凭据字段及控制字符，避免上游错误把敏感内容带入任务日志。
- 补充模型重定向与无重定向回退测试，确认最终模型只添加一次 `cn:` 前缀，提交与用量请求保持一致。

## 1.1.0 — 2026-11-05

- 轮询结果同步提取顶层、`videos[]` 和 `data[]` 中的 COS 地址，避免只有下载阶段才能读取结果。
- 借鉴 Hub 的真实转发测试，覆盖 Panel 提交端点、鉴权、模型前缀和任务响应。
- 渠道地址与模型参数在提交前校验，拒绝无效协议及嵌入凭据。

## 1.0.3 — 2026-11-05

- 在插件内强制校验 COS 成品地址：仅允许白名单域名的 HTTPS 地址，不信任宿主对 `allowedHosts` 的执行。
- 补充离线契约与安全测试，并明确 Kling 前缀和真实任务尚未实测。
- 更新 Panel 专用响应渲染注释和安装文档。

## 1.0.2 — 2026-11-05

- 适配 Panel 的 `POST /v1/videos/generations` 提交端点。
- 自动添加 `cn:` 模型前缀并固定 `wait=false`。
- 从 Panel 的 `data.data[]` / `data.videos[]` 读取 COS 签名视频直链。
- 限定 COS `allowedHosts`，避免访问任意第三方域名。
- COS 下载不再携带 Panel API key。
- 完成 MiniMax H3 真实异步任务与 MP4 下载验证。

## 1.0.0 — 2026-11-05

- 基于 `workbuddy-video@1.1.0` 创建 Panel 独立适配版。
