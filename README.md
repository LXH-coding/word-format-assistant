# Word 排版助手

一款 Windows 独立桌面小工具：附加到你已经在 Word 或 WPS 中打开的文档，按公文 / 论文 / 通用办公预设一键规范化格式，支持从 `.docx` 模板提取规则、修改前自动快照备份与一键撤销，以及不启动 Office 进程的纯 OOXML 批量处理文件夹。

## 功能列表

- **连接已打开的 Word / WPS 文档**：COM 晚绑定 + ROT 枚举（未保存的新文档也能识别），不新起 Office 进程，不装加载项。
- **一键规范化 / 只做某项**：支持整体规范化，或只改字体、段落、标题层级、页眉页脚、表格。
- **将改清单与角色纠正**：动手前先列出每段将怎么改；正则预判不确定的段落高亮提示，可手动改角色。
- **三重安全网**：修改前导出当前内存快照备份（含未保存文档）、`UndoRecord` 整步撤销（Ctrl+Z 一次全回退）、段落指纹防误改。
- **合规检查**：只出报告不改文档，不触碰文档的已保存状态，报告可导出 JSON。
- **批量处理文件夹**：递归扫描 `.docx`，用 `zipfile` + `lxml` 直接改写 OOXML（不启动 COM / Word / WPS），按相对路径输出到 `<源目录>\_格式化\`，绝不覆盖源文件；也可只检查并输出 `<源目录>\_格式化\检查报告.json`。自动跳过 `_格式化`、`~$` 临时文件、`.doc` / `.docm` 与正在 Word/WPS 中打开的文件。
- **内置与自定义预设**：内置公文（GB/T 9704 风格）、通用论文、通用办公 3 套 YAML 预设；支持 YAML 继承与从 `.docx` 模板提取规则草稿并保存为自定义预设。
- **不自动保存**：修改完成后由用户自己 Ctrl+S 保存，程序绝不调用 `SaveAs`。

> 自动更新与发布属于后续迭代阶段（阶段三，见 `docs/方案.md`）。

## 技术栈

- 后端：Python 3.12、`pywin32`（COM 晚绑定）、`lxml` / `python-docx`（OOXML 与模板提取）、`PyYAML`（预设）、`cryptography` / `requests`（预留自更新依赖）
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
  ui/                  # React + Vite + Tailwind 前端源码（含 BatchPanel，构建到 app/ui/dist）
tests/                 # 纯逻辑 pytest 测试与测试数据生成脚本
docs/方案.md            # 完整设计与实测约束（v2）
```

数据存放位置（升级/重装不丢配置）：
- 设置与自定义预设：`%APPDATA%\word-format-assistant\`
- 修改前备份：`%LOCALAPPDATA%\word-format-assistant\backups\`
- 运行日志：`%APPDATA%\word-format-assistant\logs\app.log`

## 部署说明

当前阶段以源码方式运行（上述「快速开始」步骤）。单文件 exe 打包（PyInstaller）与签名自更新已列入阶段三计划，约定如下：

- 打包时把 `app/ui/dist` 与 `app/rules/presets` 一并打进 exe，运行期不要求 exe 旁存在额外资源文件。
- 发布资产文件名使用 ASCII（避免 GitHub Releases 将中文名替换为下划线），程序显示名仍为中文。
- 签名私钥与内置只读 token 严禁入库（`.secrets/` 与 `app/update/update_defaults.json` 已在 `.gitignore` 中忽略）。

注意：若本机同时装有 WPS 和 MS Word，WPS 可能在 `HKCU` 注册表覆盖 Word 的 COM 入口，导致 `Word.Application` 实际启动 WPS。本程序附加「已打开的文档」不受此影响；需要主动启动 MS Word 时，程序会检测入口占用并给出明确提示。
