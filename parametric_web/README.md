# 从建筑照片搭建 LEGO 模型

在 qyx 工作台打开「参数化建筑」，选择单张 JPG、PNG 或 WebP 照片（最大 8 MiB、2400 万像素），点击「从照片生成」。网页显示本次任务对应的文件名、识图结果和模型预览。点击「下载 MPD」可在 BrickLink Studio 中打开积木模型，也可下载 GLB、建筑参数 JSON 和零件清单 CSV。只想检查零件库和模型导出时，可直接运行随包的住宅或图书馆参数示例。

## 安装与启动

在仓库根目录使用工作台的 Python 3.10 或更新版本安装依赖。

```sh
python -m pip install -r parametric_web/requirements.txt
```

准备完整的 LDraw 零件库，并将包含 `LDConfig.ldr`、`parts/` 和 `p/` 的目录放在仓库的 `LDrawLibrary/ldraw/`，或通过 `LDRAW_LIBRARY` 指向现有零件库。参数化模式使用零件几何导出预览和 GLB。零件库的获取方式见[项目部署说明](../docs/SETUP.md)。

将 `parametric_web/.env.example` 复制为 `parametric_web/.env`。配置支持图片输入和 JSON 输出的 Chat Completions 兼容端点。以下是百炼北京地域的配置示例，密钥填入本机配置文件。同名进程环境变量优先。

```dotenv
PARAMETRIC_VISION_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
PARAMETRIC_VISION_MODEL=qwen3.8-flash
PARAMETRIC_VISION_API_KEY=
PARAMETRIC_VISION_ENABLE_THINKING=false
PARAMETRIC_VISION_TIMEOUT=150
```

其他服务可替换地址、模型和密钥，并移除该服务不支持的思考模式选项。程序会把提交的照片发给配置的视觉端点，常规建筑的审校请求还会发送当前方案的积木预览。示例生成只在本机运行。

```sh
python scripts/launchers/pipeline_ui.py --mode architecture
```

主工作台默认位于 `http://127.0.0.1:7865/?mode=architecture`。也可运行 `python -m parametric_web.server --port 7876` 在指定端口启动集成工作台。对于其他部署位置，可使用独立启动器的 `--env-file`、`--jobs-dir` 和 `--demo-root`。指定工作台目录时，请使用包含本版导航的代码。

## 从照片到积木

1. 视觉 Agent 在 `vision.py` 中读取当前照片，记录可见体块、屋顶、视角、层数、前廊和材质。若能从浅色或透明背景中分离单个主体，`silhouette.py` 还会测量投影宽高比和轮廓线。可下载 `observations.json` 核对。
2. 常规建筑使用 `blocks` 模型族。Agent 将照片写成 `photo-design.json`，以相对尺度描述平面范围、前后错落、檐高、屋顶朝向、门窗和前廊。`photo_plan.py` 将这些比例换算成整粒积木与薄板高度，检查屋顶窗与坡面接触、入口与台阶位置及零件规格。对于两侧斜格栅围合中央中庭的建筑，Agent 可直接编写 `louver_atrium` 的宽高、开口和格栅参数。
3. 常规建筑先根据候选参数搭建并渲染。Agent 对照原照和渲染结果，最多修正两轮设计。最终外形仍有明显偏差时，网页会显示「预览仍有差异」和具体理由。比对记录保存为 `visual-review.json`。
4. `builder.py` 用最终的 `parameters.json` 生成 LDraw 零件位姿；MPD、GLB 和 BOM 使用同一份零件记录。网页用图片线的 LEGO 查看器加载 MPD，可自动旋转、拖动和滚轮缩放。无法显示三维预览时可查看正面投影。单张照片无法确定的背面和进深由 Agent 估计，数字模型的连接与承重仍需实搭验证。

## 任务与接口

任务默认在仓库的 `.runtime/architecture-jobs/<任务编号>/` 中保存上传原图、状态和产物。可通过 `PARAMETRIC_JOBS_DIR` 更改目录。选新照片会清空旧预览。失败任务可以从网页重试，服务核对原图指纹、分配新编号，并在有原识图和设计记录时从该记录继续。返回的文件链接属于对应任务。

| HTTP 接口 | 用途 |
| --- | --- |
| GET /api/architecture/config | 查询视觉端点是否已配置 |
| POST /api/architecture/jobs | JSON 包含文件名 `name` 和不带前缀的 base64 图片 `data`，或单独传 `example` 为 `house` 或 `library`；返回 HTTP 202 和任务 ID |
| GET /api/architecture/jobs/{id} | 查询排队、识图、编参、审校、搭建或终态及已发布下载链接 |
| POST /api/architecture/jobs/{id}/retry | 从同源页面发送空 JSON 对象以重试失败照片任务；返回新任务 ID 和 `parent_job` |
| GET /api/architecture/jobs/{id}/files/{filename} | 下载此任务发布的模型、参数、预览或校验记录 |

已有建筑参数时，下面的命令可以直接在本地重新搭建。输出目录需为新目录或空目录。

```sh
python -m parametric_web.builder --spec parametric_web/examples/house.json --out build/house
```

在仓库根目录运行回归测试即可检查设计编译、真实零件导出和网页上传/下载。测试使用合成图片与临时回环视觉服务，完整构建测试需要本机 LDraw 零件库。

```sh
python -m unittest discover -s parametric_web -t .
```
