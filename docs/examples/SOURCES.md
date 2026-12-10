# 公开示例的数据来源

| 数据 | 来源与适用条款 |
| --- | --- |
| Bunny STL | Stanford University Computer Graphics Laboratory，Greg Turk 与 Marc Levoy 的 Stanford Bunny 扫描重建。仓库中的 STL 是该几何的格式转换，保留原单位与朝向。Stanford 允许研究使用及免费再分发，商业用途需另获许可。 [Stanford 3D Scanning Repository](https://graphics.stanford.edu/data/3Dscanrep/) |
| Rhino PLY、Tiko 10,000/50,000 点 PLY | Yuchen Zhou 等人的 Point-SAM 仓库 `demo/static/models/`，核对版本 `25f4fd9675479f3c951e830771595855ff7ed466` 的三个 Git blob 与本机文件一致。保留原始输入和 MIT 许可。 [上游示例](https://github.com/zyc00/Point-SAM/tree/25f4fd9675479f3c951e830771595855ff7ed466/demo/static/models) · [原版 MIT 许可](POINT-SAM-LICENSE.txt) |
| 合成方块、合成球、双球场景和掩码 | 本项目测试中由程序生成。掩码按原始 PLY 顶点顺序存储，NPZ 中保存 `scene_sha256` 供提取入口校验。 |
| JackJack | 项目 `jackjack_dense` 场景的 OpenMask3D 查询结果，保存实例 45 的彩色点云、网格及 64 studs LEGO 布局随网页示例提供。角色出处见 [Pixar 官方页面](https://www.pixar.com/the-incredibles)。 |
| LDraw/MPD 与缩略图 | 砖块布局由 legolization 导出，模型原有许可头保留。预览图使用 The LDraw Parts Library，图中部分零件网格经简化。 [legolization](https://github.com/hbmartin/legolization) · [LDraw 法律信息](https://www.ldraw.org/docs-main/licenses/legal-info.html) |

[运行数据](results.json)记录实际参数、状态、模型 SHA-256 和发布文件的完整性摘要。`run_record` 是从项目根目录起算的本机原始运行记录相对路径。
