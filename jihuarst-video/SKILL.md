---
name: jihuarst-video
description: Use when 用户要求使用 jihuarst 或 wb2api Panel 生成视频、文生视频、首帧/尾帧/参考素材生视频，或指定 minimax-video-h3、kling-video-v3、minimax-h3、wan-3.0、custom-model-happywan、custom-model-happywan-prime、seedance-2.5、pixverse-video-v7-f 等模型，并需要自动切换网关、轮询任务和下载 MP4。
---

# jihuarst / wb2api Panel 文生视频 / 图生视频

通过 OpenAI Video 兼容的异步接口生成视频，运行与离线测试只依赖 Python 3.9+ 标准库。提交任务后轮询同一任务，完成并成功下载、校验 MP4 后才保存输出。支持两类网关：

| 网关 | 默认模型链 | 提交协议要点 |
|---|---|---|
| Jihuarst（原有默认） | `minimax-video-h3` → `kling-video-v3` | `seconds` 为字符串；`-r` 映射 `input_reference` |
| wb2api Panel | `global:minimax-h3` → `minimax-h3` → `minimax-video-h3` → `kling-video-v3` → `global:wan-3.0` → `wan-3.0` → `global:custom-model-happywan` → `custom-model-happywan` → `global:custom-model-happywan-prime` → `custom-model-happywan-prime` → `global:seedance-2.5` → `seedance-2.5` → `global:pixverse-video-v7-f` → `pixverse-video-v7-f` | `seconds` 为正整数 JSON number；`-r` 映射 `image`；支持尾帧和参考素材 |

| 模式 | 触发条件 | 提交端点 | 轮询端点 |
|---|---|---|---|
| 文生视频 | 不传 `-r` 或参考素材 | `POST /v1/videos` | `GET /v1/videos/{id}` |
| 图生视频 | Jihuarst：`-r IMAGE` → `input_reference`；Panel：`-r IMAGE` → `image` | `POST /v1/videos` | `GET /v1/videos/{id}` |
| 首尾帧 | Panel：`-r FIRST --last-image LAST` | `POST /v1/videos` 的 `image` + `last_image` | `GET /v1/videos/{id}` |
| 参考素材 | Panel：`--reference-image` / `--reference-video` / `--reference-audio` | `POST /v1/videos` 的 `reference_*` 数组 | `GET /v1/videos/{id}` |

## 调用

在技能目录中运行（Windows 用 `python`，其他系统可用 `python3`）：

```bash
# Jihuarst 文生视频（原有用法不变）
python scripts/generate.py "一只猫在阳光下的窗边伸懒腰，镜头缓慢推进" --seconds 5 -o out.mp4

# Jihuarst 单张本地参考图生视频
python scripts/generate.py "人物自然转头，镜头缓慢推进" -r photo.png --seconds 5 -o out.mp4

# Panel miora 默认模型 minimax-h3：4 秒、768P、16:9
python scripts/generate.py "海浪拍打礁石" --base-url http://127.0.0.1:7863 --gateway panel --model minimax-h3 --seconds 4 --resolution 768P --aspect-ratio 16:9 -o out.mp4

# Panel 首帧图生视频（发送 image，而不是字符串 input_reference）
python scripts/generate.py "人物自然转头" --base-url http://127.0.0.1:7863 --model minimax-h3 -r photo.png --seconds 4 -o out.mp4

# Panel 首尾帧
python scripts/generate.py "镜头从起始画面平滑过渡到结束画面" --base-url http://127.0.0.1:7863 --model minimax-h3 -r first.png --last-image last.png --seconds 4 -o out.mp4

# Panel 参考素材模式（可重复传参）
python scripts/generate.py "保持参考人物和配乐风格" --base-url http://127.0.0.1:7863 --model seedance-2.5 --reference-image person.png --reference-audio theme.mp3 --seconds 6 -o out.mp4

# 显式开启或关闭音频；不指定则使用模型默认值
python scripts/generate.py "带环境音的雨夜街道" --base-url http://127.0.0.1:7863 --model minimax-h3 --audio -o out.mp4
python scripts/generate.py "无声慢镜头" --base-url http://127.0.0.1:7863 --model minimax-h3 --no-audio -o out.mp4

# Panel 渠道路由前缀原样透传：cn / global / miora
python scripts/generate.py "城市夜景" --base-url http://127.0.0.1:7863 --model cn:minimax-h3 --seconds 4 -o out.mp4
python scripts/generate.py "城市夜景" --base-url http://127.0.0.1:7863 --model global:minimax-h3 --seconds 4 -o out.mp4
python scripts/generate.py "城市夜景" --base-url http://127.0.0.1:7863 --model miora:global:minimax-h3 --seconds 4 -o out.mp4

# 输出机器可读的成功摘要
python scripts/generate.py "城市夜景延时" --json -o out.mp4
```

也可从任意工作目录使用脚本绝对路径。成功 JSON 包含 `base_url`、`model`、`task_id`、`path`；普通运行将信息写入 stderr。

## 网关识别与模型路由

`--gateway {auto,jihuarst,panel}` 默认 `auto`：URL 端口为 `7863`，或主机名包含 `panel` / `wb2api`（不区分大小写）时使用 Panel；其他地址使用 Jihuarst。显式 `--gateway` 覆盖检测。多个 `base_urls` 的程序化调用会分别识别每个 URL。

`--model` 接受不含空白或控制字符的非空模型 ID，不再限于脚本内静态清单；因此 Panel 后续 `capabilities` 中出现的新模型无需改脚本即可使用。显式 `--model` 只尝试该模型，不进行跨模型回退。默认链对 miora 模型先试 `global:` 再试裸 ID；**裸 ID 不保证国际路由**，Panel 按当时账号 `capabilities` 选号，没有匹配 global 账号时仍可能选择 CN。

Panel 的模型前缀原样透传，不在 Skill 中自动添加 `cn:`：

| 模型形式 | Panel 行为 |
|---|---|
| `minimax-video-h3` / `kling-video-v3` | 旧版 `/v2/videos` 通道；裸 ID 默认 CN |
| `minimax-h3` | miora 默认视频模型；不是 `minimax-video-h3`；768P/2K，整数 4–15 秒 |
| `wan-3.0` | miora；480P/720P/1080P，3–15 秒 |
| `custom-model-happywan` / `custom-model-happywan-prime` | miora；2–45 秒 |
| `seedance-2.5` | miora；4–30 秒 |
| `pixverse-video-v7-f` | miora **参考生视频**促销模型（描述标“活动限免”）；3–60 秒；首尾帧/参考图模式不支持显式 `aspect_ratio`；2027-01-02 实测上游 502「当前模型暂不可用」，不保证可用或免费 |
| `cn:kling-video-v4` / `cn:kling-video-v4-flash` / `cn:kling-video-v4.5-preview` | 2027-01-02 实测 CN `capabilities` 新增 miora 视频：Kling v4（720P/1080P，3–30s）、Flash（720P，3–20s）、4.5-preview（480P/1080P，3–45s） |
| `cn:minimax-video-h3-highspeed` / `cn:minimax-video-h3-lite` | 2027-01-02 实测 CN `capabilities` 新增 miora 视频：480P/768P，4–15 秒（lite 已在本机真实账号 480P/4s 跑通） |
| `cn:pixverse-video-v7` | 2027-01-02 实测 CN `capabilities` 新增 miora 视频：480P/720P/1080P/2K，3–60 秒 |
| `cn:MODEL` / `global:MODEL` / `miora:...` | 按前缀选择 CN、国际或强制 miora 通道，原样发送 |

国际版显式选择（固定单模型，不触发默认回退）：

```bash
python scripts/generate.py "城市夜景" --base-url http://127.0.0.1:7863 --model global:minimax-h3 --seconds 4 --resolution 768P -o paid.mp4
python scripts/generate.py "绿叶上的小鸟轻轻移动" --base-url http://127.0.0.1:7863 --model cn:minimax-video-h3-lite --seconds 4 --resolution 480P -o cn-lite.mp4
```

国际版 miora ID 为 `global:minimax-h3`、`global:wan-3.0`、`global:custom-model-happywan`、`global:custom-model-happywan-prime`、`global:seedance-2.5`、`global:pixverse-video-v7-f`；促销 `-f` 是否免费以当次 `actual_credit` 为准，且 `pixverse-video-v7-f` 为参考生视频模型——需要参考图时不要在首尾帧模式同时传 `--aspect-ratio`（Panel 本地会返回 400 拒绝，不计上游提交），2027-01-02 实测去掉 `--aspect-ratio` 后上游仍返回 502「当前模型暂不可用」。

以上 miora 模型和参数范围来自 2026-12-30 国际版与 2027-01-02 本机 CN/global 实测 `capabilities`；每个账号的 catalog 会动态变化且**按域不同**，不是永久固定保证。实际可用模型、分辨率、时长和计费以目标 Panel 当时的 `capabilities` 与响应为准。

## 参数

| 参数 | 类型 | 实际发送 / 客户端行为 |
|---|---|---|
| `prompt` | 非空字符串 | 两种网关均发送 `prompt`；描述主体动作、镜头运动等 |
| `-o, --output` | 本地路径 | 不进入请求；默认 `jihuarst-video.mp4`，成功下载后原子替换 |
| `-r, --ref IMAGE` | 一张本地首帧图 | Jihuarst 转为 `input_reference` data URL；Panel 转为 `image` data URL |
| `--seconds` | 有限正数，默认 5 | Jihuarst 发送字符串；Panel 必须是正整数并发送 JSON number，不使用 `duration` |
| `--size` | 尺寸字符串 | 两种网关均透传 `size`；Panel miora 可在未指定 `resolution` 时据此推导参数 |
| `--gateway` | `auto` / `jihuarst` / `panel` | 客户端协议选择，不进入请求体 |
| `--resolution` | 字符串，如 `768P` / `2K` | 仅 Panel，发送 `resolution`；Jihuarst 目标会在提交前拒绝 |
| `--aspect-ratio` | 字符串，如 `16:9` / `9:16` | 仅 Panel，发送 `aspect_ratio`；首尾帧模式省略时通常跟随首帧，显式值受模型能力限制 |
| `--last-image` | 本地尾帧图 | 仅 Panel，发送 `last_image` data URL；必须同时提供 `-r` |
| `--reference-image` | 可重复本地图片 | 仅 Panel，发送 `reference_images` data URL 数组 |
| `--reference-video` | 可重复本地视频 | 仅 Panel，发送 `reference_videos` data URL 数组 |
| `--reference-audio` | 可重复本地音频 | 仅 Panel，发送 `reference_audios` data URL 数组 |
| `--audio` / `--no-audio` | 互斥开关 | 仅 Panel，分别发送 JSON bool `audio: true/false`；不指定则省略 |
| `--timeout` | 正数秒，默认 30 | 仅控制单次提交、轮询或下载请求，不进入请求体 |
| `--poll-interval` | 非负秒，默认 5 | pending 状态下客户端轮询间隔，不进入请求体 |
| `--max-wait` | 正数秒，默认 1800 | 单任务最长客户端等待，不取消上游任务 |
| `--model` | 合法非空模型 ID | 只使用该模型，不尝试另一个 |
| `--base-url` | 单一网关地址 | 只使用该入口，跳过其他入口；显式指定时允许回环/私网 API 地址 |
| `--json` | CLI 开关 | 成功时输出本地交付摘要，不改变提交协议 |

Panel 参数边界：

- `-r` 在 Panel 必须映射为 `image`，因为 miora 的计划构建器忽略字符串 `input_reference`；`image` 同时兼容 miora 和旧版通道。
- `--last-image` 需要 `-r`；首帧/尾帧与任何 `--reference-image` / `--reference-video` / `--reference-audio` 互斥。所有这类输入错误在首次 HTTP 提交前报 `ValueError`。
- 本地文件预读限制：图片 ≤ 30 MiB、视频 ≤ 300 MiB、音频 ≤ 50 MiB，且必须存在且非空。Panel 仅接受此 Skill 生成的 data URL 本地文件形式；整个序列化 JSON 请求体超过 3,800,000 字节安全余量时在本地拒绝（网关硬限制 4 MiB / 4,194,304 字节）。base64 会放大约 1/3，大文件请先压缩、缩小尺寸或减少素材。
- `watermark`、`negative_prompt` 不是本 Skill 的 CLI 参数；miora 视频会静默忽略它们。不要把它们的存在或生效当作本 Skill 保证。
- `wait` 不由 Skill 发送，使用 Panel 默认异步 HTTP 200 提交流程；不要改为 `wait:true`。

等待超时只停止当前脚本的轮询，不会取消上游已创建的任务。若需要取消或查询费用，应通过相应网关管理。

## API Key

Key 保存在技能根目录的 `config.json`；将 `config.example.json` 复制为该文件并填写自己的 key：

```json
{"api_key": ""}
```

各客户端副本的 `config.json` 是独立文件，复制技能目录时需一并配置同一把 key。不要在日志、回复或命令参数中显示 key。脚本始终从自身上一级的 `config.json` 读取。

## 强制回退顺序

**URL 优先，模型其次。** Jihuarst 默认仍是在当前 URL 上依次尝试 `minimax-video-h3` → `kling-video-v3`，均失败后切换到下一 URL；Panel 默认按上表的 14 模型链执行。日志的 `尝试 N/总数` 按每个 URL 的实际协议链计算。

| 尝试 | Base URL | 模型顺序 |
|---|---|---|
| 1–2 | `http://222.211.75.198:3000` | `minimax-video-h3` → `kling-video-v3` |
| 3–4 | `https://gz-api.jihuarst.top:8443` | 同上 |
| 5–6 | `https://api.jihuarst.top` | 同上 |
| 7–8 | `https://sg-api.jihuarst.top` | 同上 |
| 1–14（Panel 单 URL） | 显式 Panel 地址，如 `http://127.0.0.1:7863` | `global:minimax-h3` → `minimax-h3` → `minimax-video-h3` → `kling-video-v3` → `global:wan-3.0` → `wan-3.0` → `global:custom-model-happywan` → `custom-model-happywan` → `global:custom-model-happywan-prime` → `custom-model-happywan-prime` → `global:seedance-2.5` → `seedance-2.5` → `global:pixverse-video-v7-f` → `pixverse-video-v7-f` |

指定 `--model` 或 `--base-url` 会缩小回退范围。提交成功且任务处于 `queued`、`pending`、`submitted`、`processing`、`in_progress` 或 `running` 时只轮询该任务，不会重复提交。`completed` / `succeeded` 才进入下载；上游明确返回 `failed`、`rejected`、`cancelled` 或 `lost` 时回退到下一组合。Panel 在 HTTP 200 查询体中返回 `status:"failed"`，也会按终态失败处理；错误信息会附上经过 URL 清理、key 脱敏且最多 200 字符的 `error.message` / `reason`。取得任务 ID 后，未知或空状态、等待超时、网络、HTTP 或响应解析错误均保留该任务 ID 并终止，不创建另一任务。

提交成功后立即在 stderr 记录任务 ID，便于只读查询与恢复；日志及成功 JSON 中的任务 ID 会脱敏。完成响应按以下顺序尝试同一任务的候选地址，并去重：

1. 顶层非空 `url`
2. `videos[0].url`
3. `data[0].url`
4. 同源 `/v1/videos/{id}/content`

某个下载地址失败只尝试下一候选地址，绝不重新提交。下载仍先验证初始内容第 4–7 字节为 `ftyp`，再流式写入临时文件；MP4 上限 1 GiB，flush/fsync 后原子替换。全部候选失败时以 `PaidDeliveryError` 终止并保留任务 ID。

跨源 URL 或跨源重定向不会携带网关 key；同源 `/content` 下载携带 Bearer key。仅允许 HTTP(S) 地址与重定向，HTTPS 不允许降级到 HTTP。提交与轮询 JSON 响应上限为 8 MiB。

**私网信任边界：** 只有用户显式传入 `--base-url` 时，CLI 才启用 `allow_private_base`，允许该 API 地址及同源下载解析到回环/私网 IP，仍不使用系统代理。默认 `BASE_URLS` 链保持公网 IP 限制。即使启用私网 API，跨源 COS 或其他下载 URL 仍必须使用公网 IP，不继承私网许可；跨源 COS 下载永不携带网关 key。

> **费用提醒：** 默认链可能依次提交多个可计费 URL/模型组合。提交前失败或上游明确报告任务终态失败后的回退可能创建多个上游任务并产生多次费用。取得任务 ID 后的非终态轮询异常会保留任务 ID 并终止；任务完成后的下载失败只尝试同一任务的候选地址，不会再创建任务。Jihuarst 默认最多 8 个组合，Panel 单 URL 默认最多 14 个组合；混合多 URL 时总数为各 URL 模型数之和。这是回退上限，不是固定任务数或价格。实际计费规则未通过本 Skill 验证；**真实或成本敏感的调用必须显式使用 `--model`（必要时再加 `--base-url`）固定单个候选**，付费运行前应确认网关价格并做最小验证。

> **明文入口警告：** Jihuarst 首选地址 `http://222.211.75.198:3000` 使用 HTTP 明文连接，key、提示词和参考图在该链路上不加密。公网或不可信网络中请用 `--base-url https://api.jihuarst.top`（或其他 HTTPS 入口）跳过它。本地 Panel 的 `http://127.0.0.1:7863` 仅适合本机或受信网络。

只有所选 URL/模型组合全部失败，才报告“jihuarst 视频 skill 当前无法使用”，并附脱敏、截断的组合失败摘要；不会把失败、等待中或无法下载的任务当作成功。

## 客户端兼容

这是标准 Agent Skills 目录，脚本与配置均使用相对路径：

- Claude Code：`~/.claude/skills/jihuarst-video/`
- 跨客户端共享：`~/.agents/skills/jihuarst-video/`
- WorkBuddy：`~/.workbuddy/skills/jihuarst-video/`
- 其他客户端：复制整个目录到其 skills 目录，按同一 Python 命令调用。

## 自检

```bash
PYTHONIOENCODING=utf-8 PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests -p 'test_*.py'
```

测试使用临时假 key 和内存 HTTP 服务，禁止真实网络 socket，覆盖：Jihuarst 原有提交/轮询/回退/下载；Panel 自动识别与显式覆盖、每 URL 默认模型链与精确尝试总数、单模型固定、模型 ID 校验、整数 seconds、`image`/`last_image`/`reference_*` 序列化与互斥、本地素材和 4 MiB 请求体预检、音频/分辨率/宽高比透传、结果 URL 优先级和去重、同任务 content 恢复、终态错误脱敏、私网 base 与跨源公网限制、CLI 参数和 Python 3.9 语法检查。**不调用真实网关、不产生费用。**

**隔离验证（2026-12-31）：** 在专用 Docker 网络中运行真实编译的 wb2api-panel（上游 `f0cf9e2`）与 mock 腾讯上游/HTTPS COS，使用未修改的生产脚本完成 miora 文生视频、首帧/尾帧、参考素材、legacy 模型、免费 `pixverse-video-v7-f`（credit=0）、`--no-audio` 等场景的提交→轮询→MP4 下载，并通过 New API rc.53 插件通道完成同样链路；互斥参数、非整数 seconds、超大请求体、非法模型、私网跨源重定向均在提交前被拒绝。该验证只证明协议、参数、下载与凭据隔离行为，不含真实腾讯账号、真实计费或真实视频质量验收。

**仍未验证：** 其它未列出的真实腾讯/WorkBuddy 付费生成组合与所有模型的实际出片质量。已实测部分见下：上游 2026-12-30 报告曾给出 `minimax-h3` 768P/4 秒约 40.64 credit 等参考值，那是第三方上游实测，不是本 Skill 的本地测量或价格承诺。Jihuarst 的 2026-11-05 用户实测仍只覆盖当时的 `minimax-video-h3`、`kling-video-v3` 和指定 HTTPS 入口，不外推到 Panel/miora。

**真实账号最小复测（2027-01-02，本机新登录的 CN/global 授权副本，隔离 Panel 容器，固定单模型各一次）：** `cn:minimax-video-h3-lite`（`--seconds 4 --resolution 480P`）真实出片并下载 MP4 成功（363,718 字节，`ftyp` 签名校验通过，SHA-256 `3e99f847249cb9b7f22cd55e98ea59fb188ac8e0b979c1cc78c2975c045f3676`）；`global:pixverse-video-v7-f` 首次带参考图加 `aspect_ratio` 被 Panel 本地 400 拒绝（零上游提交），去掉 `aspect_ratio` 后仅提交一次，上游任务失败返回 502「当前模型暂不可用」，无 MP4、未重试。
