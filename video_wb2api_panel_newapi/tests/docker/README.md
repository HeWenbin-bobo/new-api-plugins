# Isolated Panel / New API E2E Harness

本目录提供**按 run 隔离并固定 Panel 源码 revision 与 New API 镜像身份**的隔离测试源码（不是泛化意义上的完全确定性环境），不进入客户端发布内容。客户端 ZIP 只包含 `README.md`、`CHANGELOG.md`、`package.json`、`plugin.js`、`tests/plugin.test.js`、`evals/plugin_fixture.json`；本目录不进入该 ZIP。注意 `wb-gonode:1.26` 构建镜像仍按标签引用，本轮实际解析 digest 为 `sha256:cbb73c14ef23d033dd596120e379ca350a6144a81e4da87314e149c4c707226e`；编译结果通过 `.provenance` 绑定源码 revision 与固定构建命令，但不宣称构建镜像本身或第三方依赖不可变。

## 文件职责

| 文件 | 作用 |
| --- | --- |
| `e2e_env.py` | 运行 ID、容器/网络/工作目录隔离，构建 mock COS/上游和真实 Panel，启动隔离 New API，按 run ID 停止资源 |
| `panel_config.py` | 生成合成 Panel 配置和 CN/global 假账号；不读真实配置 |
| `mock_upstream.py` | miora capabilities/uploads/tasks/batch-get 与 legacy `/v2/images`、`/v2/videos`，并记录请求和提交计数 |
| `mock_cos.py` | 自签 HTTPS COS，提供合成 PNG/JPEG/WebP/MP4、Range 206 和凭据头日志 |
| `newapi_e2e.py` | 初始化隔离 New API、安装插件、创建 type 61 渠道、执行全模型与边界矩阵 |
| `skill_panel_driver.py` | 只替换测试 opener 的私网许可，生产连接/重定向/校验/原子保存逻辑不改 |
| `skill_image_scenarios.py` | 真实 Image CLI 场景，检查输出签名、请求形状和失败零提交 |
| `skill_video_scenarios.py` | 真实 Video CLI 场景，检查 MP4、frames/references、预检和提交计数 |
| `rebuild_client_zips.py` | 按白名单重建三份客户端 ZIP，做 CRC、源一致性、嵌套归档和凭据扫描 |

## 运行

从仓库根目录执行；需要 Docker、OpenSSL 和本地 `wb-gonode:1.26`、`python:3.10-slim-bookworm` 镜像。固定上游源码为 `803bdb71b4c72b5633501d68cad193a2323dcab8`，New API 为 `v1.0.0`（revision `6c4073c5522ea6324d5933aa2bce558573e1deda`），不要用可移动的 `latest` 替代这些基线。

默认源码目录为 `F:\Claude\workbuddy2api-panel-upstream-global-catalog`，可用 `WBMI_PANEL_SOURCE` 显式指定另一个**同一固定 revision 的干净只读检出**（编译前拒绝脏工作树；`WBMI_PANEL_REVISION` 不允许覆盖固定基线）。编译产物按 revision 隔离为 `F:\Claude\_upstream_refs\bin\803bdb71b4c72b5633501d68cad193a2323dcab8\wb2api`，必须存在匹配的 `.provenance` 构建来源文件才复用，否则自动重建，绝不复用无版本 `bin\wb2api` 或来源不明的缓存。New API 通过 digest 固定（`calciumion/new-api@sha256:bfe5e40...`，启动前校验 label revision）启动，不引用 `latest`。运行目录仍按 `WBMI_E2E_RUN_ID` 隔离；不得替换或删除其他 run 的源码、二进制或工作目录。

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONIOENCODING=utf-8
export WBMI_E2E_RUN_ID="$(date +%Y%m%d-%H%M%S)-$$"
info="$(python video_wb2api_panel_newapi/tests/docker/e2e_env.py start)"
ca="$(python -I -c 'import json,sys; print(json.load(sys.stdin)["ca_cert"])' <<< "$info")"
python -I -c 'import sys; sys.path.insert(0, "video_wb2api_panel_newapi/tests/docker"); import e2e_env; print(e2e_env.start_newapi(sys.argv[1]))' "$ca"

# 等待 /api/status 可用；初始化插件、渠道和测试 token：
python video_wb2api_panel_newapi/tests/docker/newapi_e2e.py

# 全矩阵前若需补充测试配额，先停该 run 的 New API，再只改其 volume 内 SQLite：
python -I -c 'import sys; sys.path.insert(0, "video_wb2api_panel_newapi/tests/docker"); import e2e_env; e2e_env.set_newapi_test_quota()'
# 等待 New API 再次可用后运行（管理 API 重新取得 token，不读宿主机 SQLite）：
python video_wb2api_panel_newapi/tests/docker/newapi_e2e.py --skip-bootstrap
```

Skill 场景在独立 Docker 容器中运行，挂载生产脚本副本、临时 fake `config.json`、CA 证书和输出目录，并传入本次 `panel_container`/`panel_internal_url`，不要写死 `wbmi-panel`。

矩阵要求：
- 使用足够的**合成测试配额**覆盖主模型及 multipart、b64_json、Range 等附加场景；不要通过放宽断言掩盖 403。
- `newapi_volume` 是 run 专属 Docker volume。`stop` 只删除本 run 的容器、网络和该 volume；不要在 Windows 宿主机直接读写挂载 SQLite。
- 每个 `global:` 模型都必须检查**本次新增上游任务**的 `realm=global`。Panel 出站会剥离 realm 前缀，不能只按裸模型名聚合，否则会把同名 CN 任务混入国际版断言。
- Skill 场景容器中只挂载单个 `config.json` 文件到 `.../config.json:ro`，**不要**把整个产品目录（如 `/src/jihuarst-image`）只读覆盖，否则会隐藏容器内需要加载的 `scripts/generate.py`。
- 全程 `set -e`；读取最终 Python 汇总与退出码。后置日志/清理命令绝不能掩盖矩阵失败。

```bash
# 停止只删除本次 run 的容器、网络和专属 volume：
python video_wb2api_panel_newapi/tests/docker/e2e_env.py stop
```

真实 WorkBuddy 凭据、真实账号、真实推理和付费调用不参与本测试。运行输出、临时配置、证书、媒体与 SQLite 必须留在仓库外的 run 工作目录或忽略的 `.omc/artifacts/`，不得进入 Git、公开状态文档或客户端 ZIP。你的生产 `new-api-slave` 不属于本测试资源，不能被启动、重启或删除。
