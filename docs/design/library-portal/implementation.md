# 资料库首页原型实现与验证

日期：2026-11-15。意图：新增资料库浏览与共享阅读页面，沿用已确认黑白视觉；交付原型，不改技能运行时。

## 产品事实与取舍

内容对象是经常回看的资源档案；用户先按标题、摘要、领域和类型判断，再进入 Markdown。主动作是打开资源阅读，返回时保留筛选和位置。

桌面采用领域侧栏与连续文字列表；窄屏用原生领域选择器，避免压缩桌面多栏。没有营销首屏、统计卡片或全库管理动作。默认数量保留在结果栏，领域计数只表示导航范围。

## 实现

- prototypes/library-portal/ 下有首页、样式、交互脚本、小型安全 Markdown 解析器和只读启动器。
- 10 条 fixture 覆盖 Skill+CLI、MCP、文章、提示词，类型可多选，收藏为布尔只读属性。
- 所有资源有真实 brief.md，7 条另有 report.md 与 research.json；一条构图记录有本地 SVG，其他条目不预建 assets。
- 目录与文件路径一致，没有每资源 HTML。读取报告后，正文里的相对 brief.md 链接仍进入共享阅读页。
- 搜索仅涉及标题、摘要、类型、标签；过滤和 URL 状态在浏览器内，不改资源文件。
- Markdown 使用 DOM 文本节点，不执行源文 HTML。原文链接指向当前同一文件。
- Obsidian 默认未配置，只显示打开方式说明；配置 vaultName 后生成 URI，本轮没有调用本机应用。

## 实际检查

- 首页 1440×900、390×844：最终图已看过，issues/lint 均为空。
- 共享阅读器：从首页读取 Research Kit 的 report.md，并通过正文相对链接进入 brief.md；桌面/窄屏共4项，读取状态与实际文本正确，issues/lint 为空。
- Obsidian 未配置说明已在两种视口展开查看，没有伪造打开成功。
- fixture 检查通过：10个唯一资源、7份报告、属性与简报一致、全部本地 Markdown 链接存在、没有每资源 HTML。
- app.js 与 markdown.js 的 node --check 通过；最后的小改后 app.js 也已重查。
- 主代理在最终小改后执行 verify-portal.ps1：Skill+收藏→报告加载→返回保留条件；无结果→清除恢复10条。两流程×两视口共4项通过，issues/lint为空。
- 独立视觉评审8/10，无阻断。已缩短首条摘要和侧栏说明，移除标题旁重复总数；最终图由主代理再次查看，没有追加视觉复审。
- 主代理完成设计规范检查：路径、变量、篇幅与来源标记均通过。
- 当前9351预览已切换为随附 serve.py：主页、脚本、目录和中文路径 Markdown 返回200；服务源码、隐藏路径和目录列表返回404，POST返回405。切换后再次验证两条桌面/窄屏主路径，4项通过。该检查仅覆盖原型服务，不是对外部署验收。

## 证据与复验入口

- 最终首页：final/page-1440x900.png、final/page-390x844.png。
- 共享报告阅读：reading/page-report-1440x900.png、reading/page-report-390x844.png。
- Markdown 相对链接与 Obsidian 说明：reading/page-linked-brief-1440x900.png、reading/page-linked-brief-390x844.png。
- 独立评审：independent-review.md，由主代理的评审者维护。
- 复验脚本：E:/Agent/Temp/resource-atlas/library-portal-prototype/verify-portal.ps1。
- 主代理最终验收：E:/Agent/Temp/resource-atlas/library-portal-prototype/parent-final-check/report.json。
- 随附启动器验收：E:/Agent/Temp/resource-atlas/library-portal-prototype/parent-launcher-check/report.json。
- 早期主代理验收：E:/Agent/Temp/resource-atlas/library-portal-prototype/parent-ui-check/。
- 静态资料检查：E:/Agent/Temp/resource-atlas/library-portal-prototype/check_fixtures.py。

## 启动与主要选择器

当前预览为 http://127.0.0.1:9351/，由主代理持有服务会话。随附启动命令为 python prototypes/library-portal/serve.py --port 9351 --open；已有服务时直接访问，不另占用旧报告的9341端口。

- 搜索：#search；类型：#type-filter；收藏筛选：#favorite-filter。
- 领域：.domain-button[data-domain]；窄屏：#domain-filter。
- 资源入口：#resource-research-kit 等稳定资源 ID；结果数量状态：#resource-list[data-count]。
- 阅读完成：#markdown-content[data-ready=true]，同时带 data-resource 与 data-document。
- 返回：#back-to-library；文件切换：#tab-report、#tab-brief。
- 无结果恢复：#no-results 与 #reset-empty。

## 未验证与未实现

数据、日期、摘要和构图记录均为演示 fixture，未接入真实资料库或执行任何研究。未改 collect/update/reindex、真实服务运行时、全局配置或打包产物；未部署 Tunnel。搜索没有全文索引、分页或规模性能验收。Markdown 解析只覆盖本轮使用的子集，不承诺完整 CommonMark/GFM；未做屏幕阅读器、真实 Obsidian、跨设备同步或全浏览器验收。

