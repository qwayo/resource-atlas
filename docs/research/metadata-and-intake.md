# 元数据与输入兼容调查

调查日期：2026-11-15。范围仅为一份隔离的本地资料库样本中现有 9 篇 Markdown 的 frontmatter、命名、开头结构及链接形式；没有研究文章主题、联网复核原文、修改原文件或执行迁移。以下 schema 与分类规则是设计建议。

## 现有文件的事实

9 篇均为目录直属 `.md` 文件，以 YAML frontmatter 起始，均有相同的 8 个键。7 篇 frontmatter 位于第 1–12 行，2 篇小黑盒资料位于第 1–11 行。

| 字段 | 实际形态 | 兼容建议 |
| --- | --- | --- |
| `title` | 9 个文本；8 个加引号，1 个未加引号 | 保留显示标题，不能把文件名当作无损标题 |
| `source` | 9 个 HTTPS URL 文本；7 个 X、2 个小黑盒 | 保留原串，另行生成经过验证的去重键 |
| `author` | 7 个单元素列表，值如 `"[[@wquguru]]"`；2 个空值 | 统一为列表；未知用 `[]` 或省略，不伪造作者笔记 |
| `published` | 7 个未加引号的 `YYYY-MM-DD`；2 个空值 | 统一 Date；未知省略，不能用采集日补齐 |
| `created` | 9 个未加引号的 `YYYY-MM-DD` | 保留现有值和语义；不能当作处理完成时间 |
| `description` | 9 个文本；7 个截断式文章摘录，2 个相同站点宣传语 | 属于原始描述候选，不等于可靠摘要 |
| `tags` | 9 个列表，均只有 `clippings` | 原样保留导入标签；不据此确定领域或类型 |
| `fav` | 9 个未加引号布尔值；3 个 `true`、6 个 `false` | 沿用现有字段名与布尔值；不能把字符串 `"false"` 当布尔 |

逐文件证据如下；文件名均相对于上述目录。字段行号：7 篇 X 资料的 `source/author/published/created/tags/fav` 为 3/4–5/6/7/9–10/11 行；2 篇小黑盒资料为 3/4/5/6/8–9/10 行。

| 文件名 | 来源标识 | 作者列表 | published | fav |
| --- | --- | --- | --- | --- |
| `这个skill，可以复刻任意写作风格.md` | X `lieflat_3/status/2095481554462285965` | `@lieflat_3` | 2026-09-03 | false |
| `版本号、Tag、Release：理清这三件事，发布就简单了.md` | 小黑盒 `43e3729e843d` | null | null | false |
| `如何用 AI 写出有活人感的文章？【手把手教你祛除AI味】.md` | X `xilo2991/status/2103046613744910408` | `@xilo2991` | 2026-09-24 | false |
| `万字长文｜Cloudflare 从入门到精通，一个域名搞定建站、邮箱、存储和 AI 后端.md` | X `xiaomovps/status/2108371593747709979` | `@xiaomovps` | 2026-10-09 | true |
| `yetone 的魔法：magpie 是怎么让 AI 自己维护项目的.md` | X `wquguru/status/2109650264601117141` | `@wquguru` | 2026-10-12 | false |
| `Harness Engineering How to Build AI Agents That Don't Fall Apart.md` | X `0xwhrrari/status/2093685107534000560` | `@0xwhrrari` | 2026-08-29 | false |
| `ChatGPT 和 Codex 用户圈子里集中爆发了三类问题.md` | 小黑盒 `532572769144` | null | null | false |
| `AI时代，为什么我极力推荐你开始写日记？.md` | X `Khazix0918/status/2028319597498368003` | `@Khazix0918` | 2026-03-02 | true |
| `AI开始逆向一切，你电脑里的每个软件都要被迫开源了。.md` | X `Khazix0918/status/2109501787736813663` | `@Khazix0918` | 2026-10-01 | true |

两条小黑盒 URL 均为 `https://www.xiaoheihe.cn/app/bbs/link/<id>` 加分享查询参数，包括 `h_camp`、`h_session_id`、`h_src`、`new_post_share_style_v2`。其中版本号一篇的原串末尾为 `new_post_share_style_v2=1%29`：这是可疑的编码右括号，不能未经验证就截断。X 的 7 条 `source` 均为账号加 status ID 的链接，没有查询串。两篇小黑盒的 `description` 都是“小黑盒 - 玩家高能聚集地”，不是摘要。

文件名整体沿用标题、保留空格及中文标点；英文 Harness 一篇的 frontmatter 标题含 ASCII 冒号，文件名去除了冒号。标题、文件名和资源身份因此应分离。现有文件没有稳定 ID、`domain`、`types` 或处理状态字段，也没有资源子目录。

7 篇 X 资料开头先有远程图片，2 篇小黑盒从正文段落开始；不能假定每篇正文都以 H1 标题开始。仅对图片链接做语法计数：共识别到 66 处普通 Markdown 远程图片引用，未识别到本地图片引用；这不是资源可下载性或完整性检验。已有 Markdown 文件不能据此视为离线归档完成。

## Obsidian 官方兼容边界

- **属性形态：** Properties 支持 Text、List、Number、Checkbox、Date、Date & time、Tags。同名属性在整个 vault 共用一种属性类型；`types` 多选应是一个 List，不能在不同笔记间交替使用文本、布尔与列表。列表可含文本、数字或内部链接，但本方案将类型值限定为字符串。内部链接需加引号。日期用 `YYYY-MM-DD`；时间格式与日期不同。Properties 不支持嵌套属性的可视编辑，也不渲染属性中的 Markdown。[Properties](https://obsidian.md/help/properties)
- **Bases：** 是本地文件及属性的视图，`.base` 保存视图定义；不是独立权威数据库。默认纳入库内所有文件，需过滤到资料 brief；note 属性来自 Markdown frontmatter，HTML 文件不能替代它承载 note 属性。[Bases 介绍](https://obsidian.md/help/bases)、[Bases syntax](https://obsidian.md/help/bases/syntax)
- **嵌套与列表查询：** Bases 公式能访问对象子属性；这不改变 Properties 对嵌套属性的编辑限制。`contains()` / `containsAny()` 可用于列表筛选，`list()` 可临时兼容旧记录的标量/列表混用。建议新输出保持固定类型，不把兼容函数当作 schema。[Bases syntax](https://obsidian.md/help/bases/syntax)、[Functions](https://obsidian.md/help/bases/functions)
- **链接：** 支持 Wikilink 与标准 Markdown 内部链接。Markdown 链接目标需 URL 编码，路径使用 `/`；跨工具输出宜用标准 Markdown。设置支持最短唯一路径、相对当前文件路径、vault 根路径三种新链接形式。文件重命名的自动更新受设置控制。[Internal links](https://obsidian.md/help/links)、[Settings](https://obsidian.md/help/settings)
- **HTML：** 原生可打开格式清单不含 `.html`；“Show all file types”只保证其他扩展名可见、可链接，不等于内置渲染。笔记内 HTML 会被净化，HTML 内的 Markdown 不按普通 Markdown 渲染；完整脚本页面与 HTML 片段不能混为一谈。Bases 虽有 `html()` 片段函数，也不能据此承诺完整离线网页运行。[Accepted file formats](https://obsidian.md/help/file-formats)、[Settings](https://obsidian.md/help/settings)、[HTML content](https://obsidian.md/help/html)、[Functions](https://obsidian.md/help/bases/functions)

建议职责分开：Obsidian 用 `brief.md` 做阅读入口和属性索引，独立 `report.html` 承载生成的报告并在浏览器验收。brief 正文可放 `[离线报告](report.html)`；若另存原网页正文，则命名为 `source.html`，与生成报告明确区分。每个资源都叫 `brief.md` 时，跨资源链接必须包含明确路径，不能生成有歧义的 `[[brief]]`。尚未验证本机 Obsidian 的点击、重命名或 HTML 打开行为。

## 最小 brief 元数据建议

以下是结构示例，不是对 9 篇资料的自动分类结果，也不是待执行的迁移；最终 schema 待下一轮确认。

```yaml
---
schema_version: 1
id: "ra_example_001"
title: "示例资料"
domain: "编程"
types:
  - "Skill"
  - "CLI"
source: "https://example.com/resource"
fav: false
created: 2026-11-15
---
```

| 字段 | 回答的问题 | 约束建议 |
| --- | --- | --- |
| `domain` | 主要用于哪个工作领域？ | 单值文本，对应唯一物理存放领域，例如编程、视频制作、自媒体；路径与字段不符应报告，不能擅自搬移 |
| `types` | 资料本身是什么或提供什么？ | 字符串列表，可多选 Skill、MCP、CLI、文章、提示词、素材；网页是输入载体，不会自动让工具资源多出“文章”类型 |
| `source` | 资料来自哪里？ | 原始来源定位信息，不是领域、类型或完成状态；URL 输入用原始 URL，本地输入保留其来源路径或导入包内的稳定相对定位 |
| `fav` | 用户是否收藏？ | 沿用现有真布尔字段，不能由模型按质量自动改为 true |

`id` 在标题修改、移动领域时保持稳定；不要用标题本身充当身份。`author`、`published`、`tags` 可作可选字段，并保持前述类型；摘要放 brief 正文，原始 `description` 可保留为来源元数据，不能直接改名当作已生成摘要。`created` 记录建立日期，具体兼容映射需在初始化计划中说明。

本地导入一篇带 `source` URL 的旧 Markdown 时，“本次输入路径”和“文章原始来源 URL”是两件事：保留两者的来源记录，不因输入来自磁盘就覆盖原文出处。需要规范 URL 时，保留原串及候选规范值，采用站点规则而非统一删除全部查询参数；未经核验的短链、分享链和编码异常不得当作已解决的去重身份。

收藏、类型和领域都可以生成虚拟集合，无需复制物理资料。先限定资料所在目录及 brief 文件，再将 `file.ext == "md"`、`note.id != null`、`note.fav == true` 与 `note.types.contains("CLI")` 组合为收藏 CLI 视图的过滤条件；`.base`、HTML 索引均是可重新生成的视图，不另立一套收藏真值。该筛选表达式依据文档设计，尚未在本机 Bases 运行。

## 输入处理与 Git 的边界

Git status 比较 HEAD、暂存区和工作树，并列出未跟踪且未忽略的文件；它不知道资料是否提取、是否生成摘要、图片是否保存成功。[git-status 官方文档](https://git-scm.com/docs/git-status)

因此 Git 只能提供候选变化信号：提交一份未处理文件后工作树会干净；只改标题或收藏也会变脏；被忽略的输入可不出现在默认结果；远端 URL 内容变化不会自动造成文件差异。改名、删除、分支切换及生成物自改也不能直接解释为新摄入任务。没有 Git 的资料库仍须能运行；无需为此自动 `git init`。

建议独立保存处理记录：资源 ID、输入定位与内容指纹、处理器版本、输出清单和实际校验结果。只有 brief、HTML 及要求保存的本地依赖通过相应检查后，才标记该次处理完成；失败和待重试不能由 Git 干净状态覆盖。v1 不摄入视频或个人笔记；以摄入内容的性质判断，而不是仅看“视频制作”领域或标题出现“日记”。

每次复杂初始化、批量巡检修复都先输出具体计划供用户认可，包括路径与字段映射、冲突、受影响文件、失败处理和回收位置，再进行实际变更。本次只交付调查与建议，没有开始初始化或批量修复。

## 验证范围与不确定项

已逐篇读取 9 份 frontmatter、检查少量正文开头，并以正则统计链接结构；所有本地事实来自原文件，日期只证明字段中所填值，未核实真实发表时间。已在线查阅上述官方文档。未启动 Obsidian、未下载远程图片、未打开来源文章、未测试断网 HTML；部署在目标机器前仍需这些实测。
