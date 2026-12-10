# 场景分割 → LEGO 公开示例

[返回 3D 示例](README.md) · [运行数据与文件校验](results.json) · [数据来源和许可](SOURCES.md)

## 双球场景

![从双色双球场景中提取实例 1，再生成 6 studs LEGO 布局](assets/scene-workflow.png)

项目生成了两个合成球及其点级掩码。通过现有实例提取入口选中编号 1，导出 1,000 个彩色点，再做 Poisson 重建、UV 烘焙和 LEGO 求解。6 studs 结果为 56 件。布局、静力和装配审计通过，说明书部分完成。该场景用已知掩码验证提取和转换链路。

[完整场景 PLY](assets/two-spheres.ply) · [掩码 NPZ](assets/two-spheres-masks.npz) · [提取的实例 PLY](assets/two-spheres-instance-1.ply) · [拼搭步骤 MPD](assets/two-spheres-6.mpd)

同一页面的「导入目标彩色 PLY」路径也完成过真实求解。直接导入同一实例的 PLY 后，另一轮 6 studs 求解生成了 53 件，布局、静力和装配审计通过，说明书部分完成。 [预览](assets/scene-direct-6.png) · [MPD](assets/scene-direct-6.mpd)

在已配置三维环境的仓库根目录，可对下载的场景和掩码重复提取。实例编号从 0 开始。

```powershell
python -m legolizer.processing3d.openmask_instances docs/examples/assets/two-spheres.ply docs/examples/assets/two-spheres-masks.npz --instance 1 --point 1200 --output instance-1.ply
```

把导出的 `instance-1.ply` 导入「场景分割 → LEGO」，将宽度设为 6 后即可求解。历史结果的求解参数见[运行数据](results.json)。

## JackJack

在 `jackjack_dense` 场景中用 `a baby doll` 查询，选择 OpenMask3D 实例 45，导出了 51,596 个彩色点。工作台现在随源码提供该实例及 64 studs 结果，在「场景分割 → LEGO」点击「载入 JackJack 示例」即可预览。

[实例 PLY](../../examples/three_d/jackjack64/input.ply) · [处理后 Mesh](../../examples/three_d/jackjack64/mesh.glb) · [LEGO 预览 GLB](../../examples/three_d/jackjack64/lego.glb) · [原始 LDraw 布局](../../examples/three_d/jackjack64/model.ldr) · [示例参数与文件校验](../../examples/three_d/jackjack64/example.json)

| 版本 | 件数 | 布局 / 静力 | 说明书 / 装配审计 |
| --- | --- | --- | --- |
| 4 studs | 45 | 通过 / 通过 | 部分完成 / 通过 |
| 8 studs | 160 | 未通过 / 未通过 | 已生成 / 未通过 |
| 64 studs | 24,219 | 未通过 / 未运行 | 未运行 / 未运行 |

Redwood 场景实例 24 已经提取并进入彩色体素流程，现存 8、12、64 studs 记录未得到可发布砖布局。远程查询与本机导入的接口见 [场景接入文档](../OPENMASK3D.md)。
