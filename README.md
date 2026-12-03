# 2D_3D_Lego

把单张主体图片转换为带颜色的 3D 模型，再转换成 LEGO 模型的实验流水线。

**[公开示例](docs/examples/README.md)** · [场景分割示例](docs/examples/scenes.md)

目前的主路线：

```text
图片 → 透明底检查 / Florence-2 + SAM 2 抠图
     → Hunyuan3D-2mini 无色几何
     → UniTEX 六视图着色 + LTM 贴图
     → 自动朝向校正 + LEGO 调色板映射及局部颜色连贯处理
     → Legolization → MPD / 可选 Bundle
```

本仓库用于队友交流、查看实现和部署复现。包含我们编写的接入代码、网页 UI、分析工具、历史试验，以及说明书所需的固定源码快照和中文字体；模型权重、虚拟环境、LDraw 零件库、用户上传图片、历史运行结果和私人配置不在仓库中。这是源码版，首次使用需要配置模型环境；支持 Windows 本机搭配远端 UniTEX，也支持整条流程部署在 Linux GPU 服务器，尚未提供一键安装包。说明书属于可选本机组件，安装方法见 [部署说明](docs/SETUP.md)。

## 当前能力

- **3D 文件 → LEGO** 沿用图片流程的双栏布局。上传 STL 或无色 PLY 后，可分步整理 Mesh、转换 LEGO。彩色 PLY 增加生成贴图一步。每个阶段可以预览产物并载入历史版本。场景分割页的实例转换参数只需选择 studs。两页均可停止求解，并共用图片流程的拼搭指南与稳定性分析。安装和配置见 [3D / ArUco 部署](docs/SETUP_3D_AR.md)。可下载的输入、模型和各例验收状态见 [公开示例](docs/examples/README.md)。

- 有效透明底输入跳过重新抠图；实底图使用 Florence-2 定位与 SAM 2 候选掩膜。
- Hunyuan 生成无色几何，UniTEX 负责六视图生成和最终贴图；六视图完成并不代表贴图完成。
- 支持两种部署方式：Windows 本机配合远端 UniTEX；或在 Linux / A800 上完成全部阶段，UniTEX 直接本机调用，无需 SSH 回连。
- 有输入、几何、六视图和 LEGO 构建的验收开关，支持断点续跑。
- UI 展示图像与模型下载链接、停止任务、求解警告及 Legolization 原生推荐宽度；GLB、PLY 模型可在卡片中自动旋转、拖动查看，LEGO MPD 预览还需要本机 LDraw 零件库。
- 可选的右侧阶段助手默认使用 GPT‑5.6 Sol。配置相关 API 后，可修改输入透明底图或 UniTEX 六视图，也可调用部分 Legolization CLI 工作流。助手生成的候选须在卡片上确认。
- 同一模型可生成多个 Stud 尺寸，结果分别保存在 `lego-8/`、`lego-16/` 等目录。
- 「参数化建筑」支持从单张建筑照片生成 LEGO 模型。视觉 Agent 编写建筑参数，本地程序用真实 LDraw 零件搭建，网页可旋转预览并下载 Studio 可打开的 MPD、GLB、参数和零件清单。[安装、视觉 API 配置与搭建流程](parametric_web/README.md)
- 点击 LEGO 卡片名称打开当前网页内的覆盖页面，进入成品展示、拼搭说明书或候选方案比较。成品页支持零件统计、逐项彩色缩略图，以及只包含清单的图文 PDF 导出。
- 拼搭说明书使用队友 `instructions` 分支的原生规划和渲染代码：左侧显示步骤图，右侧显示本步零件，支持翻步和 PDF 下载。已有说明书直接读取；没有时自动排队生成，图文完成即可打开，静力分析继续运行。
- 每个模型目录用 `ui_current_state.json` 保存当前分支、卡片选择和阶段进度。刷新、重启或切换模型后恢复已采用版本；记录失效时显示错误，不静默退回初版。输出目录旁的「载入结果」只读取已有状态，不启动流水线。
- 六视图编辑固定使用本次几何最初生成的蒙版，只合入主体内部颜色；背景、轮廓边缘、Alpha、尺寸和布局由代码保护，AI 生成、上传和采用候选均执行校验。内部颜色和纹理仍需审阅。

当前主流水线 UI 一次运行一个任务，阶段助手也一次只执行一个后台操作。推荐宽度是在 8–128 Stud 范围内按体素化质量选择的参考值，不等于积木稳定性认证。单图看不到的背面细节由模型推测，少量素材的良好结果不能代表所有图片都能同样成功。阶段助手的 3D 几何与朝向编辑尚未接入；LEGO 阶段也尚不能按自然语言精确修改局部颜色或零件结构。

3D 预览使用仓库内置的 Three.js 文件，无需访问外部 CDN；浏览器需支持 WebGL。`git clone` 后不会自动获得 LDraw 零件库。LEGO MPD 网页预览需要将完整零件库放在项目根目录的 `LDrawLibrary/ldraw/`，其中应有 `parts/`、`p/` 和 `LDConfig.ldr`。仅运行 Legolization 的 `parts sync` **不会自动放到这个路径**；按 [部署说明](docs/SETUP.md) 再复制或手工解压到位。缺库时普通 MPD 构建及下载链接仍可使用，但网页不会显示 LEGO 旋转预览。

## 开始使用

### 本机 ArUco / LDraw 预览

ArUco 页面已经合并进 `pipeline_ui.py`，与图片、3D 文件流程共用顶部标签、米白/黄色配色、左右卡片和任务状态。在主页面点击 **ArUco 预览**，或运行：

```powershell
.\start_aruco_ui.ps1
# 已运行工作台时直接打开： http://127.0.0.1:7865/?mode=ar
```

选择 `chicken.ldr` / `jackjack失败版.ldr` 示例，或上传 LDR / MPD。启动 AR 后右侧显示实时画面，点击「放大」可查看大画面。网页使用所选来源的 0 号设备，可设标记 ID、黑色方形边长和模型显示宽度，尺寸单位为厘米。食指控制区用四个箭头显示当前指向和旋转动作。刷新可恢复当前模型和相机状态。

底层 LDraw 读取与 AR 算法已包含在 `aruco_lego/`，依赖使用独立 `.venv` 和本机已有零件库；安装和配置见 [3D / ArUco 部署](docs/SETUP_3D_AR.md)。已有相邻 `LEGOLIZER` 布局继续兼容。不在网页服务环境混装 OpenCV，也不自动下载零件库。不同部署路径可在 `config.local.json` 或环境变量中设置 `ARUCO_ROOT`、`ARUCO_PYTHON`、`ARUCO_STUDIO_COLORS`。最后一项为 Studio 的 `StudioColorDefinition.txt`，仅用于补充官方库没有的颜色；Windows 默认从 Studio 开始菜单快捷方式查找。

上传文件分别保存到 `ui_uploads/aruco/` 的独立目录，不覆盖源文件；生成的 GLB、源文件哈希、模型信息与每次相机日志位于 `runs/aruco/`。相机画面通过本机 HTTP 服务显示，首次成功叠加另存 `first_ar_frame.png`，不会上传至外部服务。项目外的模型通过选择文件导入；含外部子模型引用时应导出为自包含 MPD，否则缺失引用会明确报错。

默认字典为 `DICT_4X4_50`、ID 0、码边长 6 cm、显示宽度 9 cm。A4 默认打印不等于黑边长 6 cm；请测量实际黑色方形，白边不计入。Gemini 优先使用当前彩色流的工厂内参，不能获得匹配内参时标明估计值；显示预览不等于真实比例、精确标定或现实深度遮挡。

已接入 Gemini 2 与人体/手部骨架、食指指向控制。网页默认选择 Gemini SDK 彩色流，ArUco、33 点人体、双手 21 点跟踪和手势共用同一帧。食指向左顺时针、向右逆时针（从模型上方看），向上指绕模型中心向后翻、向下指向前翻。2026-11-24 改为保持约 0.35 秒后持续旋转，收指、跟踪丢失或两手方向冲突时停止，换向重新确认；默认 60°/秒，网页可调 5–180°/秒。可关闭手势/骨架或恢复显示朝向，无需挥动或双肩入镜。网页模型同步朝向，源模型不改变。

本机使用用户 Lab2 的 Orbbec SDK 1.8.3，不更换固件；支持 `ORBBEC_SDK_DIR` 和 `GEMINI_LAB2_ROOT` 本机配置。独立 AR 环境已新增 MediaPipe 0.10.21，详见 [Gemini/手势说明](aruco_lego/README.md)。2026-11-24 Gemini 彩色实帧、打印码小鸡叠加及四方向食指转动已实机通过，用户确认正常；该次为单次转动版本。持续转动版本另通过 21 项 AR 和 5 项 UI 回归。本设备当前使用估计内参，精确标定和真实比例尚未验收。

2026-11-01 验证：两个真实 LDraw 模型的网页 WebGL、原生文件选择、Studio 颜色、参数校验、相机实帧显示、停止、刷新、三个标签切换和 390 px 布局均通过。脚本为根项目 `examples/aruco_ui_smoke.mjs`；证据在根项目 `artifacts/aruco_ui_1793524174082/`。此次网页验收验证相机画面和启停；打印码小鸡叠加的实机结果见相邻 `aruco_lego/README.md`。

Linux / A800 部署与现有环境复用见 [Linux 部署说明](docs/SETUP_LINUX.md)，使用 `bash pipeline_ui.sh --port 7865` 启动。下面是原有 Windows 方式。

1. 按 [部署说明](docs/SETUP.md) 准备 Windows 本机和 Linux GPU 服务器。
2. 将 `config.example.json` 复制为 `config.local.json`，填写自己的 SSH 地址、密钥路径和远端目录。阶段助手按 [配置说明](ASSISTANT_UI.md) 另行启用。
3. 双击 `pipeline_ui.bat`，打开 `http://127.0.0.1:7865/`。
4. 上传图片，逐阶段检查产物后勾选验收项继续。相同输出目录会复用已有结果；一般不要勾选强制重跑。

界面只监听本机。要分享结果，发送生成的 GLB 或 MPD；要讨论代码，使用 GitHub Issues、分支或 Pull Requests。

命令行也可使用：

```powershell
.\pipeline_2d_to_lego.bat C:\images\object.png
.\pipeline_2d_to_lego.bat C:\images\object.png --accept-preprocess --accept-geometry --accept-unitex
.\pipeline_2d_to_lego.bat C:\images\object.png --accept-preprocess --accept-geometry --accept-unitex --build-lego --target-studs 16
```

首次命令会停在验收点。没有显式传入 `--build-lego` 时不会构建积木。

## 代码导航

| 文件 / 目录 | 用途 |
| --- | --- |
| `pipeline_2d_to_lego.py` | 全流程编排、本机 / SSH 着色接入、朝向校正、颜色转换 |
| `pipeline_ui.sh` / `project_config.py` | Linux 启动、跨平台环境路径与任务进程组管理 |
| `pipeline_ui.py` | 本地网页 UI、任务状态、产物列表、停止和警告 |
| `ui_aruco.py` / `aruco_worker.py` / `web_assets/aruco-panel.*` | 合并的 LDraw 模型选择、几何预览、独立 AR 相机任务与网页画面 |
| `ui_assistant.py` / `ui_agent_jobs.py` / `ui_revisions.py` | 阶段助手、后台操作、候选版本与分支状态 |
| `ui_run_state.py` | 每个模型目录的当前分支、卡片与进度持久化 |
| `ui_six_view.py` | 六视图原始蒙版冻结与像素保护 |
| `ui_lego_details.py` / `ui_parts_pdf.py` | LEGO 详情、原生零件统计与图文清单 PDF |
| `ui_instructions.py` / `instructions_workbench/` | 说明书任务、独立原生运行环境和逐步零件数据 |
| `web_assets/` | 卡片、覆盖页面、3D 预览、说明书阅读与缩略图 |
| `lego_colour_coherence.py` | 转入 Legolization 前，减轻顶点调色板映射产生的局部杂色；不修改 MPD |
| `run_hunyuan_shape_trial.py` | Hunyuan3D-2mini shape-only 推理 |
| `clean_shape_trial.py` / `shape_component_cleanup.py` | 保留原网格并清理极小独立碎片 |
| `shape_qa.py` | 几何与输入轮廓的检查工具 |
| `segmentation_lab/` | 主流程抠图脚本与分割、修边试验 |
| `unitex_tools/run_unitex_external.py` | UniTEX 分阶段接入、FLUX 量化、Open3D ray backend |
| `lego_scale_recommendation.py` | 调用 Legolization 原生尺寸推荐器 |
| `lego_preprocess.py` / `lego_refinement.py` | 旧路线及可选精修试验，默认主流程不启用所有功能 |
| `test_*.py` | 不需要 GPU 或 SSH 的本地测试 |
| `upstream.lock.json` | 实际使用过的上游源码版本 |

SF3D、Paint3D、Hunyuan 原生着色等脚本保留作历史研究材料，不是当前默认主流程。部分历史工具仍保留示例路径，使用前需按自己的目录调整。抠图后的像素修边曾使 3D 几何变差，因此目前默认不启用，详见 [架构说明](docs/ARCHITECTURE.md) 与 [阶段助手说明](ASSISTANT_UI.md)。

## 测试与协作

只阅读和修改编排代码不需要下载大模型。可以用 Python 3.11 的轻量环境运行测试：

```powershell
python -m venv .venv-review
.\.venv-review\Scripts\python.exe -m pip install -r requirements-review.txt
.\.venv-review\Scripts\python.exe -m unittest discover -p "test_*.py"
```

请把环境地址放在 `config.local.json` 或环境变量里，避免提交私人配置。GitHub Actions 会运行轻量测试；它不验证 GPU 推理、SSH 和真实积木求解。建议每个功能单独建分支，记录输入类型、参数、运行阶段和问题现象。

## 上游来源

- [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2)，几何权重为 [Hunyuan3D-2mini](https://huggingface.co/tencent/Hunyuan3D-2mini)。
- [UniTEX](https://github.com/YixunLiang/UniTEX)，相关权重为 [lyxun/UniTEX](https://huggingface.co/lyxun/UniTEX) 和 [FLUX.1-dev](https://huggingface.co/black-forest-labs/FLUX.1-dev)。
- [Legolization](https://github.com/hbmartin/legolization)。
- [SAM 2](https://github.com/facebookresearch/sam2) 与 [Florence-2-large-ft](https://huggingface.co/microsoft/Florence-2-large-ft)。

接入脚本在上游仓库外运行，部分适配通过运行时替换实现，不修改上游磁盘源码。主流水线的上游仓库和权重按各自项目条款获取；说明书使用的 Legolization 0.6.0 快照和中文字体随仓库保留相应许可。本仓库未给整条流水线授予统一许可，见 [来源与许可说明](THIRD_PARTY.md)。
## 服务器上的 3D 模型编辑

可从输入区加载队友已有产物，直接查看中间图片、3D 模型和 LEGO 结果。点模型卡片上的“编辑这个模型”，在右侧助手输入文字后由 Prox-E 生成修改版；修改版与原版在同一卡片比较并选择。采用修改版后，LEGO 步骤读取该候选的 PLY。部署与配置见 [服务器 3D 编辑说明](docs/SERVER_3D_EDITOR.md)。
