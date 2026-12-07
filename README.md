# 2D_3D_Lego

面向个性化 LEGO 创作与拼搭的三维视觉系统，支持从物体照片、三维网格、点云、场景扫描和建筑参考图生成数字积木模型，并提供模型编辑、拼搭说明书、结构分析和 AR 预览。

[公开示例](docs/examples/README.md) · [场景分割示例](docs/examples/scenes.md) · [Linux 部署](docs/SETUP_LINUX.md) · [Windows 部署](docs/SETUP.md)

## 1 项目背景

自主设计积木模型需要同时处理物体形状、表面颜色、零件布局和拼搭顺序。本项目通过三维重建、场景理解与参数化生成，将日常获得的视觉素材转换为标准 LDraw 积木表示，使用户能在网页中检查中间结果、调整设计，并导出用于预览和拼搭的文件。

## 2 系统概览

系统按输入、模型处理、积木生成、交互与拼搭四层组织。不同输入经过相应处理后，进入通用网格乐高化或建筑参数化生成路径。阶段 Agent 支持用户在处理中修改候选并选择采用版本。

| 层次 | 处理内容 | 主要产物 |
| --- | --- | --- |
| 多源数据输入 | 物体图片、STL/PLY、三维场景、建筑照片 | 前景图、网格、点云或建筑设计参数 |
| 三维模型处理 | 几何生成、纹理生成、点云重建、场景目标提取、朝向与颜色处理 | 彩色 GLB、规范化 PLY |
| LEGO 模型生成 | 网格体素化与积木布局，或建筑结构规则铺排 | LDraw MPD/LDR、零件清单 |
| 交互与拼搭 | 模型预览、候选编辑、说明书、结构分析、AR 和手势控制 | 步骤图、PDF/HTML、分析报告、实时画面 |

单图路线依次完成主体提取、Hunyuan3D-2mini 几何生成、UniTEX 六视图与 LTM 贴图、朝向校正、LEGO 色板映射和 Legolization 构建。建筑路线由视觉 Agent 编写结构参数，再用真实 LDraw 零件搭建。

## 3 功能与示例

网页顶部提供五种入口，生成的积木模型共用成品详情、零件清单和拼搭指南。

| 网页入口 | 用户操作与输出 | 示例或说明 |
| --- | --- | --- |
| 图片建模 | 上传物体照片，逐阶段检查前景、几何和六视图，生成彩色模型及 MPD | [图片流水线](PIPELINE_HUNYUAN_UNITEX.md) |
| 3D 文件 | 上传 STL 或 PLY，清理网格或重建点云表面，再转换积木 | [输入与结果示例](docs/examples/README.md) |
| 场景分割 | 在扫描场景中用文本查找目标，预览实例后将彩色点云转为积木 | [场景示例](docs/examples/scenes.md) |
| ArUco 预览 | 选择 LDR/MPD，用相机识别标记并叠加模型，以食指方向控制旋转 | [AR 与手势](aruco_lego/README.md) |
| 参数化建筑 | 上传建筑参考图，调用视觉 API 生成设计参数，预览并下载 MPD、GLB 和 BOM | [建筑生成配置](parametric_web/README.md) |

模型卡片可打开成品详情、拼搭说明书及稳定性分析。阶段助手提供输入图和六视图编辑、LEGO 操作调用，以及通过 Prox-E 生成三维编辑候选。编辑结果由用户选择后进入后续流程。[阶段助手说明](ASSISTANT_UI.md) · [三维模型编辑部署](docs/SERVER_3D_EDITOR.md)

## 4 技术实现与代码组织

目录对应以下八个技术模块。工作台的公共编排和网页状态管理集中在 `workbench/`，已有独立子系统按各自职责保留包结构。

### 4.1 单图三维模型生成

透明底输入经过有效性检查后直接复用，普通背景图用 Florence-2 定位主体、SAM 2 生成候选掩膜。Hunyuan3D-2mini 生成无色网格，UniTEX 分阶段生成六视图并完成 LTM 贴图。几何清理和轮廓检查供用户判断重建质量。

代码位于 [workbench/image_generation/](workbench/image_generation/)、[segmentation_lab/](segmentation_lab/) 和 [unitex_tools/](unitex_tools/)。

### 4.2 三维几何处理与颜色映射

利用主要表面方向、候选旋转、底部支撑和输入视角校正模型姿态并落地。纹理采样为顶点色后，映射到 LDraw 调色板，并通过局部颜色连贯处理减轻碎色。

代码位于 [workbench/geometry/](workbench/geometry/) 和 [src/legolizer/processing3d/](src/legolizer/processing3d/)。

### 4.3 多源三维数据处理

STL 经网格清理后进入积木转换。PLY 点云估计法线并进行表面重建，彩色输入继续传递颜色。三维场景通过 OpenMask3D 实例分割和 CLIP 文本匹配提取目标，再接入单物体处理流程。

工作台接入代码位于 [workbench/model_inputs/](workbench/model_inputs/)，几何与点云算法位于 [src/legolizer/processing3d/](src/legolizer/processing3d/)，场景推理入口位于 [segmentation_lab/openmask3d_worker.py](segmentation_lab/openmask3d_worker.py)。

### 4.4 三维模型乐高化

将规范化模型按目标 Stud 尺寸体素化，再交给 Legolization 生成积木布局。工作台保存独立尺寸的结果，可调用原生尺寸推荐、渲染和结构分析。普通构建与后续 Bundle 分别执行。

接入代码位于 [workbench/lego/](workbench/lego/) 和 [src/legolizer/integrations/](src/legolizer/integrations/)，流水线调度位于 [workbench/pipeline/](workbench/pipeline/)。

### 4.5 参数化建筑生成

视觉 Agent 从当前照片提取体块、屋顶、门窗、前廊和材质，编写比例设计。代码将相对尺寸转换为积木网格，校验构件边界并铺排标准零件。照片与积木预览可进入视觉审校，最终以同一组零件位姿导出 MPD、GLB 和 BOM。

代码与配置说明位于 [parametric_web/](parametric_web/)。

### 4.6 拼搭说明书与结构稳定性分析

说明书保留已有 STEP 和子组件边界，对大步骤拆分，无 STEP 时建立自下而上的初始顺序。LeoCAD 渲染步骤图，程序统计各步零件并导出 PDF/HTML。结构分析调用 Legolization 的刚体平衡模型与 HiGHS，分别记录求解状态和稳定性结果。

网页接入位于 [workbench/instructions/](workbench/instructions/)，规划、渲染和分析位于 [instructions_workbench/](instructions_workbench/)。其 `vendor/` 保存固定版本的上游源码与许可。

### 4.7 AR 预览与手势交互

OpenCV 检测 ArUco 标记，并结合标记尺寸和相机参数估计姿态。PyRender 将真实积木几何叠加到相机画面。MediaPipe 跟踪手部关键点，经持续时间与帧数确认后按食指方向旋转显示模型，支持 Orbbec Gemini 2 彩色流。

网页任务位于 [workbench/interaction/](workbench/interaction/)，相机、LDraw 几何与交互实现位于 [aruco_lego/](aruco_lego/)。

### 4.8 多阶段创作 Agent

根据阶段提供上下文和可用工具，检查模型请求的参数后调度图像编辑或 LEGO 操作。输入图和六视图候选保存到独立分支，六视图编辑使用原始蒙版保护布局与边缘。Prox-E 接入管理三维编辑会话及候选。

代码位于 [workbench/agents/](workbench/agents/)，版本与像素保护位于 [workbench/web/](workbench/web/)。

### 目录导航

| 目录 | 职责 |
| --- | --- |
| `workbench/image_generation/`、`workbench/geometry/` | 单图生成、几何检查与颜色处理 |
| `workbench/model_inputs/`、`workbench/lego/` | 多源输入接入与积木构建 |
| `workbench/instructions/`、`workbench/interaction/` | 拼搭产物、结构分析接入与 AR 任务 |
| `workbench/agents/` | 阶段助手、图像与三维编辑 |
| `workbench/pipeline/` | 全流程编排、阶段控制与后台 worker |
| `workbench/web/`、`workbench/common/` | 网页服务、版本状态、配置与历史结果索引 |
| `src/legolizer/` | 三维输入处理、体素化、CLI 和后端接入 |
| `parametric_web/`、`aruco_lego/`、`instructions_workbench/` | 建筑、AR 和说明书子系统 |
| `segmentation_lab/`、`unitex_tools/` | 主体分割及 UniTEX 接入工具 |
| `experiments/` | Paint3D、原生 Hunyuan Paint、旧预处理等历史试验 |
| `tests/workbench/`、`tests/` | 工作台回归与三维处理测试 |
| `scripts/`、`web_assets/`、`docs/` | 部署检查工具、网页资源和详细文档 |

根目录的 `pipeline_ui.py` 和 `pipeline_2d_to_lego.py` 是兼容启动器，业务实现已归入 `workbench/`。模型权重、虚拟环境、LDraw 零件库、用户图片和私人配置由部署环境提供。

## 5 安装与使用

### 5.1 运行环境

完整图片生成路线需要 NVIDIA GPU 及匹配的模型运行环境。项目支持 Linux GPU 服务器运行，也支持 Windows 本机配合远端 UniTEX。AR 与手势使用独立相机环境，说明书使用独立 Python 3.12 环境和 LeoCAD。各模块按对应部署文档安装依赖。

| 部署内容 | 文档 |
| --- | --- |
| Linux GPU 服务与本地执行 | [Linux 部署](docs/SETUP_LINUX.md) |
| Windows 与远端模型环境 | [安装配置](docs/SETUP.md) |
| STL/PLY、场景与 AR | [3D / AR 部署](docs/SETUP_3D_AR.md) · [场景分割](docs/OPENMASK3D.md) |
| 参数化建筑视觉 API | [建筑配置](parametric_web/README.md) |
| 拼搭说明书与分析 | [说明书安装](instructions_workbench/README.md) |

### 5.2 启动工作台

```sh
git clone https://github.com/Chairandor/2D_3D_Lego.git
cd 2D_3D_Lego
```

按部署文档准备环境，将 `config.example.json` 复制为 `config.local.json`，填写实际路径与服务地址。Linux 启动命令如下，Windows 可双击 `pipeline_ui.bat`。

完整工作台从克隆的源码目录启动，以读取网页资源、建筑、AR 和说明书子系统。Python 安装包提供 `legolizer` 核心及工作台 Python 模块；模型环境和运行资源按对应部署文档配置。

```sh
bash pipeline_ui.sh --port 7865
```

浏览器访问 `http://127.0.0.1:7865/`。图片、3D 文件、场景、AR 和建筑在顶部切换。上传后逐阶段检查结果，候选经采用后进入后续处理。每个主运行目录记录当前版本与选择，支持刷新和载入已有结果。

LEGO 网页预览及建筑导出使用完整 LDraw 库。将含 `LDConfig.ldr`、`parts/` 和 `p/` 的库放在 `LDrawLibrary/ldraw/`，或按模块配置已有库路径。依赖、模型权重和外部程序的获取步骤见对应安装文档。

### 5.3 测试与维护

轻量测试环境使用 Python 3.11，在仓库根目录运行。

```sh
python -m pip install -r requirements-review.txt
python scripts/run_review_tests.py
```

测试覆盖编排、参数与任务状态，GPU 推理、远端服务、相机实帧和实搭效果需要对应环境验收。密码和 API 密钥保存在忽略的本机配置或环境变量中。

## 6 实际边界

单张照片不可见的背面与进深由模型推断，复杂屋顶和细节仍可能偏差。建筑页面会显示最终视觉审校意见。数字模型、尺寸推荐或说明书生成成功均不能代替实体连接与承重检查。

主图片流程和阶段助手各自按单任务执行。六视图的像素保护约束背景、轮廓与布局，主体内部纹理仍需用户检查。AR 预览的真实比例依赖标记尺寸与相机内参，现实深度遮挡另需相应实现。历史试验保存在 `experiments/`，可按其配置进行比较。

## 7 项目来源与参考

本项目负责多源输入处理、工作台编排、模型与候选管理，以及建筑、AR、说明书和 Agent 接入。代码版本与作者记录可在仓库提交历史中查看。说明书工程的来源、第三方快照和字体许可保存在项目中。[来源与许可说明](THIRD_PARTY.md)

- [Hunyuan3D-2](https://github.com/Tencent-Hunyuan/Hunyuan3D-2) 与 [Hunyuan3D-2mini](https://huggingface.co/tencent/Hunyuan3D-2mini)
- [UniTEX](https://github.com/YixunLiang/UniTEX) 与 [FLUX.1-dev](https://huggingface.co/black-forest-labs/FLUX.1-dev)
- [Legolization](https://github.com/hbmartin/legolization) 与 [LDraw](https://www.ldraw.org/)
- [SAM 2](https://github.com/facebookresearch/sam2) 与 [Florence-2-large-ft](https://huggingface.co/microsoft/Florence-2-large-ft)

详细技术报告按项目背景、系统概览、功能展示和八个实现模块展开，本文保留相同层次并给出对应源码入口。[飞书项目报告](https://my.feishu.cn/wiki/ZGaAwc5seiEvPzkVI6kcAaGXnkc)
