# 时钟表格与时钟结构图双向转换工具产品说明与实现方案

## 1. 背景与目标

当前 `gen_clk` 工具已经支持从 Excel/CSV 时钟表生成可编辑的 draw.io 时钟结构图，并包含较完整的模块布局、时钟路径合并、divider/OCC、中间具名时钟小模块、fanout 主干合并、输入时钟处理等绘图规则。

下一步目标是将它升级为一个本地可运行、带 GUI 界面的时钟结构编辑工具，实现时钟表格和时钟结构图之间的双向转换，并支持实时联动编辑。

核心目标：

- 支持从 Excel/CSV 导入时钟表并生成结构图。
- 支持从结构图反向还原时钟表。
- 支持本地 GUI 编辑，不依赖在线服务。
- 支持表格和结构图实时互相更新。
- 保留当前 `gen_clk` 已沉淀的时钟语义和绘图规则。
- 支持导出 Excel/CSV、draw.io、SVG 等格式。

## 2. 产品定位

该工具定位为芯片时钟结构的本地编辑器和转换器，面向需要维护时钟规格表、时钟树结构图和模块级时钟连接关系的设计、验证、架构工程师。

它不是单纯的画图工具，而是以时钟语义为核心的数据编辑工具。图形只是语义数据的一种可视化呈现。

## 3. 核心设计原则

### 3.1 使用统一中间模型

不要让 Excel 表格和 draw.io 图直接互相硬转换。推荐引入统一工程数据模型 `ClockDesign`，表格和图形都读写该模型。

推荐主工程格式：

```text
.clockproj.json
```

该格式作为唯一可信源，保存完整时钟语义、布局信息和用户手动调整信息。

### 3.2 draw.io 作为导出格式

draw.io 适合交付、人工查看和少量编辑，但不适合作为唯一内部数据源。

推荐定位：

- `.clockproj.json`：主工程格式。
- `.xlsx` / `.csv`：表格导入导出格式。
- `.svg` / Canvas：GUI 预览和交互显示格式。
- `.drawio`：可选导出和兼容格式。

### 3.3 语义优先于视觉

所有模块、pin、net、divider、OCC、中间时钟小模块都应有稳定 ID 和语义字段。图形位置、颜色、路由点属于 layout 信息，不应替代时钟语义。

## 4. 主数据模型

建议定义如下 JSON 结构：

```json
{
  "version": 1,
  "top_module": "PhyTop",
  "clocks": [],
  "modules": [],
  "pins": [],
  "nets": [],
  "signal_nodes": [],
  "layout": {},
  "settings": {}
}
```

### 4.1 clocks

保存原始时钟表字段。

```json
{
  "clk_name": "phy_x2_clk",
  "nod_period": "3200",
  "od_period": "3200",
  "wave": "-div 1 -comb",
  "clock_source": "PhyTop/ClkReset/ClkSwitch/U_OR/OUT",
  "master_source": "PhyTop/ClkReset/PLL0_CLK_OUT",
  "master_clock": "pll_clk0_3200",
  "attribute": "internal",
  "occ": ""
}
```

### 4.2 modules

保存模块层级和模块类型。

```json
{
  "id": "mod.PhyTop.ClkReset.ClkSwitch.U_OR",
  "name": "U_OR",
  "path": "PhyTop/ClkReset/ClkSwitch/U_OR",
  "parent": "mod.PhyTop.ClkReset.ClkSwitch",
  "kind": "logic"
}
```

模块类型建议包括：

- `top`
- `container`
- `leaf`
- `pll`
- `divider`
- `occ`
- `external_source`
- `signal_node`

### 4.3 nets

保存物理连接和时钟语义关系。

```json
{
  "id": "net.pll0_to_clkswitch",
  "source": "pin.PhyTop.ClkReset.pll0.PLL0_CLK.OUT",
  "target": "pin.PhyTop.ClkReset.ClkSwitch.U_OR.IN",
  "clock_names": ["pll_clk0_3200", "pll_clk0_1600"],
  "master_clock": "clk_pll_in",
  "kind": "clock_net"
}
```

### 4.4 signal_nodes

保存中间具名时钟小模块。

```json
{
  "id": "sig.pll_clk0_group",
  "clock_names": ["pll_clk0_3200", "pll_clk0_1600"],
  "source_net": "net.pll0_to_clkswitch",
  "target_module": "mod.PhyTop.ClkReset.ClkSwitch.U_OR"
}
```

### 4.5 layout

保存图形位置和路由。

```json
{
  "nodes": {
    "mod.PhyTop.ClkReset.ClkSwitch.U_OR": {
      "x": 1060,
      "y": 274,
      "width": 190,
      "height": 88
    }
  },
  "edges": {
    "net.pll0_to_clkswitch": {
      "points": [[825, 318], [1037, 318]],
      "color": "#8b5cf6"
    }
  }
}
```

## 5. 功能设计

### 5.1 文件操作

支持：

- 新建工程。
- 打开 `.clockproj.json`。
- 导入 Excel/CSV。
- 导入本工具生成的 draw.io。
- 保存工程。
- 另存为工程。
- 导出 Excel/CSV。
- 导出 draw.io。
- 导出 SVG/PNG。

### 5.2 表格编辑

GUI 左侧提供表格编辑器，字段包括：

- `clk_name`
- `nod_period`
- `od_period`
- `wave`
- `clock_source`
- `master_source`
- `master_clock`
- `attribute`
- `occ`

能力：

- 单元格编辑。
- 行新增、删除、复制。
- 按模块、时钟名、频率过滤。
- 字段校验。
- 自动补全已有模块路径和时钟名。
- 修改后实时更新结构图。

### 5.3 结构图编辑

GUI 右侧提供结构图画布。

能力：

- 模块拖动。
- 中间时钟小模块拖动。
- 连线选中和高亮。
- 时钟名显示和编辑。
- 模块折叠和展开。
- 自动布局。
- 局部重新布局。
- 手动布局锁定。
- 选中图元时在表格中定位对应时钟行。

### 5.4 双向实时联动

表格改动流程：

```text
表格编辑 -> 更新 ClockDesign -> 校验 -> 增量布局/自动布局 -> 刷新图
```

图形改动流程：

```text
图形编辑 -> 更新 ClockDesign.layout 或语义字段 -> 同步表格 -> 校验
```

建议实现 debounce：

```text
用户停止编辑 300ms 后触发刷新
```

避免每次键入都全量重新布局。

### 5.5 校验与告警

校验规则包括：

- `master_clock` 是否存在。
- `clock_source` 是否可解析为模块和 pin。
- 是否存在重复 `clk_name`。
- divider/OCC 是否和 `wave`、`occ` 字段一致。
- 中间时钟小模块是否和表格语义一致。
- 是否存在找不到 load 的输入时钟。
- 是否存在模块重叠。
- 是否存在不同 clock path 的线段重叠。
- 同目标模块左侧多输入点是否在模块边界内竖向堆叠。

GUI 中应显示：

- Error：必须修复，否则不能导出。
- Warning：可导出，但建议检查。
- Info：提示自动推断结果。

## 6. 绘图语义规则

应完整继承当前 `gen_clk` 中的规则。

关键规则包括：

- top module 作为顶层边框。
- 父模块必须包住子模块。
- 时钟流按真实依赖从左到右。
- 相同层级或相同依赖 rank 的模块不能重叠。
- 输入时钟 source 位于 top module 左侧。
- 找不到 load 的输入时钟只短距离伸入 top module。
- 多个完全相同路径的时钟合并为一条路径。
- 多个时钟共享同一走线时，多行显示。
- 不同 clock path 的 net 视觉上保持分离。
- 同源 fanout 的垂直主干保持合并，到目标附近再分支。
- divider 作为独立小模块。
- OCC 放在 divider 后，没有 divider 时放在源输出后。
- 被下游 `master_clock` 引用的具名时钟显示为独立中间时钟小模块。
- 中间时钟小模块参与排版，不贴边、不重叠。
- 中间时钟小模块尽量位于 master source 输出点和 source 输入点中间。
- 同目标模块左侧多个输入点在模块边界内竖向堆叠。

## 7. 技术架构

推荐技术栈：

- 语言：Python
- GUI：PySide6
- 表格处理：openpyxl、csv
- 图形渲染：QGraphicsView 或 Qt WebEngine + SVG/Canvas
- draw.io 读写：xml.etree.ElementTree
- 打包：PyInstaller

### 7.1 模块划分

建议目录结构：

```text
clock_tool/
  core/
    model.py
    normalize.py
    validate.py
    graph_builder.py
    layout.py
  io/
    table_reader.py
    table_writer.py
    drawio_reader.py
    drawio_writer.py
    project_json.py
  render/
    svg_renderer.py
    qt_scene_renderer.py
  gui/
    main_window.py
    table_panel.py
    diagram_panel.py
    property_panel.py
    issue_panel.py
  cli.py
  app.py
```

### 7.2 core/model.py

定义核心数据结构：

- `ClockDesign`
- `ClockRow`
- `Module`
- `Pin`
- `Net`
- `SignalNode`
- `LayoutNode`
- `LayoutEdge`
- `Issue`

### 7.3 io/table_reader.py

负责：

- 读取 CSV。
- 读取 XLSX。
- 规范化表头。
- 转成 `ClockRow`。
- 保留原始字段顺序。

### 7.4 io/drawio_writer.py

负责：

- 从 `ClockDesign` 导出 draw.io。
- 给每个 cell 写入稳定 ID。
- 写入 metadata，支持后续反向解析。

建议在 draw.io cell 中保存 JSON metadata：

```xml
<UserObject label="U_OR" data-clock-id="mod.PhyTop.ClkReset.ClkSwitch.U_OR">
  <mxCell ... />
</UserObject>
```

或者使用自定义属性：

```xml
<mxCell id="..." value="U_OR" clock_kind="module" clock_path="PhyTop/ClkReset/ClkSwitch/U_OR" />
```

### 7.5 io/drawio_reader.py

负责：

- 解析本工具生成的 draw.io。
- 优先读取 metadata。
- metadata 缺失时，再尝试从图元 label 和连线关系推断。

第一阶段只保证本工具导出的 draw.io 可完整反解。

### 7.6 core/layout.py

负责自动布局：

- 按真实时钟依赖计算 rank。
- 计算模块尺寸。
- 计算父模块边框。
- 放置 divider/OCC。
- 放置中间时钟小模块。
- 分配 fanout trunk。
- 分配同目标模块左侧堆叠输入点。
- 生成正交折线路由。

### 7.7 GUI

主界面建议布局：

```text
+-----------------------------------------------------------+
| Toolbar: Open Save Import Export AutoLayout Validate      |
+----------------------+----------------------+-------------+
| Clock Table          | Diagram Canvas       | Properties  |
|                      |                      |             |
+----------------------+----------------------+-------------+
| Issues / Logs                                            |
+-----------------------------------------------------------+
```

核心交互：

- 表格选中行，高亮图中对应 clock/net。
- 图中选中模块，属性栏显示模块路径。
- 图中选中中间时钟小模块，属性栏显示合并的 clock names。
- 图中选中 net，属性栏显示 master/source/clock path。
- 修改表格后实时刷新图。
- 拖动图中模块后保存 layout override。

## 8. CLI 设计

保留命令行能力，方便脚本集成。

示例：

```powershell
python clk_tool.py table-to-project sample_clocks.csv -o sample.clockproj.json
python clk_tool.py project-to-drawio sample.clockproj.json -o clock_tree.drawio
python clk_tool.py table-to-drawio sample_clocks.csv -o clock_tree.drawio --top-module PhyTop
python clk_tool.py drawio-to-table clock_tree.drawio -o sample_clocks.xlsx
python clk_tool.py validate sample.clockproj.json
python clk_gui.py
```

## 9. 实施路线

### 阶段一：脚本重构

目标：不改变现有输出结果，将现有脚本拆成可复用库。

任务：

- 抽取 `ClockRow`、`PhysicalEdge`、布局函数到 core。
- 抽取 CSV/XLSX 读写到 io。
- 抽取 draw.io 输出到 writer。
- 保留现有 CLI 行为。
- 添加单元测试，确保现有 sample 输出不退化。

交付：

- 可复用 Python 包。
- 原命令兼容。

### 阶段二：引入 `.clockproj.json`

目标：建立统一中间格式。

任务：

- 定义 JSON schema。
- 实现 table -> project。
- 实现 project -> table。
- 实现 project -> draw.io。
- 在 project 中保存 layout。

交付：

- `.clockproj.json` 主工程格式。
- CLI 支持 table/project/drawio 转换。

### 阶段三：增强 draw.io metadata

目标：为反向解析做准备。

任务：

- draw.io cell 写入稳定语义 ID。
- 模块、pin、net、signal node 写入 metadata。
- 导出 draw.io 后再读回，验证语义不丢失。

交付：

- 本工具生成的 draw.io 可完整 round-trip。

### 阶段四：draw.io -> project/table

目标：实现结构图反向生成表格。

任务：

- 解析 draw.io metadata。
- 还原 modules、nets、signal_nodes。
- 生成 clocks 表格。
- 对缺失或冲突字段给出 warning。

交付：

- `drawio-to-table` CLI。
- `drawio-to-project` CLI。

### 阶段五：GUI 原型

目标：实现本地可运行界面。

任务：

- PySide6 主窗口。
- 表格编辑器。
- 图形预览。
- 文件导入导出。
- 表格修改后实时刷新图。

交付：

- 可本地运行的 GUI 原型。

### 阶段六：图形交互编辑

目标：支持结构图侧编辑。

任务：

- 模块拖动。
- 小模块拖动。
- 连接线选中。
- 属性面板编辑名称和路径。
- layout override 保存。
- 图形编辑同步表格。

交付：

- 双向实时编辑工具。

### 阶段七：打包与交付

目标：提供可分发版本。

任务：

- PyInstaller 打包。
- 生成 Windows 可执行文件。
- 提供示例工程。
- 编写用户说明。

交付：

- `ClockTool.exe`
- 示例 `.clockproj.json`
- 用户手册。

## 10. 风险与应对

### 10.1 draw.io 反向解析不稳定

风险：用户手工改 draw.io 后，语义可能丢失。

应对：

- 只承诺完整支持本工具生成且保留 metadata 的 draw.io。
- metadata 缺失时进入 best effort 模式。
- GUI 中提示不可恢复字段。

### 10.2 自动布局和手动布局冲突

风险：用户手动拖动后，再自动刷新可能覆盖布局。

应对：

- 引入 layout override。
- 用户拖动过的节点标记为 locked。
- 自动布局只调整未锁定节点。

### 10.3 表格字段不足以还原图

风险：表格中没有显式模块、pin、连接点等信息。

应对：

- `.clockproj.json` 保存补充语义。
- 导出 Excel 时可增加隐藏 sheet 保存 metadata。

### 10.4 实时刷新性能

风险：大规模时钟表实时布局卡顿。

应对：

- debounce。
- 增量更新。
- 布局计算放后台线程。
- 大规模图使用分层/折叠显示。

## 11. 推荐优先级

建议优先做：

1. 重构现有脚本为库。
2. 引入 `.clockproj.json`。
3. draw.io 导出写 metadata。
4. GUI 表格编辑 + 图形预览。
5. draw.io 反向解析。
6. 图形侧编辑。

最小可用版本应先实现：

- CSV/XLSX 导入。
- 自动生成结构图。
- `.clockproj.json` 保存。
- GUI 表格编辑。
- 实时图形预览。
- draw.io 导出。

## 12. 最终形态

最终工具应支持以下完整闭环：

```text
Excel/CSV -> ClockDesign -> GUI Diagram -> ClockDesign -> Excel/CSV
                        -> draw.io
                        -> SVG/PNG
```

以及：

```text
draw.io -> ClockDesign -> Excel/CSV
```

其中 `.clockproj.json` 是核心，Excel/CSV、draw.io、SVG/PNG 都是导入导出格式。

