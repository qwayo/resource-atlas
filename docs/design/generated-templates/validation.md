# 分发模板验收记录

日期：2026-11-15。范围为纯渲染模块及报告、计划核对模板；没有执行资料库初始化或迁移。

## 交付

- 模块：skills/resource-atlas/scripts/atlas_render.py，提供 render_report(metadata, research) 与 render_setup(plan)，只返回字符串。
- 模板：docs/design/legacy-report.html（0.1.0 历史模板）、skills/resource-atlas/assets/setup-plan.html。
- 分发规则：skills/resource-atlas/assets/DESIGN.md；没有引用工程草稿或原型目录。
- 原型文件未修改，存储模块、CLI、默认配置与技能路由由其他执行者负责。

## 实现范围

- 报告沿用黑白 B 的目录/详情关系与窄屏修复，条目数、名称、体积、摘要、用途和来源全部来自输入。
- 支持目录、工具输入输出、文章要点、提示词效果图与一般能力；未知字段显示待补，来源按 source_ids 关联。
- 效果图使用 assets/ 内的安全栅格相对路径，并显示模型；可从匹配的 research.assets 记录补读取模型。
- 计划按现状、拟调整、冲突与影响、配置核对组织，额外字段按需展开，页面不执行或批准变更。
- JSON 转义 HTML 边界字符与行分隔符，动态内容由 textContent 填入；来源链接限定 HTTP(S)，本地来源保留为文本。

## 已验证

- 四类代表数据均生成真实 HTML：目录、工具、提示词、setup。
- 基线 4 类 × 桌面 1440×900 / 窄屏 390×844，共 8 张截图，已逐张查看。
- 目录与工具：真实点击、Home/End 键盘切换、来源展开，共 4 项。
- 提示词：切换到缺图条目，显示待补图像与未知模型，共 2 项。
- setup：操作附加内容展开、锚点跳到配置、配置组展开，共 2 项。
- 首轮 16 项报告的 issues 与 lint 均为空，没有控制台错误、横向溢出或未加载图片。
- 边界检查通过：HTML/JSON 注入、危险图片路径、URL 白名单、空输入、模板定位不依赖当前目录。
- 分发 DESIGN 校验通过：路径、变量、篇幅和来源标记正常。
- 主代理另有 4 项渲染接口测试通过；主代理负责记录其独立验收细节。

## 本轮最小修正

- 独立视觉审阅为 8/10、无阻断。本轮按意见压缩 setup 窄屏导航与现状，使 390×844 首屏完整显示第一条拟调整的动作与文件名，目标资料库路径仍完整。
- 提示词缺图状态合并为一条；可选 item.prompt 保留原文的空白和换行，通过 textContent 与 pre-wrap 正文安全呈现，没有复制按钮。
- prompt_kind 为 text/other 时不强制图像；有原文时不再插入默认的多条待补说明。
- warnings/conflicts 对象优先显示 message 与 path，其余字段可展开；操作的 destination 与 path 同行显示方向。
- 受影响部分新增 9 项桌面/窄屏检查并查看截图，issues/lint 均为空；另验证原文空白保留、注入、警告范围及目标路径没有丢失。
- 最新证据在 revision/setup、revision/prompt、revision/text-prompt、revision/plan-objects；这些部分以 revision 为准，其他画面沿用首轮证据，未追加视觉复审。

## 真实长路径收尾

- 使用主代理 package-smoke 的实际简报、研究数据和初始化计划重新渲染，没有改动该资料库或 metadata。
- 顶部本地来源仅显示末级名称；完整路径保留在 title、aria-describedby 说明和来源数据中。HTTP(S) 来源仍显示 host。
- 现状空目录数组显示“暂无”，窄屏行间距进一步收紧，实际长目标路径完整可见，首条拟调整文件名进入 390×844 首屏。
- 只重取报告桌面/窄屏及 setup 窄屏三张图，已看图，issues/lint 均为空；完整原值保留、metadata 不变与 URL host 断言通过。
- 此项最新证据在 long-path/report 与 long-path/setup；未重复验收未受影响的其他类型。

## 证据位置

- baseline/：四类桌面与窄屏默认状态及 report.json。
- report-interaction/：目录与工具的切换和来源展开证据。
- prompt-interaction/：缺图状态证据。
- setup-interaction/：计划配置展开证据。
- revision/：最小修正后的窄屏计划、提示词原文、纯文本提示词、对象警告与跨路径操作证据。
- long-path/：真实长路径数据下的紧凑元信息与计划首屏证据。
- 代表输入和 HTML：E:/Agent/Temp/resource-atlas/implementation/render/fixtures/。
- 安全边界检查结果：上述 fixtures/security-result.json。

## 限制

- fixture 内容是验收用模拟数据，简单 PNG 是本地绘制的加载测试图，不是生成模型效果；这些内容没有写入分发模板。
- 未对真实资料库、真实 MCP 服务、真实模型效果、所有浏览器或屏幕阅读器作验收。
- 本轮浏览器证据通过工具的临时本机 HTTP 服务获取。页面不 fetch 研究数据，除安全包内图片外没有外部加载依赖；没有新增离线双击实测声明。

