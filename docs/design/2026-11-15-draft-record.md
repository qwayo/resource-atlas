# 首屏图片候选记录

日期：2026-11-15。状态：等待用户选稿。这里只记录未选定的图片候选，不作为实现规范或最终 DESIGN.md。

## 本轮范围

- 交付单个资源 HTML 研究报告的三张首屏图片，不是资料库管理页、营销页或设置页。
- 使用宿主 image_gen 生图；先各生成一张，再各进行一次信息边界定点修正。没有用代码绘图替代生图，没有实现 HTML。
- 目标逻辑视口为 1440×900；实际交付 PNG 均为 1585×992。
- atlas-toolkit 是虚构 Skill/CLI 样本。目录、体积、用途、来源引用、收藏状态及图内其他内容均为模拟，不能作为已扫描或已验证的研究事实。
- 共用五项目录：skills/ 128 KB、cli/ 256 KB、templates/ 64 KB、docs/ 192 KB、assets/ 384 KB。
- 图片中的具体文案与部分元信息由生图生成，三稿可能有细微差异；选定后以真实资料及 brief.md、research.json 的字段为准。
- 仅改本目录。未改现有资料库、根入口、业务代码、GLOSSARY.md 或 ADR；未安装、初始化仓库、提交或推送。

## 三张候选

| 方向 | 图片 | 特点 | 取舍 |
| --- | --- | --- | --- |
| A 研究书页 | [图片](2026-11-15-a-research-folio.png) | 左侧章节索引、中间连续阅读与目录台账、右侧酒红来源注释 | 长文与证据同时在场，适合重读；右侧证据视觉分量较重 |
| B 结构透视 | [图片](2026-11-15-b-structure-inspector.png) | 五项目录固定可见，右侧解释当前目录并列来源 | 结构与能力之间的关系最直接；需要选定对象后阅读详情 |
| C 横向图录 | [图片](2026-11-15-c-foldout-catalog.png) | 五个目录横向并读，下方连续说明和来源清单 | 一眼看全；条目增多时应变为分组或纵向清单 |

按实际画面推荐 B：名称、体积与用途的扫描路线最明确，当前选中项及其解释对应清楚。A 是更偏报告阅读的选择；C 是更偏全景概览的选择。

## 方向构思与实现边界

- A：借用带页边注的研究书页组织方式。拟用系统中文衬线标题、英文等宽路径、无衬线正文；暖白、墨黑、暗酒红来源标记。点击目录行就地展开用途与依据。
- B：让资源结构成为阅读入口。拟用 Consolas 等宽技术标题和系统无衬线中文；冷石白、石墨、深海青选中态。目录条目选择后更新右侧解释，不把目录树当编辑器。
- C：借用展开的目录图录。拟用人文无衬线正文、清晰路径字形；白、炭黑、深橄榄和少量赭黄。横向栏目选择后更新下方阅读区。
- 所有方向只需常规 CSS 布局、文字、细线和基础图标；无需在线字体、CDN、WebGL 或昂贵图像资产。
- A 窄屏：章节索引收为一行锚点导航；正文、目录和来源单列。目录行的名称与体积一行、用途下一行；来源注释贴在对应结论下方。
- B 窄屏：双栏改为上下连续结构，选中条目就地展开详情和依据，其余目录仍保留；提供返回目录锚点。
- C 窄屏：横向栏目转纵向清单，选中解释贴近条目，不依赖横向拖动。
- 目录树只用于真实存在层级的文件资源。本样本仅展示五个平级根目录，不暗示真实文件已读取。
- MCP 资源改为工具能力清单；提示词资源改为带模型标注的效果图条目；条目数量随真实内容变化，不固定五项，也不强制显示文件大小。
- 拟议交互与窄屏安排仅做概念检查，本轮没有可执行代码或交互验收。

## 只读参考检查

查看了 [GitHub CLI 仓库](https://github.com/cli/cli) 与 [MDN 中文 CSS 文档](https://developer.mozilla.org/zh-CN/docs/Web/CSS) 的真实桌面画面，观察记录在本轮 CUA 工具结果中；未将这些截图用作生成参考图。

1. GitHub 的目录图标与名称在每一行稳定对齐，扫描入口明确。
2. 同类属性采用稳定列，名字、说明与日期不会混成一段。
3. 内容列表占主画布，辅助信息在较窄侧栏。
4. 操作与目录分开；本任务舍去协作、分支、提交与仓库管理动作。
5. MDN 中正文是主列，站点目录和本文目录在两侧承担不同职责。
6. 中文段落有稳定行长，链接通过颜色及下划线暴露可继续阅读的线索。
7. 章节标题与段落层级清楚，不需要大幅营销标题。
8. 点击“主要资源”后观察到正文定位和侧栏高亮；本任务借用位置反馈，不复制完整站点导航。
9. 两站在本次浏览环境下均为深色。三方向未照搬其配色，而依据独立报告阅读任务选取底色。

## 检查结果

- 三案概念经过另一位独立评审者检查；A、B 补充窄屏与类型适配后通过，C 首轮通过。
- 生图结果由本设计代理自查：五个根目录完整可见，目录体积齐全，三种骨架有明显差异，没有文字重叠或内容被截断。
- 定点修正删除了生成器额外添加的全库搜索、设置入口、子文件树与命令块，将依据区改为来源引用。
- 未进行独立画面评审；本轮是待用户选择的图片候选。
- 尚未验证：实际字体渲染、键盘与读屏、真实链接、收藏状态写入、窄屏行为、离线 HTML 可运行性。
- 未写最终 DESIGN.md，原因是方向尚未由用户选定。

## 生图提示词

以下为宿主内置工具的实际提示词，均无参考图起稿；定点修正使用各自的初稿作为唯一参考图。

### A 初稿

```text
Use-case: ui-mockup. Editorial single-resource research report, atlas-toolkit Skill/CLI, Simplified Chinese, 1440×900 desktop. Delicate small-scale proportions, petite typography, generous whitespace. Warm-white, serif headings, monospace paths, charcoal controls. Slim chapter index; central ledger: skills/(128KB), cli/(256KB), templates/(64KB), docs/(192KB), assets/(384KB), each with purpose; dark-burgundy evidence margin. Compact summary, analogy, domain/type/source/favorite metadata above. One expanded directory row. Clean abstract icons, no third-party logos.
```

### A 定点修正

```text
Edit this UI only; preserve its warm editorial layout, burgundy evidence rail, typography, five root directories and their sizes. Replace library-search/grid/settings chrome with a compact single-report header. In expanded cli row, replace invented child files with a concise purpose paragraph and source links. Convert quotation and generic evidence paragraphs into numbered source references. Chinese interface, no new functions, no extra directories.
```

### B 初稿

```text
Use-case: ui-mockup. Precision single-resource research report, atlas-toolkit Skill/CLI, Simplified Chinese, 1440×900 desktop. Delicate small-scale proportions, petite typography, generous whitespace. Cool-stone canvas, monospace headings, charcoal controls. Left one-level directory tree: skills/(128KB), cli/(256KB), templates/(64KB), docs/(192KB), assets/(384KB), each with purpose; right selected-directory explanation and evidence, dark-teal focus panel. Compact summary, analogy, domain/type/source/favorite metadata above. Selected row highlighted. Clean abstract icons, no third-party logos.
```

### B 定点修正

```text
Edit this UI only; preserve cool-stone split layout, selected cli, typography, five root directories and sizes. Replace fabricated child-file tree and terminal commands with two compact panels: purpose explanation and numbered source references using README.md, cli/, docs/ paths. Show source references, not execution results. Keep a simple single-report header without window controls. Simplified Chinese, no new functions or directories.
```

### C 初稿

```text
Use-case: ui-mockup. Foldout-catalog single-resource research report, atlas-toolkit Skill/CLI, Simplified Chinese, 1440×900 desktop. Delicate small-scale proportions, petite humanist typography, generous whitespace. White canvas, charcoal controls, horizontal section navigation. Five adjacent columns: skills/(128KB), cli/(256KB), templates/(64KB), docs/(192KB), assets/(384KB), each with purpose; one deep-olive selected column, ochre marker. Compact summary, analogy, domain/type/source/favorite metadata above; continuous explanation and evidence below. Clean abstract icons, no third-party logos.
```

### C 定点修正

```text
Edit this UI only; preserve five-column foldout layout, olive selection, spacing, typography, directory names and sizes. Simplify top navigation into report sections only; remove search, application grid and settings icons. Replace generic evidence assertions with a concise numbered source-reference list using README.md, skills/, cli/, docs/ paths. Preserve summary, analogy and metadata. Simplified Chinese, no new features, no execution claims.
```

