# 3D → LEGO 公开示例

这里收录了 STL、无色点云、彩色点云以及场景实例的实际求解结果。图片直接在 GitHub 显示，能公开分发的输入和 LDraw 输出可下载。 [场景分割示例](scenes.md) · [运行数据与文件校验](results.json) · [数据来源和许可](SOURCES.md)

| Bunny · STL | Rhino · 无色 PLY | Tiko · 彩色 PLY |
| --- | --- | --- |
| ![Bunny 12 studs 的实际砖块布局](assets/bunny-12.png) | ![Rhino 12 studs 的实际砖块布局](assets/rhino-12.png) | ![Tiko 64 studs 的彩色布局试跑](assets/tiko-64-color.png) |
| 12 studs · 122 件 · 布局和静力通过 | 12 studs · 40 件 · 布局和静力通过 | 64 studs · 9,357 件 · 静力求解超时 |

## 文件转换

`布局`对应求解器的 `buildable`，`静力`对应其 `stable`。说明书的生成状态和装配审计单独列出。稳定性结论来自软件检查，当前没有对这些模型做实物验收。

| 示例 | 宽度 · 件数 | 布局 / 静力 | 说明书 / 装配审计 | 模型 |
| --- | --- | --- | --- | --- |
| Bunny · STL | 8 studs · 58 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/bunny-8.mpd) |
| Bunny · STL | 12 studs · 122 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/bunny-12.mpd) |
| Rhino · 无色 PLY | 12 studs · 40 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/rhino-12.mpd) |
| Rhino · 无色 PLY | 16 studs · 68 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/rhino-16.mpd) |
| Tiko · 从重建网格定尺的单色版本 | 10 studs · 111 件 | 通过 / 通过 | 部分完成 / 通过 | [预览](assets/tiko-10.png) · [MPD](assets/tiko-10.mpd) |
| 合成方块 · STL | 4 studs · 9 件 | 通过 / 通过 | 完成 / 通过 | [预览](assets/test-box-4.png) · [MPD](assets/test-box-4.mpd) |
| 合成球 · 无色 PLY | 4 studs · 17 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/test-sphere-plain-4.mpd) |
| 合成球 · 彩色 PLY | 4 studs · 36 件 | 通过 / 通过 | 部分完成 / 通过 | [MPD](assets/test-sphere-color-4.mpd) |

输入下载 · [Bunny STL](assets/bunny.stl) · [Rhino PLY](assets/rhino.ply) · [Tiko 10,000 点](assets/tiko_10000_points.ply) · [Tiko 50,000 点](assets/tiko_50000_points.ply) · [合成方块 STL](assets/test-box.stl) · [合成球 PLY](assets/test-sphere.ply)

## 彩色与大尺寸试跑

| 示例 | 宽度 · 件数 | 实际结果 | 产物 |
| --- | --- | --- | --- |
| Tiko · 彩色 | 12 studs · 169 件 | 已导出模型和步骤，布局、静力及装配审计未通过 | [MPD](assets/tiko-12-color.mpd) |
| Tiko · 彩色 | 64 studs · 9,357 件 | 1 个连通分量、0 个悬空件，静力超时，说明书未运行 | [LDR](assets/tiko-64-color.ldr) · [UV 贴图](assets/tiko-64-atlas.png) |
| Rhino | 64 studs · 4,001 件 | 1 个连通分量、0 个悬空件，静力超时，说明书未运行 | [预览](assets/rhino-64.png) · [LDR](assets/rhino-64.ldr) |
| Bunny | 64 studs · 8,206 件 | 布局有明显断开，未进入静力及说明书 | [LDR](assets/bunny-64.ldr) |
| JackJack · 彩色场景实例 | 64 studs · 24,219 件 | 41 个连通分量、86 个悬空件，未进入静力及说明书 | [场景实例及 4-stud 结果](scenes.md#jackjack) |

LDraw 文件可在支持 MPD/LDR 的查看器中打开。实际零件预览使用 [The LDraw Parts Library](https://www.ldraw.org/docs-main/licenses/legal-info.html)。
