# 资料库首页原型

以黑白 B 风格呈现资源目录，并用共享页面读取同一份 Markdown。当前内容是 10 条演示 fixture，含 7 份研究报告和 10 份简报，不是用户的真实资料库。

## 打开

当前预览：[http://127.0.0.1:9351/](http://127.0.0.1:9351/)。

从工程根目录单独启动：

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
python .\prototypes\library-portal\serve.py --port 9351 --open
```

9351 已在运行时直接打开地址即可；另起服务可改用其他空闲端口。启动器只绑定 127.0.0.1，并将可读范围限制在此原型目录。页面通过 HTTP 按需读取目录和 Markdown，不按 file:// 方式打开。

## 体验路径

- 按领域浏览，用关键词搜索名称、摘要、类型和标签；类型与收藏条件可叠加。
- 点开资源读取研究报告；轻量资源直接读简报。返回列表会保留筛选与浏览位置。
- 在阅读页切换简报/研究报告，或使用正文中的相对 Markdown 链接。
- “查看原文”指向当前同一个 Markdown 文件。收藏图标只表达资料属性。
- 未配置 Obsidian 库名时，“Obsidian 打开方式”说明当前边界。library/index.json 中配置 obsidian.vaultName 后才生成真实 open URI；本轮未调用本机 Obsidian。

## 文件

- index.html、styles.css：共享首页与阅读界面。
- app.js：只读筛选、路由和 Markdown 加载；筛选状态进入 URL。
- markdown.js：安全的本地小型 Markdown 解析器，使用 DOM 文本节点呈现源文。
- library/index.json：10 条资源的目录快照。
- library/领域/资源/：实际 brief.md、可选 report.md/research.json；有图的条目才带 assets。
- serve.py：本机只读原型服务。没有每资源 HTML，也没有前端框架或 CDN 依赖。

## 最终画面与验证

- [桌面首页](../../docs/design/library-portal/final/page-1440x900.png)
- [窄屏首页](../../docs/design/library-portal/final/page-390x844.png)
- [桌面阅读](../../docs/design/library-portal/reading/page-report-1440x900.png)
- [窄屏阅读](../../docs/design/library-portal/reading/page-report-390x844.png)
- [设计与验证记录](../../docs/design/library-portal/implementation.md)

可重跑检查：E:/Agent/Temp/resource-atlas/library-portal-prototype/verify-portal.ps1。支持 -BaseUrl 和 -OutputDirectory；临时输出固定使用 E: 任务目录。主代理已在最终小改后运行一次，4 项桌面/窄屏核心流程通过，结果位于 E:/Agent/Temp/resource-atlas/library-portal-prototype/parent-final-check。

当前预览已使用随附 serve.py；切换启动器后的相同流程验证也通过，结果位于 E:/Agent/Temp/resource-atlas/library-portal-prototype/parent-launcher-check。

## 当前边界

这是首页与最小阅读交互原型。未接入真实资料库、collect/update/reindex、Tunnel、身份认证或安装流程；搜索仅覆盖目录字段，没有全文索引、分页或规模性能验收。Markdown 支持本轮使用的标题、段落、列表、引用、代码块、表格、链接与相对图片，不承诺完整 CommonMark/GFM。未做真实 Obsidian 联动、屏幕阅读器或跨浏览器验收。

