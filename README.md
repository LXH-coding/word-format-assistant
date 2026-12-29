# Word 排版助手

一款 Windows 独立桌面小工具：附加到你已经在 Word 或 WPS 中打开的文档，按公文 / 论文 / 通用办公预设一键规范化格式，支持从 `.docx` 模板提取规则、修改前自动快照备份与一键撤销，以及不启动 Office 进程的纯 OOXML 批量处理文件夹。

## 功能列表

- **连接已打开的 Word / WPS 文档**：COM 晚绑定 + ROT 枚举（未保存的新文档也能识别，自动过滤 `Normal.dotm` 等模板/非正文窗口），同时识别 MS Word 与 WPS 文档，不装加载项。内置 `connect.start(path, expect_kind="word")` 通过 HKLM App Paths 找到真实 `WINWORD.EXE` 带文档路径直接启动（绕过 HKCU 对 `Word.Application` 的 WPS 重定向，不修改注册表）。
- **检查与规范化双流程**：任务台先选预设与统一作用范围（全部格式 / 字体 / 段落 / 标题层级 / 页眉页脚 / 表格），再选「先检查一下」（只读报告）或「一键规范化」（将改清单 → 确认应用）。
- **固定外壳 + 吸底操作栏**：顶栏与底栏固定、仅中间内容滚动；检查报告不出现「确认应用」，将改清单的「确认应用（N 项）」始终吸底可见，0 滚动即可直接确认。
- **将改清单与角色纠正**：统一单栏紧凑列表 + 行内展开详情（段落预览、识别原因、角色下拉、格式对照与同类段落批量改角色）；按待确认角色、页面与页眉页脚、标题、正文、题注、表格文字等分组折叠；支持待确认/将修改/全部/已合规跳过过滤；表格文字默认折叠、空白段默认隐藏；修改角色保留过滤、分组与滚动位置。
- **左侧并排设置栏（248px）**：点顶栏齿轮按钮（`settings-toggle`）在左侧展开设置栏，窗口向左加宽 248px（外框逻辑宽度 380→628），右侧 380px 主面板屏幕位置不动；关闭按钮、「收起设置」或 `Esc` 收回 380px。设置栏内联五组内容：常规（置顶、启动自动检查更新）、预设与模板（导入模板、自定义预设使用/编辑/两步删除、管理预设）、备份与日志（共 N 次备份与占用统计/刷新、管理备份、打开日志目录）、软件更新（内联检查/下载/安装状态与三个安装选项，替代旧底栏 `UpdateBar` 浮层）、关于（Logo、版本、发布者 LXH、仓库链接复制）。模板导入、预设管理与备份管理共用 920px 工作台弹窗，打开时窗口临时向左加宽到 920 逻辑像素（右边缘不动，按 DPI 换算并夹紧到屏幕工作区），同一时刻只开一个，关闭最后一个才恢复。
- **三重安全网**：修改前导出当前内存快照备份（含未保存文档，写入 `meta.json` 记录原路径、时间、主备份文件与大小）、`UndoRecord` 整步撤销（Ctrl+Z 一次全回退）、段落指纹防误改。
- **合规检查**：只出报告不改文档，不触碰文档的已保存状态；首屏给合规概况与按问题类型/角色聚合摘要，报告可导出 JSON，并可携带角色纠正进入修复预览。选择「通用论文」时，报告额外提供「11 类形式审查核对」只读卡片（封面中文/英文、中英文摘要、目录、页眉页码、正文、图片、表格、致谢、参考文献）。
- **更新提示**：自动（或手动）下载并校验新版本后，主界面弹出「新版本已下载完成」对话框展示版本变化与更新说明，提供「立即重启并安装」「退出时安装」「稍后提醒」及「查看设置中的更新详情」；稍后提醒或已登记退出时安装时不再重复弹窗，且可在左侧设置栏随时继续操作。
- **批量处理文件夹**：任务台「更多工具」打开独立批量弹窗；递归扫描 `.docx`，用 `zipfile` + `lxml` 直接改写 OOXML（不启动 COM / Word / WPS），按相对路径输出到 `<源目录>\_格式化\`，绝不覆盖源文件；也可只检查并输出 `<源目录>\_格式化\检查报告.json`。自动跳过 `_格式化`、`~$` 临时文件、`.doc` / `.docm` 与正在 Word/WPS 中打开的文件。
- **内置与自定义预设**：内置公文（GB/T 9704 风格）、通用论文、通用办公 3 套 YAML 预设；支持 YAML 继承与从 `.docx` 模板提取规则草稿并保存为自定义预设。模板导入工作台按角色卡片组织（两列卡片 + 高级按 Word 样式核对），每个角色可选「格式来源」（显示样式名、正文实际使用段数与备用标记）、查看精确格式摘要/示例预览/本机字体缺失提示并就地微调参数（每项可保持原样），默认以 `office_common` 为未覆盖项基础预设且可实时切换；有来源或微调角色保存时以基础预设该角色配置为底合并样式提取字段，未手动改动的 `numbering`/`keyword_*`/`left_cm`/`hanging_cm`/行距等基础规则键不被整体覆盖，手动设为保持原样的字段从最终结果删除；切换基础预设同步刷新未手动修改的页面/页眉/页码与未编辑角色项；高级面板跨角色改派样式来源先内部确认并提示解绑/替换；行单位段距存在时输入磅值会移除对应行单位键。每张卡片有「排版时也套用来源样式名」开关（默认关闭，对应 YAML 可选布尔键 `apply_style`，存量预设缺省 `true` 保持旧行为；预设管理关闭时会同时移除 `style_name`）。预设管理工作台支持自定义/内置分组搜索、内置只读查看、角色/页面/页眉页脚/表格/图片/引用分组编辑、另存副本、导入/导出 YAML、编辑当前预设后清空旧清单；新建/导入/另存统一生成 `custom_YYYYMMDD-HHMMSS-<4位hex>` 唯一 id（允许重名不覆盖，重命名不改 id），并修复自定义文件与内置同 stem 时顶掉内置且删不掉的冲突。自定义预设 YAML 可带顶层 `source_meta` 记录来源模板与各角色来源样式。其中「通用论文」（`thesis_general`，version 2）依据研究生学位论文形式审查规范（文经法哲艺类）11 类整理：摘要正文小四 1.5 倍行距与正文/目录/参考文献小四 1.25 倍行距分开（参考文献另用 `[1]` 自动编号、文本之前/悬挂缩进 0.74cm，可用于交叉引用；正文 `[n]` 引用自动上标）；一二三级标题分别为黑体小二/小三/四号、段前段后按「行」单位设置（实时链路用 Word `LineUnitBefore/LineUnitAfter`，批量链路写 `w:beforeLines/w:afterLines`）、一级标题开启段前分页；目录独立「目录条目」角色避免误判为标题；关键词标签（四号加粗）与词内容（小四不加粗）自动分段设置局部字体；三线表顶/底线 1.5 磅、栏目线 1.0 磅、表内五号不加粗、最小行高 0.8 cm、表头跨页重复；页眉仅规范为楷体_GB2312 四号加粗居中而不覆盖校名文字，罗马数字/阿拉伯数字页码分节与公式斜体、按章编号、续表单位等作为审查卡片人工核对提示。
- **备份管理**：设置栏统计口径改为「共 N 次备份 · 占用 X」（每个一级备份目录或根目录散落 `.docx`/`.xml` 文件算一条，忽略 `~$` 锁文件与空目录）；「管理备份」工作台支持搜索、多选/全选筛选结果、详情查看、在文件夹中显示、打开备份文件、定位原文档（仅记录且文件仍存在时）、删除所选/清空全部（优先移入 Windows 回收站，不可用则回退直接删除，文件被 Word/WPS 占用时列出失败项供重试）。
- **键盘与反馈**：清单视图按 `Enter` 确认应用（焦点不在输入控件、且设置侧栏关闭、无工作台弹窗时）；`Esc` 最高优先级处理工作台弹窗（按 Esc 只尝试关闭最上层弹窗，有未保存修改先弹内部放弃确认，不连带关闭设置侧栏），其后依次为批量弹窗 > 设置侧栏 > 返回/取消当前视图。所有异步操作有按钮内进行态、错误条固定在底栏上方且文本可复制。
- **不自动保存**：修改完成后由用户自己 Ctrl+S 保存，程序绝不调用 `SaveAs`。
- **签名自更新**：公开 GitHub Releases 免 Token 自动更新（直连 `releases/latest/download/latest.json` 与 Release 下载地址，避免 GitHub API 匿名限流；仍兼容可选 Token 与自定义 API/离线 Feed）+ Ed25519 签名 `latest.json` + SHA-256 校验；已安装主程序通过独立助手原位自替换（便携载荷），失败自动回滚 `.old`。
- **品牌与发布者**：彩色 WA 图标统一用于安装包、主程序 exe、窗口标题栏/任务栏、开始菜单快捷方式与界面 Logo；版本资源与安装包发布者均为 `LXH`。提供 Inno Setup 6 每用户安装包（默认目录 `%LOCALAPPDATA%\Programs\word-format-assistant`，仅创建开始菜单快捷方式）和便携单文件 exe。

## 界面与交互流程

界面默认是宽 380px 的三段式外壳：**固定顶栏（Logo / 文档 / 预设 / 设置齿轮）+ 唯一滚动内容区 + 固定吸底操作栏**。进入报告、清单或完成态后，顶栏收敛为一行上下文（返回箭头、文档短名、预设与范围标签、设置齿轮）。点击齿轮在左侧并排展开 248px 设置栏（外框向左加宽至约 628px，右侧主面板屏幕位置不动）。

1. **任务台（主界面）**
   - 选择文档与预设（显示简短说明：公文 / 论文 / 通用办公），选择统一作用范围（全部格式 / 字体 / 段落 / 标题层级 / 页眉页脚 / 表格）；该范围同时作用于检查与规范化。
   - 底栏主按钮「一键规范化」进入将改清单，次按钮「先检查一下」进入只读报告。
   - 模板导入已移至顶栏齿轮 → 设置栏「预设与模板」→「导入模板」，打开 920px 模板导入识别工作台；首页保留「批量处理文件夹…」打开批量处理弹窗，可粘贴文件夹路径或点击「选择文件夹…」调用系统目录选择框。
2. **先检查一下（只读报告）**
   - 首屏展示合规概况（总段落、不合规段数、待确认角色数、表格差异、页眉页脚差异、合规率）与按问题类型 / 角色聚合的可展开摘要；全程只读，不修改文档或保存状态。
   - 可在报告中纠正待确认角色（可重置），底栏固定「返回 / 导出 JSON / 修复 N 处不合规（或生成修复预览）」；点击后携带当前角色纠正进入对应范围的将改清单。报告视图不出现「确认应用」。
3. **一键规范化（将改清单 → 确认应用 → 完成态）**
   - 过滤 tab：待确认 / 将修改 / 全部 / 已合规·跳过；「待确认角色」始终排在最前并默认展开，表格文字默认折叠，空白段默认隐藏并提示「已隐藏 N 个空白段」。
   - 每行显示段落号、单行摘要、角色下拉与展开箭头；点击行展开完整预览、识别原因与「当前 → 目标」格式对照。修改角色会重新拉取清单，并保留当前过滤 tab、分组折叠状态与滚动位置。
   - 底栏固定「返回 / 确认应用（N 项）」，无变更时禁用并说明「无需修改」；点击确认后自动快照备份并复核指纹，再应用修改。
   - 完成态展示修改统计、`Ctrl+S` 保存与 `Ctrl+Z` 一次撤销提示、备份路径（可复制）与警告折叠列表，底栏「完成，继续处理其他文档」。
4. **左侧设置栏（248px）**
   - 点击齿轮展开后窗口向左加宽约 248px（右边缘不动），主界面始终为单栏 + 行内展开详情，不再切换到 720px 双栏工作台。
   - 常用开关（置顶、自动检查更新）、自定义预设列表与「管理预设」工作台、备份统计与「管理备份」工作台、日志目录、软件更新检查与安装、关于与仓库复制都在设置栏内联完成；工作台弹窗关闭后按侧栏最新开关状态恢复 380/628px。
   - 安装包（`word-format-assistant-setup-<ver>.exe`）安装到 `%LOCALAPPDATA%\Programs\word-format-assistant\word-format-assistant.exe`；自更新原位替换该 `word-format-assistant.exe` 便携载荷，不动卸载器。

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

真实 WPS / Microsoft Word 的 v0.2.3 实时引用链路验收（会自动创建并清理独立临时文档与实例；若已有打开的文档或冲突进程会拒绝执行，步骤与判据见 `docs/方案.md` 第 10 节）：

```powershell
python scripts/live_office_regression.py --office both --report "$env:TEMP\live-office-regression-result.json"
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
  ui/                  # React + Vite + Tailwind 前端源码（src/components 视图组件含 SettingsPanel、planGroups.ts、BatchPanel；构建到 app/ui/dist）
scripts/               # PyInstaller 打包签名脚本（含版本资源与 Inno 安装包）、gh 发布脚本、Inno 脚本、多尺寸程序图标
tests/                 # 纯逻辑 pytest 测试与测试数据生成脚本（含更新/回滚/发布脚本测试）
docs/方案.md            # 完整设计与实测约束（v2）
```

数据存放位置（升级/重装不丢配置）：
- 设置与自定义预设：`%APPDATA%\word-format-assistant\`
- 更新节流状态：`%APPDATA%\word-format-assistant\update_state.json`（记录上次检查时间；后台每 20 分钟 tick 一次，但最多每 6 小时请求一次更新源）
- 修改前备份：`%LOCALAPPDATA%\word-format-assistant\backups\`（每次备份为 `<YYYYMMDD-HHMMSS>\<文档名>_内存快照.docx`——Flat OPC 打包失败时兜底 `.xml`，同目录 `meta.json` 记录 `doc_name`、原文档 `source_path`、时间、主备份文件名与大小）
- 运行日志：`%APPDATA%\word-format-assistant\logs\app.log`
- 更新日志：`%APPDATA%\word-format-assistant\logs\update.log`

## 打包、发布与自更新

### 1. 发布资产与安装形态

- 每个正式 Release `v<version>` 上传 4 个 ASCII 资产：`word-format-assistant-<version>.exe`（便携载荷，供自更新使用）、`word-format-assistant-setup-<version>.exe`（Inno Setup 每用户安装包，供首次安装/手动下载）、`latest.json`（签名更新清单）、`SHA256SUMS`。
- **`latest.json` 与 `SHA256SUMS` 只收录便携载荷 `word-format-assistant-<version>.exe`**（自更新要求清单恰好一个 `.exe`，不能把安装向导下载去自替换）。脚本清理旧产物时会跳过 `-setup-` 安装包。
- 安装包固定 `AppId`、`AppPublisher=LXH`、`PrivilegesRequired=lowest`，默认安装目录 `%LOCALAPPDATA%\Programs\word-format-assistant`，安装后的主程序固定命名为 `word-format-assistant.exe`（自带 FileVersion/CompanyName=LXH 与多尺寸图标）；只创建开始菜单快捷方式「Word 排版助手」，不创建桌面图标。
- 程序未做 Authenticode 代码签名（文件元数据与安装包发布者均为 LXH，自更新完整性由 Ed25519 签名与 SHA-256 保障）。首次从浏览器下载安装包或便携 exe 时 Windows SmartScreen 可能提示「未知发布者」，选择「更多信息 → 仍要运行」即可。
- 单文件 exe 内置 `app/ui/dist`、`app/rules/presets` 与 `scripts/app.ico`（同时通过 `webview.start(icon=...)` 设为窗口图标）；若存在 `app/update/update_defaults.json` 才额外内置，缺失也能正常构建（公开仓库默认免 Token，无需该文件）。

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
3. 默认仓库 `LXH-coding/word-format-assistant` 为**公开仓库**，自更新**不需要 Token**，也不需要创建 `app/update/update_defaults.json`。如将来需要覆盖仓库或接私有仓库，可复制 `app/update/update_defaults.example.json`（`token` 默认为 `""`）或设置环境变量覆盖；可选 Token 仅用于私有仓库兼容，日志与错误中的 token（含 URL 编码形式）仍统一经 `mask_token` 脱敏。

### 3. 更新流程、状态与回滚

- 设置栏「启动自动检查更新」开关（默认开启，持久化在 `settings.json` 的 `auto_check_update`）控制后台周期检查。开启时 GUI 启动约 5 秒后首次检查，之后每 20 分钟 tick 调用一次 `check(force=False)`；`%APPDATA%\word-format-assistant\update_state.json` 持久化 `last_checked`，6 小时内自动检查节流跳过，因此不会每个 tick 都请求更新源。关闭开关会取消当前延迟/周期调度并让后台线程退出；重新开启无需重启应用，立即检查一次（仍受 6 小时节流）并恢复周期调度；重复启动或重复开启不会产生多个线程，窗口关闭时非阻塞停止调度。手动「检查更新」走 `force=True`，不受自动开关或节流限制。仅自动检查失败静默记录到 `update.log`，不弹窗；手动检查失败在设置栏「软件更新」内联展示原因。
- 严格顺序：① 版本三元组比较（相等或更旧视为已是最新，拒绝降级）→ ② Ed25519 验签（签名消息 `"app release <version>\n" + signed.sums`，version 不带 `v`）→ ③ 资产必须同时在 `assets` 与 `signed.sums`，SHA-256/大小匹配 → ④ 下载到 `%TEMP%\wordfmt-update\<version>\<name>.part` 并边下边算 SHA-256 → ⑤ 复核通过后原子改名为可用文件；不一致立即删除 `.part` 并拒绝。
- 公开仓库 GitHub 模式（无 Token 且默认 `api.github.com`）：直接通过 `https://github.com/<owner>/<repo>/releases/latest/download/latest.json` 拉取清单（跟随 302），再从 `releases/download/v<ver>/<asset>` 下载便携 exe，不调用 `api.github.com`，避免未认证 60 次/小时限额。配置了可选 Token 或自定义 API 地址时走原 `GET /repos/.../releases/latest` + asset API 方式；跨域 302 到对象存储时显式移除 `Authorization`/`Cookie`。
- 状态机为 `idle` / `checking` / `up_to_date` / `downloading` / `ready` / `error`（`snapshot()` 另含 `frozen` 布尔值标识是否为打包 exe）。软件更新在左侧设置栏「软件更新」内联展示：下载中显示不定进度条、文件名与大小；`ready` 时内联展示可滚动更新说明与「立即重启安装」「退出时安装」「稍后」；源码模式禁用两个安装按钮并提示安装版可用。侧栏打开期间按 500ms（检查/下载中）或 3s（其余状态）轮询，关闭即停止。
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

也可把 `WORDAPP_UPDATE_FEED` 设为本地目录路径（替换示例路径中的 `v0.1.0` 为对应版本目录，如 `release/v0.2.7`）。篡改 Feed 中 exe、`signed.sums` 或版本号可复现 SHA-256/验签/降级拒绝路径。

### 5. 发布命令（云端推荐与本地兜底）

#### 推荐：GitHub 云端一键发布（方案 A）

```powershell
# 只编译验证：不签名、不碰私钥、不创建 tag/Release（无需审批）
gh workflow run release.yml --ref develop -f mode=dry-run

# 正式发布：notes 必填（Markdown 文本）
gh workflow run release.yml --ref develop -f mode=publish -f notes "更新说明 Markdown"
```

- 两段式流程：`build` job 在无 Secrets 环境下编译便携 exe 与 setup 安装包并上传临时 artifact；`publish` job 声明 `environment: release`，由 GitHub 在启动前挂起等待 `release` 环境审批（Required reviewer：`LXH-coding`；负责人经 owner 明确授权后可通过 `gh api` 代批）。批准后仅在签名步骤注入 `UPDATE_SIGNING_KEY_PEM` 写入 `%RUNNER_TEMP%` 临时私钥文件，并在 `finally` 中立即删除临时私钥文件、清空环境变量。
- 发布阶段不重编 exe：下载 `build` 的未签名双 exe，复用便携 exe 重算签名清单，再调用 `gh release create ... --target <github.sha>` 由 GitHub 服务端在目标 commit 创建 `v<version>` tag（lightweight tag）并发布非草稿 Release 上传 4 个资产（便携 exe、setup 安装包、`latest.json`、`SHA256SUMS`）；不预先本地推 tag，避免中途失败留下无法删除的孤儿 tag 锁死版本号。最后由 `scripts/verify_remote_release.py` 自动核对远端资产 size/digest、公开 `latest.json` 验签与远端 tag 指向 commit。
- 安全护栏：仅允许从 `develop` 分支手动触发；`publish` 模式拒绝覆盖已存在的 tag/Release 版本；`dry-run` 完全不需要私钥；私钥只存在 `release` 环境 Secrets 中，仓库 Actions 默认权限为只读，只有 `publish` job 显式声明 `contents: write`。
- 产物同步到本机目录（从 GitHub Release 下载 4 个资产并核对官方 size/digest 与签名后写入，拒绝删除目标目录内的陌生文件）：

```powershell
python scripts/sync_main_release.py --version 0.2.8 --dest "C:\path\to\main\release\v0.2.8"
```

#### 本地打包与发布（兜底）

```powershell
cd app/ui
npm.cmd install --no-audit --no-fund
npm.cmd run build
cd ../..

python scripts/build_release.py --notes "更新说明" --key C:/path/to/update_ed25519_private.pem
```

- 输出到 `release/v<version>/`：`word-format-assistant-<version>.exe`（便携载荷）、`word-format-assistant-setup-<version>.exe`（Inno 安装包）、`SHA256SUMS`、`latest.json`。脚本自动写入 PyInstaller 版本资源（`CompanyName=LXH`、`FileVersion` 等）并使用已提交的多尺寸 `scripts/app.ico`（缺失时才兜底生成），校验私钥推导公钥与 `UPDATE_PUBLIC_KEY_HEX` 一致、内置公钥验签通过、安装包未被误签进 `latest.json`。
- 可选参数：`--build-ui` 强制重建前端；`--notes-file <path>` 从文件读取说明；`--skip-pyinstaller --exe <path>` 复用已有 exe 重算签名清单并打安装包；`--skip-installer` 只产便携 exe 三件套；`--build-only` 只编译前端、便携 exe 与安装包到目标目录（不加载私钥、不生成签名清单，与 `--skip-pyinstaller` 互斥）；`--iscc <path>` 指定 `ISCC.exe`（默认自动查找 Inno Setup 6）；`--key` 指定私钥路径（默认 `.secrets/update_ed25519_private.pem` 或 `UPDATE_SIGNING_KEY_PATH`）。打包安装包前需安装 Inno Setup 6（例如 `winget install JRSoftware.InnoSetup`）。

```powershell
# 仅打印将执行的 gh 命令，不访问远端
python scripts/publish_release.py --version 0.2.7 --notes "更新说明" --dry-run

# 正式发布：创建非草稿 Release v0.2.7 并上传 4 个资产（若目录里有 setup 安装包）
python scripts/publish_release.py --version 0.2.7 --notes "更新说明"
```

- `publish_release.py` 使用本机 `gh` 登录态创建或更新 `v<version>` Release：目录存在 `word-format-assistant-setup-<version>.exe` 时上传 4 个资产，否则上传 3 个便携三件套；不读取内置只读 Token。支持 `--notes`、`--notes-file`、`--draft`、`--dry-run`、`--allow-mismatch`；已有 Release 上传带 `--clobber`，`create` 超时失败会自动复查远端是否已创建并转为覆盖上传，网络错误最多重试 3 次；结束后校验远端资产名完整且全为 ASCII。
- 首次安装命令示例（静默安装到默认目录，不带 `/NOICONS` 才会创建开始菜单快捷方式）：`word-format-assistant-setup-0.2.7.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART`。

### 6. 更新 API 契约（pywebview）

| API | 行为 |
|---|---|
| `get_update_state()` | 返回 `{ok, state}`；`state` 含 `status/current_version/version/notes/path/sha256/size/error/message/can_install/pending_on_exit/dismissed/last_checked/frozen` |
| `check_update()` | 手动强制检查（同步完成检查+下载校验），返回最新 `state`；失败以 `status=error` 返回脱敏原因 |
| `install_update_now()` | 仅冻结 exe：启动替换助手后关闭窗口；源码模式返回明确错误 |
| `install_update_on_exit()` | 仅冻结 exe：写入 `pending_update` 并返回确认；用户正常关闭窗口时触发助手 |
| `dismiss_update()` | 本次会话忽略当前版本提示，并取消退出时安装登记 |

### 7. 设置与窗口 API 契约（pywebview）

| API | 行为 |
|---|---|
| `set_sidebar_open(open)` | 展开/收起左侧 248px 设置侧栏：展开时向左加宽窗口（右边缘不动），收起恢复；退出持久化宽度固定 380。已取代并删除旧 `set_expanded` |
| `set_workspace_expanded(expanded)` | 临时将外层窗口加宽到 920 逻辑像素（右边缘不动、按 DPI 换算、夹紧屏幕工作区），前后记录基准 bounds；关闭时按当前侧栏最新开关状态恢复 380/628 逻辑宽，加宽期间 `set_sidebar_open` 只更新标志不改外层宽度 |
| `get_settings_overview()` | 返回置顶/自动更新设置、备份次数与主备份文件总字节数（与 `list_backups` 同口径）、预设/备份/日志目录、版本、`publisher="LXH"`、`repo_url` 与 `frozen` |
| `set_on_top(on_top)` / `set_auto_check_update(enabled)` | 合并写 `settings.json`（保留 `pending_update` 等其他键）；后者同步 `UpdateService.set_auto_check_enabled` |
| `extract_template(path, base_preset_id)` / `rebase_extraction(extraction, base_preset_id)` | 提取 `.docx` 模板样式/正文直接格式/页眉页脚/页面并返回候选样式（含 `usage_count`/`sample_text`/缺失字体）；按新基础预设重拼草稿与 `default_roles` |
| `save_imported_preset(draft, source_meta)` / `get_preset_detail(preset_id)` / `update_custom_preset(preset_id, draft)` | 以唯一 `custom_*` id 新建自定义预设；读取完整详情；原子更新自定义预设（重命名不改 id，保留未暴露字段与 `source_meta`） |
| `import_preset_file()` / `export_custom_preset(preset_id)` / `delete_custom_preset(preset_id)` | YAML 导入（展开 `extends`、校验失败不落盘）、导出完整 YAML、仅自定义安全删除（内置仅从物理内置目录读取，永不被删除；同名冲突文件独立 id `customfile__<stem>`） |
| `open_data_dir(kind)` | 仅接受 `presets` / `backups` / `logs` 白名单，自动创建目录后用系统资源管理器打开 |
| `list_backups()` / `delete_backups(ids)` / `reveal_backup(backup_id)` / `open_backup(backup_id)` / `reveal_source_doc(backup_id)` | 备份列表与统计（目录/散落文件按备份次数计数）；按合法 id 映射删除（回收站优先、失败回退物理删除并报告占用失败）；在文件夹中显示/打开备份/定位原文档（不信任前端路径） |

### 8. 真实 Microsoft Word 与 WPS 并存说明

若本机同时装有 WPS 和 MS Word，WPS 可能在 `HKCU` 注册表把 `Word.Application` 重定向到 `wps.exe /Automation`，使双击 `.docx` 默认用 WPS 打开或 `CoCreateInstance("Word.Application")` 实际启动 WPS。本程序**不修改注册表或文件关联**：

- 枚举已打开文档时通过 `app.Path` 准确区分 `kind="word"` 与 `kind="wps"`，并过滤 `hwnd=0`、`doc.Type != 0` 及 `.dot/.dotm/.dotx`（如 `Normal.dotm`）。
- 代码内主动启动真实 Word（`app.com.connect.start(path, expect_kind="word")`）不再走被重定向的 ProgID，而是读取 HKLM `App Paths\Winword.exe` 解析真实 `WINWORD.EXE`，用 `subprocess.Popen([winword_exe, docx_path])` 打开文档并从 ROT 发现并返回该真实 Word 文档的 COM 对象。附加后的检查/规范化/撤销流程与 WPS 共用同一套实时引擎。
