# Resource Atlas：相近公开项目调研

调研日期：2026-11-15。GitHub 热度与归档状态观测时间约为 **15:08（Asia/Shanghai，07:08 UTC）**。优先通过 GitHub connector 读取仓库、README 和源码，另核对 Obsidian 官方帮助页。以下按相关性排列；stars 只表示累计关注，不代表可靠性、活跃用户或适配程度。

## 最影响设计的结论

1. **先定义资料和产物契约，再决定谁执行。** Obsidian Skills 已有 `Defuddle → JSON → Knap → Markdown` 的明确管线；GPT Researcher 的 PublisherAgent 使用同一研究状态生成布局并导出多格式。这支持 Resource Atlas 先形成一份结构化资料，再生成 Markdown brief 与 HTML，降低两份产物分别改写导致的事实和引用漂移。[Knap 技能](https://github.com/obsidianmd/obsidian-skills/blob/main/plugins/obsidian/skills/knap/SKILL.md)、[PublisherAgent 源码](https://github.com/assafelovic/gpt-researcher/blob/main/multi_agents/agents/publisher.py)
2. **来源保存、正文提取、研究结论应各有身份。** Web Clipper 保存可长期阅读的 Markdown；SingleFile 保存网页的单文件 HTML 快照。研究生成的 HTML 是派生产物，不能冒充原始来源快照。这是据两种工具职责作出的设计判断。[Web Clipper README](https://github.com/obsidianmd/obsidian-clipper/blob/main/README.md)、[SingleFile README](https://github.com/gildas-lormeau/SingleFile/blob/main/README.MD)
3. **职责拆分不等于固定多 agent。** Open Deep Research 的研究主管提示词倾向使用一个研究分支，仅在有独立并行方向时扩大委派，并有迭代与并发上限；其完整实现仍包含主管和最终报告阶段，不能把这解释成整个系统只有一个 agent。Resource Atlas 可借鉴按任务规模选择执行方式，保留协调、研究、组装三个职责而不预先锁死代理数量。[主管提示词](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/prompts.py)、[配置源码](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/configuration.py)

## 六个项目与核验状态

| 项目 | stars（本次 API 观测） | 当前形态 | 对本项目最有用的部分 |
| --- | ---: | --- | --- |
| [Obsidian Skills](https://github.com/obsidianmd/obsidian-skills) | [52,659](https://api.github.com/repos/obsidianmd/obsidian-skills) | 未归档；技能与格式知识集合 | Obsidian 属性、正文提取、模板组装 |
| [Obsidian Web Clipper](https://github.com/obsidianmd/obsidian-clipper) | [5,585](https://api.github.com/repos/obsidianmd/obsidian-clipper) | 未归档；可用浏览器扩展 | 网页摄入、元数据、站点模板 |
| [GPT Researcher](https://github.com/assafelovic/gpt-researcher) | [30,696](https://api.github.com/repos/assafelovic/gpt-researcher) | 未归档；研究引擎、应用、MCP 与技能入口 | 本地/网页研究、来源跟踪、同源多格式输出 |
| [Open Deep Research](https://github.com/langchain-ai/open_deep_research) | [12,677](https://api.github.com/repos/langchain-ai/open_deep_research) | **已归档**；可运行的研究代理参考实现 | 研究 brief、研究预算、引用保留、按需委派 |
| [Fabric](https://github.com/danielmiessler/Fabric) | [44,639](https://api.github.com/repos/danielmiessler/Fabric) | 未归档；提示词库及实际 CLI/服务 | 小任务模板、输入输出组合、可预览配置 |
| [SingleFile](https://github.com/gildas-lormeau/SingleFile) | [22,915](https://api.github.com/repos/gildas-lormeau/SingleFile) | 未归档；网页保存扩展，有配套 CLI | 单文件 HTML 来源保存与离线可读性 |

注意：旧链接 `kepano/obsidian-skills` 的 API 返回永久迁移，并指向与 `obsidianmd/obsidian-skills` 相同的仓库 ID；本报告使用当前名称。Open Deep Research 的归档状态来自 API，不能因为 README 仍写有安装与部署教程就视为仍在维护。[旧仓库迁移响应](https://api.github.com/repos/kepano/obsidian-skills)、[当前 Obsidian Skills 元数据](https://api.github.com/repos/obsidianmd/obsidian-skills)、[Open Deep Research 元数据](https://api.github.com/repos/langchain-ai/open_deep_research)

## 1. Obsidian Skills：借鉴文件契约与薄技能分工

**核验到的能力：** 当前 README 列出 Markdown、Bases、JSON Canvas、CLI、Headless、Defuddle、Knap 等技能。属性参考明确区分文本、列表、布尔、日期等 YAML 类型；Knap 接收 JSON/CSV 数据生成 Markdown，提供 `yaml_property`、模板验证、批量 dry-run、文件名处理和重复文件名拒绝。[技能清单](https://github.com/obsidianmd/obsidian-skills/blob/main/README.md)、[Properties 参考](https://github.com/obsidianmd/obsidian-skills/blob/main/plugins/obsidian/skills/obsidian-markdown/references/PROPERTIES.md)、[Knap 技能](https://github.com/obsidianmd/obsidian-skills/blob/main/plugins/obsidian/skills/knap/SKILL.md)

**适用借鉴：** 让 brief 的 YAML 真正保留类型；类型多选采用列表、`fav` 采用布尔，避免把所有字段当字符串。先形成可检查的研究数据，再组装产物；借鉴批量路径预览、重名拒绝和模板验证，减少写库时的意外覆盖。这里的字段选择来自 Resource Atlas 当前需求，不是该项目预设的资料分类法。

**不能照抄：** 这套项目提供格式和工具使用能力，没有替 Resource Atlas 定义资料生命周期、领域目录、来源保全或研究质量标准。Knap 的普通 `render -o` 会在成功后覆盖目标；不能把“工具能覆盖”直接变成资料库的覆盖政策。模板验证也不验证变量是否存在或运行时值是否正确。[Knap 技能](https://github.com/obsidianmd/obsidian-skills/blob/main/plugins/obsidian/skills/knap/SKILL.md)

**形态判断：** 是可复用技能集合，不是完整资料管理产品，也不是现成 Resource Atlas 工作流。

## 2. Obsidian Web Clipper：借鉴可追溯摄入和确定性元数据

**核验到的能力：** 网页内容保存成耐久 Markdown；模板可控制名称、位置、属性和正文，支持 URL/schema.org 触发。变量包含 URL、作者、发布时间、抓取时间、正文 Markdown、正文 HTML、完整 HTML 等；官方建议对格式稳定的数据优先使用已有元数据或选择器，模型提示变量用于不规则提取。[README](https://github.com/obsidianmd/obsidian-clipper/blob/main/README.md)、[模板说明](https://obsidian.md/help/web-clipper/templates)、[变量说明](https://obsidian.md/help/web-clipper/variables)

**适用借鉴：** `source`、标题、作者、发布时间等先从一手元数据确定；研究摘要和适用价值才交给模型。把“页面全文、选区、提取正文”区分开，记录实际摄入范围。领域决定物理路径、类型允许多选，是 Resource Atlas 自己的规则，不必依照每个网站另设文件夹。

**不能照抄：** `content` 可能来自高亮或选区，也可能只是提取器认为的主体，因此成功抓取不等于完整保存原文；需要保留获取方式和范围。剪藏到 daily note、个人高亮批注等能力不属于当前 v1。也不能仅由网页类型自动决定资料的最终研究领域。[变量说明](https://obsidian.md/help/web-clipper/variables)、[模板说明](https://obsidian.md/help/web-clipper/templates)

**形态判断：** 是实际浏览器扩展；其模板示例库只是模板，不能当成研究引擎。

## 3. GPT Researcher：借鉴研究与组装分离，谨防把 skill 入口当产品

**核验到的能力：** 支持网页与本地文档研究，文档列出 PDF、文本、CSV、Excel、Markdown、PowerPoint、Word 等本地格式；README 描述逐资源总结与来源跟踪。多 agent 示例有规划、采集、审阅、修订、写作和发布职责；PublisherAgent 实际从研究状态生成一个 Markdown 布局，再交给不同格式写出函数。[README](https://github.com/assafelovic/gpt-researcher/blob/main/README.md)、[本地文档说明](https://github.com/assafelovic/gpt-researcher/blob/main/docs/docs/gpt-researcher/context/local-docs.md)、[多 agent 示例](https://github.com/assafelovic/gpt-researcher/blob/main/multi_agents/README.md)、[PublisherAgent](https://github.com/assafelovic/gpt-researcher/blob/main/multi_agents/agents/publisher.py)

**适用借鉴：** 一个资源可先建立研究问题、来源记录和结论，再统一组装；HTML 与 brief 应引用同一份来源及事实数据。研究任务可按需选择仅本地、网页补充或混合来源，并显示实际使用的来源。组装工作有相当一部分可以是确定性渲染，无须另派模型重新写一遍。

**不能照抄：** 它面向开放问题的长报告，多 agent 示例描述约 5–6 页并设有多类角色；单个 URL 的资源 brief 没有理由照搬全部角色。来源列表、事实审阅字段和原文件保全也不是一回事，Resource Atlas 仍需独立设计原始资料的保存与更新规则。[多 agent 示例](https://github.com/assafelovic/gpt-researcher/blob/main/multi_agents/README.md)、[研究状态](https://github.com/assafelovic/gpt-researcher/blob/main/multi_agents/memory/research.py)

**形态判断：** 主仓库有实际引擎与应用；但本次读取的 `skills/gpt-researcher/SKILL.md` 只有简短 MCP 使用入口和安装指引，没有实现完整研究流程。评价其 skill 时必须区分这个入口和背后的服务。[当前 SKILL.md](https://github.com/assafelovic/gpt-researcher/blob/main/skills/gpt-researcher/SKILL.md)

## 4. Open Deep Research：借鉴研究边界与来源传递，保留归档警示

**核验到的能力：** 状态区分 `research_brief`、`raw_notes`、`notes`、`final_report`；配置限制并发研究单元、主管迭代数、研究工具调用数和内容长度。主管提示词要求按可独立研究的方向委派；整理研究发现时要求保留来源与对应引用，最终报告再统一列来源。[状态源码](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/state.py)、[配置源码](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/configuration.py)、[提示词源码](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/prompts.py)

**适用借鉴：** 给每次资源研究一个清楚的完成边界：原资源讲什么、何时有用、核心依据是什么、哪些疑问尚未解决。只在独立核验方向较多时拆研究分支。子任务返回结论与来源对应关系，组装阶段不再仅拿一段脱离出处的摘要。

**不能照抄：** `raw_notes` 是内部研究记录字段，不代表已经做了本地原文备份；提示词要求保全引用也不是引用正确性的实测证明。它已归档，只适合作为状态与编排参考；不宜未经重新验证就成为 v1 的必需运行依赖。[状态源码](https://github.com/langchain-ai/open_deep_research/blob/main/src/open_deep_research/state.py)、[仓库状态](https://api.github.com/repos/langchain-ai/open_deep_research)

**形态判断：** 是研究代理参考实现，不是知识库产品；`src/legacy/` 中另有旧工作流，README 已明确标为历史方案，应避免混读成当前默认架构。[README](https://github.com/langchain-ai/open_deep_research/blob/main/README.md)

## 5. Fabric：借鉴可组合模板，不继承凑数式摘要

**核验到的能力：** 有实际 CLI、URL→Markdown 输入、文件输出、setup、dry-run、提示词导出和可独立复用的 patterns。用户自定义 patterns 与内置 patterns 分开，更新内置模板不会覆盖自定义模板。[README](https://github.com/danielmiessler/Fabric/blob/main/README.md)

**适用借鉴：** 把“摘要、论断核验、适用场景提取”等做成职责明确的小模板；setup 管理本地配置和工具能力，用户调整过的分类与模板不被技能更新覆盖。提供可预览的待写路径与产物结构，而不是把所有行为藏在长提示词里。

**不能照抄：** `summarize` 强制十个要点和五个收获，`extract_wisdom` 要求大量固定数量条目，且都要求省略警告或说明。对短资料照用容易填充、遗漏不确定性，且不天然提供逐论断引用；brief 应允许“无足够证据”和空缺项，数量随资料而变。这是对所读模板约束的设计评估，不是运行质量测评。[summarize 模板](https://github.com/danielmiessler/Fabric/blob/main/data/patterns/summarize/system.md)、[extract_wisdom 模板](https://github.com/danielmiessler/Fabric/blob/main/data/patterns/extract_wisdom/system.md)

**形态判断：** 整个 Fabric 不只是提示词目录，确有运行工具；单独复制 patterns 则只获得提示词，不会获得资料库、来源保存或审批流程。

## 6. SingleFile：借鉴单文件来源快照，不把报告与快照混为一体

**核验到的能力：** 通过扩展或配套 CLI 保存网页为单文件 HTML；普通 HTML 产物可不依赖扩展或 JavaScript 打开。已知限制包括某些受浏览器保护的页面、canvas 及 iframe 等内容不能完整保存。[README](https://github.com/gildas-lormeau/SingleFile/blob/main/README.MD)、[已知问题](https://github.com/gildas-lormeau/SingleFile/blob/main/known-issues.md)

**适用借鉴：** 原网页快照与生成的报告 HTML 使用不同名称和记录；报告自身可追求离线打开、少外部依赖。来源记录至少能说明保存了什么、何时保存、是否有缺失；失败时保留可用正文与原 URL，并如实标识。

**不能照抄：** 保存成功不能自动等同网页完整保真，URL 也不能代替本地副本。SingleFile 没有代替资源研究、分类或 brief。其源码许可标为 AGPL，若未来要复用代码需单独评估；本轮只借鉴职责和产物设计，不复制代码、不集成工具。[已知问题](https://github.com/gildas-lormeau/SingleFile/blob/main/known-issues.md)、[许可说明](https://github.com/gildas-lormeau/SingleFile/blob/main/README.MD#license)

**形态判断：** 是网页保存工具，不是生成研究报告的框架。

## 对 Resource Atlas v1 的候选落点

以下为基于上面证据的设计建议，尚不是已经确认的实现规格。

| 设计问题 | 可借鉴做法 | v1 需要自行明确的边界 |
| --- | --- | --- |
| setup | 显式配置、工具可用性探测、用户模板独立存放 | 资料库根路径、领域目录、可用采集工具；缺少工具时的降级路径 |
| 资源摄入 | 原始元数据优先、正文与快照分开 | URL 与本地文件的源文件保全；来源获取失败如何记录 |
| YAML 属性 | 标准类型、模板转义与校验 | 领域对应物理存放；类型为多选；`source` 指原资源来源；`fav` 为用户属性 |
| 研究 | 先形成问题和证据，设停止条件 | 单资源通常轻量处理；独立对比或核验才考虑并行，不固定代理数量 |
| 组装 | 同一份结构化结果产生 brief 与 HTML | 允许表现详略不同，但事实、引用、身份和更新状态保持一致 |
| 巡检 | 生成可检查的变更建议 | Git 巡检形成待办，批准后才执行；这些项目没有为本次需求提供已经核验的现成审批闭环 |

建议继续讨论的是：协调者掌握什么状态、研究何时值得拆分、组装是模板还是模型辅助、原文无法完整保存时是否允许形成正式条目。视频与个人笔记仍在当前 v1 范围之外；不因候选工具具备这些功能就扩入。

## 验证范围与不确定性

- 实际联网核验了六个项目的 GitHub 元数据、README、选定技能/源码，以及 Obsidian 官方模板与变量文档；stars 与归档状态取自 API，不取搜索片段。
- 未安装或运行这些项目，未调用付费模型，未测试 Windows 兼容性、报告质量、离线完整性或真实 Obsidian 资料库行为；“支持”表示官方文档或源码存在相应接口与实现，不等于本机验收通过。
- 这是一组按功能覆盖和可核验关注度挑选的参考项目，不是全网排名。仅对实际读取的模块作判断；“没有现成闭环”指本次检查没有找到可直接套用的实现，不声称穷尽全部仓库。
- 未改动实际资料库或原始资料库样本，未安装工具，未提交、推送或执行 Git 巡检修复。
