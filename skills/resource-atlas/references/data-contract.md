# 数据约定

构造收录草稿、阅读已有 brief、更新研究或排查 schema 错误时读取。文件和字段的归属以本文件为准；命令参数查脚本 `--help`。

## 资源与目录

```text
资料库/
  README.md                 给用户的简短结构
  INDEX.md                  给 Agent 的领域入口
  index.html                用户网页入口，经本机服务打开
  start-atlas.py            启动本机服务并打开浏览器
  stop-atlas.py             停止本机资料库服务
  .atlas/config.yaml        实际设置
  .atlas/state.json          处理记录，不用 Git 状态代替
  .atlas/catalog.json        供网页读取的派生目录
  .atlas/portal/             共享样式和脚本
  .atlas/logs/tasks/         按管理任务保存的 Markdown 摘要
  .atlas/logs/trash/         网页回收站操作摘要
  .atlas/trash/              本地回收条目及可恢复档案
  collections/              属性视图与相对链接，不复制资源
  领域/
    README.md
    INDEX.md
    稳定资源名/
      brief.md              属性、简报、文件导航
      research.json         完整研究才要求
      report.md             完整研究才要求
      original/             有原件时创建
      assets/               有图像等资产时创建
```

单资源以 brief 为短入口，完整研究的 report.md 承载详情；不再重复铺设 README、INDEX 或每资源 HTML。中文目录允许使用，过滤操作系统不允许的字符；重名需要消歧，不覆盖。ID 独立于标题、路径、stars 和收藏。库内使用相对链接；原始绝对输入路径仅作为追溯信息。

操作日志保存任务及状态变化历史，不替代当前处理快照或计划恢复记录；写入、Git 跟踪与执行备份回收规则见[操作日志与执行备份](operation-history.md)。

## brief.md

```yaml
---
schema_version: 1
id: ra-稳定标识
title: 资源名称
domain: 编程
types: [Skill, CLI]
source: https://example.com/project
fav: false
created: 2026-11-15
tags: []
---
```

- `title/domain/source` 为文本；`types/tags` 为列表；`fav` 是布尔；`id` 保持稳定。领域决定唯一物理归属，类型允许多选。
- 沿用既有 `author/published/created/description` 等属性；未知属性也保留。作者使用列表，日期为 `YYYY-MM-DD`；空日期不以采集日期冒充。
- GitHub stars 可使用 `github_stars` 数字和 `github_stars_checked` 日期；仅记录本次可靠观测，不改目录名。
- 既有文章的 `fav` 保持原键，不自动改名为 favorite。站点宣传语不能直接当研究摘要。
- brief 的受管理区由脚本标记；区外用户正文保持原样。受管理区或生成物被手改时先报告冲突，不能因“它是生成文件”就覆盖。
- 标题后是原资源链接与短总结、类比、适用场景、重要局限和文件导航。类比需要帮助理解且有边界；直白的小资料可省略无价值类比。

## 草稿输入

Agent 在任务临时目录写 draft.json，脚本负责把它变成可检查计划。草稿是一次运行的输入，不是库内第二份元数据真值。

```json
{
  "mode": "full",
  "slug": "resource-name",
  "metadata": {
    "title": "资源名称",
    "domain": "编程",
    "types": ["Skill", "CLI"],
    "source": "https://example.com/project",
    "fav": false,
    "tags": []
  },
  "research": {
    "schema_version": 1,
    "summary": "一句话解释它是什么、解决什么问题。",
    "analogy": "用熟悉事物解释陌生概念，并说明类比边界。",
    "use_when": ["适用场景"],
    "prerequisites": ["使用前提"],
    "limitations": ["局限或未验证内容"],
    "sources": [
      {"id":"s1","label":"官方说明","location":"https://example.com/docs","kind":"official-doc","observed_at":"2026-11-15","note":"这份来源支持的具体判断"}
    ],
    "items": [
      {"id":"entry","name":"入口","kind":"capability","summary":"一句用途","description":"能力边界与说明","use_when":"何时有用","source_ids":["s1"]}
    ]
  },
  "originals": [],
  "assets": []
}
```

`mode` 为 light/full；轻量使用相同摘要与来源结构生成 brief，但不强制写 research.json/report.md。新资源可省略 metadata.id/created，脚本生成。更新草稿提供研究内容，现有 brief 的用户属性优先。

`originals` 每项为 `{"path":"本次输入绝对路径","note":"保存范围"}`。原始网页、提取正文或用户文件有副本时加入；下载失败则在来源/局限记录，不能把 URL 称为本地原件。

`assets` 每项为 `{"path":"本地图片绝对路径","name":"真实模型--01.png","model":"真实模型或unknown","origin":"author|user|generated","source":"原图URL或提供方式"}`。名称包含真实已知模型；不要从画风猜模型。已有 assets 下相对引用也须通过文件检查。需要效果图的生图提示词缺图时可以保留部分档案，但完成状态为待补；纯文本提示词不要求图片。

## research.json 与展示项

持久化研究对象包含 summary、analogy、use_when、prerequisites、limitations、sources、items，以及实际复制后的 assets 清单和 complete/partial 状态；不复制 brief 的收藏、标题或领域。

提示词额外记录 `prompt_kind: image|text|other`，根据实际输出形式选择；无法判断时先列分类待补。image 类型的效果图是必需产物，text/other 不强制图片。视频本身仍不摄入。

每个来源有唯一 id、label、location、kind、observed_at，note 说明它支持的判断。kind 可区分 official-doc、repository、local-measurement、user-input、author-example、generated 等。一次只读文档不等于已安装或实测。

每个 item 有唯一 id、name、kind、summary、description、source_ids，可带 use_when。提示词可用 `prompt` 文本保留和展示原始提示，不把解释性摘要当作原文。按类型增加：

| kind | 附加字段 | 含义 |
| --- | --- | --- |
| directory | size_bytes、size_note | 真实逻辑字节或 null，以及测量范围/未知原因 |
| tool | inputs、outputs | 工具输入输出的简短说明；不是已调用证明 |
| image | image、model、prompt | assets 内真实相对路径、实际模型/unknown，以及可获得的提示词原文 |
| article / capability | 通用字段 | 文章要点或一般能力 |

字节数未知用 null，不能写 0 冒充已测量。image 只指向包内安全 assets 路径，阅读页不从远程地址隐式加载图像。sources 可含真实 HTTP(S) 链接；本地原始路径只作文本追溯，不能生成伪可用链接。

## 派生物与处理记录

`report.md` 从 research 生成，保留原始提示词、类型专用说明、逐项依据和相对图片。网页读取同一份 Markdown，共用一套界面；手改报告按派生物冲突处理，用户自写内容放在 brief 的非生成区。`collections` 从 brief 属性生成，Obsidian 视图限定到资源 brief，避免把 original 里的旧 Markdown 当第二个资源。

`.atlas/catalog.json` 是可重建目录，不是资源属性真值。它保存资源 ID、相对位置、摘要、筛选字段、研究状态和可读文档路径。同步巡检比较当前应有目录与生成目录，不在每个资源写 indexed 标记。原件、Git、配置和备份不是网页可浏览文件；入口的实际可读范围见[浏览入口](browse.md)。

Obsidian 中直接打开 `collections/resources.base`。它根据 Base 自身所在位置定位资料库，支持库位于 vault 子目录；嵌入其他笔记或放在侧栏时，`this` 的指代会改变，不能把该视图原样当作嵌入模板。[Obsidian 官方语法说明](https://obsidian.md/help/bases/syntax)

受管理 Base 的冲突判断区分等价保存与视图修改。YAML 缩进、换行、引号和对象字段顺序，以及 `properties` 键、`views[].order` 中合法的 `note.` 属性简写可按等价处理；列表顺序、筛选和公式字符串、显示名称及其他视图配置参与完整比较。解析失败、重复键或属性别名碰撞仍保留冲突。

语义未变且无需更新视图时保留现有文件字节；新增或移除资源类型等需要更新视图时，先按既有流程保全当前版本。状态同时保存实际字节指纹与带版本的 Base 语义指纹。旧库只有字节指纹时，须先重建候选并核验与原指纹完全相同，才能自动识别等价保存；无法证明时按生成物冲突处理。规划、巡检与校验不直接刷新这些指纹，只有应用批准的计划才更新状态；执行前仍按字节检查计划是否过期。

处理记录保存身份、输入指纹、产物指纹和步骤结果。Git 提交只改变版本状态，不会把待补资源变完整。收藏变更触发展示刷新，原件变化触发研究候选，二者不得混为“重新摄入全部内容”。
