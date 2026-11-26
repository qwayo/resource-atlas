# 开放索引：资料库、阅读器与计划核对

这是用户已确认的开放索引设计的可运行原型。保留首页左侧资料库总目，把阅读器、计划核对、配色与交互统一成一套。正式模板已接入 ../../skills/resource-atlas/assets/portal 与 ../../skills/resource-atlas/assets/setup-plan.html，并包含在 0.2.1 安装包中；本目录保留为开发样板，正式接入记录为本地工作记录（未入库）。

## 启动

从工程根目录运行：

```powershell
$env:TEMP = Join-Path $env:TEMP 'resource-atlas-open-index'
$env:TMP = $env:TEMP
$env:PYTHONDONTWRITEBYTECODE = '1'
python -X utf8 prototypes/open-index/serve.py --port 9376
```

打开 [资料库](http://127.0.0.1:9376/)、[阅读器](http://127.0.0.1:9376/reader.html?resource=research-kit&doc=report) 或 [计划核对](http://127.0.0.1:9376/plan.html)。服务只监听本机回环地址，没有写入接口。

## 体验范围

- 资料库：领域、名称/摘要/类型/标签检索、类型、收藏和分页；资源打开阅读器，返回保留筛选与原资源位置。
- 阅读器：按需读取已有 Markdown、研究报告/简报切换、正文目录、原文与归档路径、加载失败恢复。
- 计划核对：现状、拟调整、冲突与影响、配置；路径与理由保持可读，可展开细节、复制计划标识。页面不批准或执行计划。
- 配色：朱砂、深蓝、苔绿、藤紫、夜航，在三页间共用，浏览器允许时保存偏好；保存失败时说明当前结果。
- 控件：下拉使用原生展开容器与整行按钮，选项有图标和选中勾标，采用单选菜单语义；支持方向键、Home/End、Enter/Space、Escape、点外关闭和焦点返回。收藏显示书签图标及“收藏”，单独切换不显示清除；配色入口仅显示当前颜色的调色板图标；Logo 不使用背景块。
- 动效：按下反馈、菜单短促展开、内容轻入场和第一次进入时的层级出场；减少动态效果下停用。

## 数据与依赖

资料库直接复用 ../library-portal/library/ 中的 10 条 fixture 和 Markdown，解析器复用 ../library-portal/markdown.js。它们是开发样本，不是用户真实资料库；没有复制或重新研究资源。计划内容来自本目录 plan-data.json，同样是核对界面的样本，不会修改任何资源文件。

运行依赖 Python 3.10+ 与现代浏览器，没有 CDN、包安装或生产构建。Markdown 仍遵循现有原型解析器的支持范围，不承诺完整 CommonMark/GFM。

## 文件分工

- common.css / common.js / boot.js：共享语义变量、外壳、菜单、配色和动效。
- home.css / home.js / index.html：资料库入口。
- reader.css / reader.js / reader.html：Markdown 阅读。
- plan.css / plan.js / plan.html / plan-data.json：计划核对。
- data.js / serve.py：目录读取与仅限预览文件的本机服务。

设计决定在 ../../skills/resource-atlas/assets/DESIGN.md；页面地图和验证记录保存在本地工作记录（未入库）。

## 验证

最终验证记录保存在本地工作记录（未入库）。截图、临时验证脚本和浏览器报告保留在本地临时目录，不作为运行依赖。

三页已完成桌面/窄屏检查、阅读返回、计划详情、复制回读、偏好保存与失败反馈、键盘菜单和减少动态效果检查。一轮独立 UX 走查未发现关键障碍；独立视觉评分 8/10、无阻断，并已按建议收紧手机首页总目。当前手机首页截图在 mobile-refinement/，其余统一截图在 final-screens/。

当前验证只覆盖 Windows 单机 Chromium 的桌面与窄屏模拟，不代表实际手机、原生 Obsidian、屏幕阅读器或跨浏览器验收。

配色空白区域点击失效的后续修复、控件调整及最新证据保存在本地工作记录（未入库）。该轮补上了此前未覆盖的实际点击位置，不能以早先的点击通过记录替代这一回归检查。
