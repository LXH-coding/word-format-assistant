# Word 排版助手

一款 Windows 独立桌面小工具：附加到你已经在 Word 或 WPS 中打开的文档，按公文 / 论文 / 通用办公预设一键规范化格式，支持从 `.docx` 模板提取规则、修改前自动快照备份与一键撤销，以及不启动 Office 进程的纯 OOXML 批量处理文件夹。

## 功能列表

- **连接已打开的 Word / WPS 文档**：COM 晚绑定 + ROT 枚举（未保存的新文档也能识别），不新起 Office 进程，不装加载项。
- **检查与规范化双流程**：任务台先选预设与统一作用范围（全部格式 / 字体 / 段落 / 标题层级 / 页眉页脚 / 表格），再选「先检查一下」（只读报告）或「一键规范化」（将改清单 → 确认应用）。
- **固定外壳 + 吸底操作栏**：顶栏与底栏固定、仅中间内容滚动；检查报告不出现「确认应用」，将改清单的「确认应用（N 项）」始终吸底可见，0 滚动即可直接确认。
- **将改清单与角色纠正**：按待确认角色、页面与页眉页脚、标题、正文、题注、表格文字等分组折叠；支持待确认/将修改/全部/已合规跳过过滤；表格文字默认折叠、空白段默认隐藏（提示隐藏数量并可一键显示）；紧凑行点击展开差异对照，支持同类段落一键批量改角色、手动调整计数与重置。
- **宽窄双模式**：380px 单栏紧凑面板；720px 展开为左右双栏工作台（左侧分组过滤列表、右侧选中段落详情与批量操作），切换时保留过滤、展开分组、选中项与角色纠正。
- **三重安全网**：修改前导出当前内存快照备份（含未保存文档）、`UndoRecord` 整步撤销（Ctrl+Z 一次全回退）、段落指纹防误改。
- **合规检查**：只出报告不改文档，不触碰文档的已保存状态；首屏给合规概况与按问题类型/角色聚合摘要，报告可导出 JSON，并可携带角色纠正进入修复预览。
- **批量处理文件夹**：任务台「更多工具」打开独立批量弹窗；递归扫描 `.docx`，用 `zipfile` + `lxml` 直接改写 OOXML（不启动 COM / Word / WPS），按相对路径输出到 `<源目录>\_格式化\`，绝不覆盖源文件；也可只检查并输出 `<源目录>\_格式化\检查报告.json`。自动跳过 `_格式化`、`~$` 临时文件、`.doc` / `.docm` 与正在 Word/WPS 中打开的文件。
- **内置与自定义预设**：内置公文（GB/T 9704 风格）、通用论文、通用办公 3 套 YAML 预设；支持 YAML 继承与从 `.docx` 模板提取规则草稿并保存为自定义预设（模板导入弹窗头尾固定、映射列表独立滚动）。
- **键盘与反馈**：清单视图按 `Enter` 确认应用（焦点不在输入控件时），`Esc` 返回/取消当前视图或关闭弹窗；批量弹窗打开时 `Esc` 只关闭批量弹窗（运行中需先取消），不会误触底层清单。所有异步操作有按钮内进行态、错误条固定在底栏上方且文本可复制。
- **不自动保存**：修改完成后由用户自己 Ctrl+S 保存，程序绝不调用 `SaveAs`。
- **签名自更新**：GitHub 私有 Releases + Ed25519 签名 `latest.json` + SHA-256 校验；单文件 exe 通过独立助手自替换，失败自动回滚 `.old`。

## 界面与交互流程

界面采用明确的三段式外壳：**固定顶栏（文档 / 预设 / 置顶与展开）+ 唯一滚动内容区 + 固定吸底操作栏**。进入报告、清单或完成态后，顶栏收敛为一行上下文（返回箭头、文档短名、预设与范围标签、置顶/展开图标）。

1. **任务台（主界面）**
   - 选择文档与预设（显示简短说明：公文 / 论文 / 通用办公），选择统一作用范围（全部格式 / 字体 / 段落 / 标题层级 / 页眉页脚 / 表格）；该范围同时作用于检查与规范化。
   - 底栏主按钮「一键规范化」进入将改清单，次按钮「先检查一下」进入只读报告。
   - 「更多工具 → 批量处理文件夹…」打开批量处理弹窗，可粘贴文件夹路径或点击「选择文件夹…」调用系统目录选择框。
2. **先检查一下（只读报告）**
   - 首屏展示合规概况（总段落、不合规段数、待确认角色数、表格差异、页眉页脚差异、合规率）与按问题类型 / 角色聚合的可展开摘要；全程只读，不修改文档或保存状态。
   - 可在报告中纠正待确认角色（可重置），底栏固定「返回 / 导出 JSON / 修复 N 处不合规（或生成修复预览）」；点击后携带当前角色纠正进入对应范围的将改清单。报告视图不出现「确认应用」。
3. **一键规范化（将改清单 → 确认应用 → 完成态）**
   - 过滤 tab：待确认 / 将修改 / 全部 / 已合规·跳过；「待确认角色」始终排在最前并默认展开，表格文字默认折叠，空白段默认隐藏并提示「已隐藏 N 个空白段」。
   - 每行显示段落号、单行摘要、角色下拉与展开箭头；点击行展开完整预览、识别原因与「当前 → 目标」格式对照。修改角色会重新拉取清单，并保留当前过滤 tab、分组折叠状态与滚动位置。
   - 底栏固定「返回 / 确认应用（N 项）」，无变更时禁用并说明「无需修改」；点击确认后自动快照备份并复核指纹，再应用修改。
   - 完成态展示修改统计、`Ctrl+S` 保存与 `Ctrl+Z` 一次撤销提示、备份路径（可复制）与警告折叠列表，底栏「完成，继续处理其他文档」。
4. **720px 展开态**
   - 清单视图切换为左右双栏工作台：左侧约 57% 为分组导航与紧凑列表（独立滚动），右侧约 43% 为选中段落详情、角色下拉、同类段落批量应用与格式对照（独立滚动）；全局底栏保持固定。

## 技术栈

- 后端：Python 3.12、`pywin32`（COM 晚绑定）、`lxml` / `python-docx`（OOXML 与模板提取）、`PyYAML`（预设）、`cryptography` / `requests`（更新签名与下载）
- 界面：`pywebview`（WebView2）+ React 18 + TypeScript + Vite + Tailwind CSS（构建为本地静态资源，运行时不依赖外网）
- 测试：`pytest`（纯规则测试，无需启动 Word/WPS）

## 快速开始

环境要求：Windows 10/11、Python 3.12、Node.js 20+（含 npm）、已安装 WPS 文字或 Microsoft Word 2016+、Edge WebView2 运行时（Win10/11 通常已内置）。

### 1. 安装后端依赖

```powershell
python -m pip install -r requirements-dev.txt
```

### 2. 构建前端

```powershell
cd app/ui
npm.cmd install
npm.cmd run build
cd ../..
```

构建产物输出到 `app/ui/dist`（已加入 `.gitignore`）。

### 3. 启动程序

在仓库根目录执行：

```powershell
python -m app.main
```

先在 WPS 或 Word 中打开一个 `.docx` 文档，面板顶栏会自动列出已打开的文档。

### 4. 批量处理文件夹

1. 点击「批量处理文件夹…」→「选择文件夹…」，选择源目录。
2. 选择预设、范围，以及模式：
   - **规范化并输出副本**：输出到 `<源目录>\_格式化\<相对路径>`，保留子目录结构，源文件字节与修改时间不变。
   - **只检查并输出报告**：不生成任何 `.docx`，仅在 `<源目录>\_格式化\检查报告.json` 写入结构化检查报告。
3. 点击开始后可查看实时进度与当前文件，点击「取消批处理」会在当前文件结束后协作停止。

扫描会跳过 `_格式化` 输出目录、`~$*` 临时文件、`.doc`（旧格式）、`.docm`（含宏）以及其他非 `.docx` 文件；正在 Word/WPS 中打开的文档按「已打开文档路径集合」跳过并记录原因。单个文件损坏只记为失败，不中断其余文件。

### 5. 运行测试

```powershell
python -m pytest
```

生成手工验收用的测试 `.docx`（输出到临时目录，不写入仓库）：

```powershell
python tests/seed_fixtures.py
```

## 项目结构

```
app/
  main.py              # GUI 入口、pywebview 桥接 API、文件/文件夹对话框与异步批处理任务
  paths.py             # %APPDATA% / %LOCALAPPDATA% 数据目录
  version.py           # 版本号
  com/                 # COM 连接（ROT 枚举、重试）、样式与文档读写原语、分组撤销
  rules/               # 预设 YAML 校验与继承、角色正则预判、docx 模板提取、内置预设
  engine/              # 内存快照备份、将改清单、合规检查、实时应用、OOXML 批量处理
  update/              # 更新客户端状态机、--apply-update 替换助手、配置模板
  ui/                  # React + Vite + Tailwind 前端源码（src/components 视图组件、planGroups.ts、BatchPanel、UpdateBar；构建到 app/ui/dist）
scripts/               # PyInstaller 打包签名脚本、gh 发布脚本、程序图标
tests/                 # 纯逻辑 pytest 测试与测试数据生成脚本（含更新/回滚/发布脚本测试）
docs/方案.md            # 完整设计与实测约束（v2）
```

数据存放位置（升级/重装不丢配置）：
- 设置与自定义预设：`%APPDATA%\word-format-assistant\`
- 更新节流状态：`%APPDATA%\word-format-assistant\update_state.json`（记录上次检查时间，最多每 6 小时自动检查一次）
- 修改前备份：`%LOCALAPPDATA%\word-format-assistant\backups\`
- 运行日志：`%APPDATA%\word-format-assistant\logs\app.log`
- 更新日志：`%APPDATA%\word-format-assistant\logs\update.log`

## 打包、发布与自更新

### 1. 发布资产命名

- GitHub Releases 资产统一使用 ASCII 文件名：`word-format-assistant-<version>.exe`、`latest.json`、`SHA256SUMS`，避免 GitHub 将中文资产名替换为下划线。
- 程序界面显示名、窗口标题仍为中文「Word 排版助手」；安装目录中保留用户当前 exe 文件名，快捷方式不因升级失效。
- 单文件 exe 内置 `app/ui/dist`、`app/rules/presets`；若存在 `app/update/update_defaults.json` 才额外内置，缺失也能正常构建。

### 2. 更新配置、密钥与公钥

1. 生成本机 Ed25519 签名密钥（只在 `.secrets/` 保存私钥，禁止提交或打印私钥内容）：

```python
from pathlib import Path
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

path = Path(".secrets/update_ed25519_private.pem")
path.parent.mkdir(parents=True, exist_ok=True)
key = Ed25519PrivateKey.generate()
path.write_bytes(key.private_bytes(
    serialization.Encoding.PEM,
    serialization.PrivateFormat.PKCS8,
    serialization.NoEncryption(),
))
print(key.public_key().public_bytes(
    serialization.Encoding.Raw, serialization.PublicFormat.Raw
).hex())
```

2. 将输出的 32 字节公钥 hex 写入 `app/update/client.py` 的 `UPDATE_PUBLIC_KEY_HEX`（当前仓库已内置对应公钥）。公钥可公开入库；私钥 `.secrets/update_ed25519_private.pem` 已被 `.gitignore` 忽略，绝不入库、不打进 exe、不写日志。
3. 复制模板配置 `app/update/update_defaults.example.json` 为 `app/update/update_defaults.json`（已 gitignored），填写：

```json
{
  "repo_owner": "LXH-coding",
  "repo_name": "word-format-assistant",
  "token": "<只读 fine-grained PAT>"
}
```

在 GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens 生成仅限该私有仓库、权限为 `Contents: Read-only` 的 PAT 并填入 `token`。配置文件不存在时自动降级为无 token：公开仓库可无 token 访问；私有仓库未配置 token 时自动检查静默跳过，手动「检查更新」会提示配置只读 Token / 检查权限。日志与错误信息中的 token（含 URL 编码形式）统一经 `mask_token` 脱敏。

### 3. 更新流程、状态与回滚

- GUI 启动后约 5 秒后台自动检查一次；`%APPDATA%\word-format-assistant\update_state.json` 持久化 `last_checked`，6 小时内自动检查直接节流跳过；手动「检查更新」走 `force=True` 不受节流限制。仅自动检查失败静默记录到 `update.log`，不弹窗；手动检查失败在底栏浮层展示具体原因。
- 严格顺序：① 版本三元组比较（相等或更旧视为已是最新，拒绝降级）→ ② Ed25519 验签（签名消息 `"app release <version>\n" + signed.sums`，version 不带 `v`）→ ③ 资产必须同时在 `assets` 与 `signed.sums`，SHA-256/大小匹配 → ④ 下载到 `%TEMP%\wordfmt-update\<version>\<name>.part` 并边下边算 SHA-256 → ⑤ 复核通过后原子改名为可用文件；不一致立即删除 `.part` 并拒绝。
- 私有仓库 GitHub 模式：`GET /repos/<owner>/<repo>/releases/latest` 带 `Authorization: Bearer <token>`，再通过 Release asset API `url` + `Accept: application/octet-stream` 下载 `latest.json` 和 exe。跨域 302 到对象存储时显式移除 `Authorization`，避免 token 泄露到第三方域名。
- 状态机为 `idle` / `checking` / `up_to_date` / `downloading` / `ready` / `error`。下载校验完成后状态为 `ready`，底栏主按钮上方状态行显示「新版本 vX.Y 已就绪，重启生效」，展开浮层（向上弹至内容区、不遮挡主按钮，支持 `Esc` 或点击外部关闭）提供「立即重启安装」「退出时安装」「稍后」；不弹系统弹窗，也不打断当前 COM 文档操作。
- 「退出时安装」把 `pending_update` 写入 `%APPDATA%\word-format-assistant\settings.json`，在用户正常关闭窗口时启动助手；「稍后」仅在本次会话忽略该版本并清除退出安装登记。
- 助手流程：主程序复制自身到 `%TEMP%\wordfmt-updater\updater-<pid>.exe`，以 `CREATE_NO_WINDOW | DETACHED_PROCESS` 启动 `--apply-update <新exe> <sha256> <version> <pid> <安装目录> <当前exe名>`，随后退出；助手等待主 PID 退出（带超时与自身 PID 防呆）→ 复核新 exe SHA-256 → 先复制到安装目录 `<当前exe名>.new` 并复核 → 备份当前 exe 为 `<当前exe名>.old` → 将 `.new` 原子替换到原 exe 名 → 启动新版 → 清理 `.old`。任一步失败则清理 `.new` 半成品、还原 `.old` 并尝试重启旧版，关键事件写入 `logs/update.log`（不记 token）。下次启动/助手运行只清理本程序命名模式的 `.old`、`%TEMP%\wordfmt-update*` 与 `updater-*.exe` 残留。
- 源码运行模式（非 `sys.frozen`）禁用实际自替换，调用安装 API 会返回「源码运行模式不支持自替换安装，请使用打包后的 exe」；助手核心函数支持显式测试目标路径用于单元测试。

### 4. 环境变量与离线 Feed 调试

| 环境变量 | 作用 |
|---|---|
| `WORDAPP_UPDATE_REPO` | 覆盖仓库，格式 `owner/name` |
| `WORDAPP_UPDATE_TOKEN` | 覆盖内置只读 Token（不写日志） |
| `WORDAPP_UPDATE_FEED` | 覆盖更新源：本地目录、`latest.json` 路径，或 HTTP(S) Feed 根目录/URL |
| `WORDAPP_UPDATE_API_BASE` | 覆盖 GitHub API 根地址（默认 `https://api.github.com`） |

离线 Feed 模式同样完整执行版本比较、Ed25519 验签、`signed.sums` 匹配与 SHA-256/大小校验；本地目录或 HTTP Feed 直接从 Feed 根目录读取 `latest.json` 与资产文件。调试示例：

```powershell
python -m http.server 8765 --directory release/v0.1.0
$env:WORDAPP_UPDATE_FEED = "http://127.0.0.1:8765"
python -m app.main
```

也可把 `WORDAPP_UPDATE_FEED` 设为本地目录路径。篡改 Feed 中 exe、`signed.sums` 或版本号可复现 SHA-256/验签/降级拒绝路径。

### 5. 本地打包与发布命令

```powershell
cd app/ui
npm.cmd install --no-audit --no-fund
npm.cmd run build
cd ../..

python scripts/build_release.py --notes "更新说明"
```

- 输出到 `release/v<version>/`：`word-format-assistant-<version>.exe`、`SHA256SUMS`、`latest.json`。脚本按需生成 `scripts/app.ico`，校验私钥推导公钥与 `UPDATE_PUBLIC_KEY_HEX` 一致、内置公钥验签通过、资产名全部 ASCII。
- 可选参数：`--build-ui` 强制重建前端；`--notes-file <path>` 从文件读取说明；`--skip-pyinstaller --exe <path>` 复用已有 exe 仅重算签名清单；`--key` 指定私钥路径（默认 `.secrets/update_ed25519_private.pem`）。

```powershell
# 仅打印将执行的 gh 命令，不访问远端
python scripts/publish_release.py --version 0.1.0 --notes "更新说明" --dry-run

# 真正发布时使用本机 gh 登录态（本任务未执行）
python scripts/publish_release.py --version 0.1.0 --notes "更新说明"
```

- `publish_release.py` 使用本机 `gh` 登录态创建 `v<version>` Release 并上传三个资产；不读取内置只读 Token。支持 `--notes`、`--notes-file`、`--draft`、`--dry-run`、`--allow-mismatch`；已有 Release 上传时始终带 `--clobber` 覆盖同名资产。默认校验目标版本与 `app/version.py` 及 `latest.json` 一致。
- **本次交付仅完成本地打包、签名自检与发布脚本 `--dry-run` 测试，尚未创建真实 GitHub Release 或推送任何 tag。**

### 6. 更新 API 契约（pywebview）

| API | 行为 |
|---|---|
| `get_update_state()` | 返回 `{ok, state}`；`state` 含 `status/current_version/version/notes/path/sha256/size/error/message/can_install/pending_on_exit/dismissed/last_checked` |
| `check_update()` | 手动强制检查（同步完成检查+下载校验），返回最新 `state`；失败以 `status=error` 返回脱敏原因 |
| `install_update_now()` | 仅冻结 exe：启动替换助手后关闭窗口；源码模式返回明确错误 |
| `install_update_on_exit()` | 仅冻结 exe：写入 `pending_update` 并返回确认；用户正常关闭窗口时触发助手 |
| `dismiss_update()` | 本次会话忽略当前版本提示，并取消退出时安装登记 |

注意：若本机同时装有 WPS 和 MS Word，WPS 可能在 `HKCU` 注册表覆盖 Word 的 COM 入口，导致 `Word.Application` 实际启动 WPS。本程序附加「已打开的文档」不受此影响；需要主动启动 MS Word 时，程序会检测入口占用并给出明确提示。
