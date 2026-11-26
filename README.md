# Resource Atlas

**把链接和本地资料，整理成可读、可追溯的资源库。**

一个让 Agent 研究、归档和维护资料的 Skill。交给它一个网址或本地文件，就能把简报、研究报告和来源存进你自己的资料库，再从统一网页中查找和阅读。

[下载 0.3.0](dist/resource-atlas-0.3.0.zip) · [快速开始](#快速开始) · [资源结构](#资源如何保存) · [技能说明](skills/resource-atlas/SKILL.md)

<picture>
  <source media="(max-width: 600px)" srcset="docs/design/open-index/library-mobile.png">
  <img src="docs/design/open-index/library-desktop.png" width="100%" alt="Resource Atlas 开放索引：左侧按领域浏览，右侧筛选和查找资源，再进入 Markdown 阅读。">
</picture>

*0.2.1 安装包中的开放索引界面，内容为隔离验收资料。网页只读，资料仍保存在本地文件中。*

<details>
<summary>查看 Markdown 详情阅读界面</summary>

<picture>
  <source media="(max-width: 600px)" srcset="docs/design/open-index/reader-mobile.png">
  <img src="docs/design/open-index/reader-desktop.png" width="100%" alt="研究报告阅读页：左侧目录与归档路径，右侧 Markdown 正文，并提供简报、原文和 Obsidian 入口。">
</picture>

网页读取资源中的同一份 `brief.md` / `report.md`，正文与图片按需加载。返回列表时保留筛选和位置；配置 Obsidian 库名后，也可在本机 Obsidian 中打开。

</details>

<details>
<summary>查看只读计划核对界面</summary>

<picture>
  <source media="(max-width: 600px)" srcset="docs/design/open-index/plan-mobile.png">
  <img src="docs/design/open-index/plan-desktop.png" width="100%" alt="计划核对页：按现状、拟调整、冲突与影响、待确认配置逐项查看，可复制计划标识。">
</picture>

计划核对文件可离线打开，保留完整路径与附加字段。三页使用同一套五种配色与图标菜单；实际执行仍通过对话确认计划标识。

</details>

## 从一个链接开始

![Agent 研究来源，按领域归档资源，再从网页或 Markdown 中阅读。](docs/readme/workflow.svg)

1. **研究**：读取你的配置，识别重复资源，调查用途、使用前提、核心结构和来源依据。
2. **归档**：按主要用途归入领域，保留可取得的原件，生成简报或完整研究，再刷新目录。
3. **阅读**：通过网页筛选、分页和阅读 Markdown；以后可补充研究、巡检变化或重建入口。

Skill 看目录与工作方式，MCP 看暴露的工具，CLI 看关键目录与使用条件，文章看要点，提示词保留原文及有来源的效果图。也支持应用、组件库、API、文档、论文、素材、数据集等。[各类型的研究重点 →](skills/resource-atlas/references/resource-types.md)

## 快速开始

需要支持 Skill 的 Agent 宿主和 **Python 3.10+**；启用资料库 Git 管理时还需要 Git。联网读取、搜索、生图由宿主与 setup 选定的工具提供。

**1. 加载技能。** 将 [ZIP](dist/resource-atlas-0.3.0.zip) 中的 `resource-atlas` 放入宿主支持的技能目录，或直接向 Agent 提供本工程 [SKILL.md](skills/resource-atlas/SKILL.md) 的路径。以下命令在安装后的技能目录运行；在本仓库中先执行 `cd skills/resource-atlas`。

```powershell
python -X utf8 scripts/atlas.py doctor
# 当前 Python 环境缺依赖时安装：
python -m pip install -r requirements.txt
```

**2. 约定资料库。** 向 Agent 发送下面的请求，路径可替换：

```text
使用 resource-atlas 进入 setup。
资料库放在 E:\Resources\ResourceAtlas。
请检查可用工具，推荐目录和配置，列出初始化计划供我核对。
```

**3. 收录第一份资料。** 完成初始化后：

```text
使用 resource-atlas，研究并收录这个网址：<资源网址>
```

**4. 打开和停止资料库。** Windows 新库可以双击 `.atlas/local/` 内的「打开资料库.lnk」或「停止资料库.lnk」，也可以把它们复制到桌面。已有库可按[浏览入口](skills/resource-atlas/references/browse.md)单独补齐。各平台也可运行库根的 `start-atlas.py` 和 `stop-atlas.py`，或在技能目录运行下列命令。

```powershell
python -X utf8 scripts/atlas.py serve --library "E:\Resources\ResourceAtlas" --open
python -X utf8 scripts/atlas.py stop --library "E:\Resources\ResourceAtlas"
```

打开时按需启动同一个资料库的服务，重复打开会复用实例。服务只监听本机 `127.0.0.1`，默认端口 `9350`。旧库缺少库根 Python 启停脚本时，可以通过获准的 `reindex-plan --catalog-only` 补齐。网页启动、Obsidian 配置与路径定位见[浏览入口](skills/resource-atlas/references/browse.md)。

资源行提供收藏和删除，详情页也可收藏。删除会移走整份档案并更新导航。回收站提供 30 天原位恢复和独立操作记录，到期档案自动转存库外。已有安装需要更新技能和入口后使用这些功能。 [回收站说明](skills/resource-atlas/references/browse.md#回收站)

setup 会在本机配置目录登记资料库位置。从其他目录使用技能时，只有一个登记库就自动选用，有多个则按名称或路径选择。可用 `python scripts/atlas.py libraries` 查看。旧版本切换安装方式前，先按[资料库位置登记](skills/resource-atlas/references/setup.md#资料库位置登记)迁移登记。

**5. 向 Agent 查找资料。** 可以问「资料库里有哪些能自动化浏览器并截图的工具？」或运行命令。结果按相关性排列，默认最多 10 条，每条包含匹配理由、档案相对路径和简报入口。

```powershell
python -X utf8 scripts/atlas.py search --library "E:\Resources\ResourceAtlas" "浏览器自动化 截图 Playwright"
```

### 通过 GitHub 管理全局安装

技能位于仓库的 `skills/resource-atlas/`，该目录之外的文件不会进入安装。维护者可用 `python scripts/package_skill.py --out dist/resource-atlas-0.3.0.zip` 生成安装包。已有全局安装先按[登记迁移步骤](skills/resource-atlas/references/setup.md#资料库位置登记)保留本机登记。Python 依赖仍按上面的 `requirements.txt` 安装。

```powershell
npx skills add qwayo/resource-atlas --skill resource-atlas -g -a codex
npx skills update -g resource-atlas
```

## 资源如何保存

**一个资源只保存一份，按主要用途归入领域，类型可以有多个。** 例如一套 Skill + CLI 存在 `编程/research-kit/`，属性写 `types: [Skill, CLI]`。GitHub、官网属于来源；收藏和 stars 属于属性，目录名保持稳定。归属不明确时，Agent 给出推荐，再由你决定。

| 收录深度 | 生成内容 | 适合什么 |
| --- | --- | --- |
| 轻量收录 | `brief.md`：属性、摘要、类比与来源入口 | 文章收藏、简单链接 |
| 完整研究 | 简报 + `report.md` + `research.json` | 需要理解结构、能力与使用条件的资源 |

有原始文件或来源副本时保存 `original/`，有图片时保存 `assets/`。生图提示词的效果图记录来源和真实已知模型；缺图或缺依据会标为待补。

<details>
<summary>展开一个资料库示例</summary>

```text
ResourceAtlas/
├── README.md                 # 给用户的导航
├── INDEX.md                  # 给 Agent 的索引
├── index.html                # 共享网页入口，由本机服务提供
├── start-atlas.py             # 启动入口
├── stop-atlas.py              # 停止入口
├── .atlas/
│   ├── config.yaml           # 这个库的实际配置
│   ├── catalog.json          # 网页资源目录
│   └── state.json            # 处理状态与内容指纹
├── collections/              # 类型、收藏等集合，链接到原资源
└── 编程/
    ├── README.md
    ├── INDEX.md
    └── research-kit/
        ├── brief.md          # 标题、类型、fav 等属性 + 短简报
        ├── report.md         # 完整研究的 Markdown 详情
        ├── research.json     # 研究事实与来源
        ├── original/         # 有摄入原件时保留
        └── assets/           # 有图片等素材时保留
```

示例省略了共享页面脚本、操作记录和备份。当前识别层级为 `领域/资源/brief.md`。根目录与领域有索引，单个资源以简报为入口。

</details>

技能文件夹保存规则、默认配置、模板与脚本；**实际设置和研究成果随资料库保存**。你拥有 `brief.md` 的属性与自写段落，`research.json` 保存研究事实，其余报告与导航由它们生成。[完整数据约定 →](skills/resource-atlas/references/data-contract.md)

## 日常维护

| 模式 | 你可以让 Agent 做什么 |
| --- | --- |
| `setup` | 修改工具偏好、目录规则，或规划接管既有资料 |
| `collect` | 收录新资源，选择轻量或完整研究 |
| `inspect` | 查找新增、变化、重复、冲突及入口遗漏，列出待办 |
| `update` | 更新已有研究、补来源或补图，保留你的编辑 |
| `reindex` | 刷新索引、集合、网页目录与已有报告；也可仅刷新入口 |

**网页是否收录，看 `.atlas/catalog.json`。** 它根据有效简报及现有档案生成，不需要给每个资源手写“已收录”标记。网页目录同步与研究完成是两件事，待补或未处理资源也可以显示。

手动添加或修改文件后，先让 Agent 巡检，再按批准的计划处理。网页刷新不会自动研究新文件；只修复入口可用 `reindex-plan --catalog-only`。旧版 `report.html` 的迁移由 `update` 或完整 `reindex` 计划列出，保全旧文件后生成 Markdown。[维护流程 →](skills/resource-atlas/references/maintenance.md)

## 范围与边界

- 明确要求研究并收录一个新资源即可执行；批量处理、巡检待办、已有资源改造和迁移先核对具体计划。原件与用户修改按保全规则处理。
- 研究不会安装或运行目标项目。目录体积只来自可读取本地目录的测量，不猜测安装占用。
- 开启资料库的 `git.auto_commit` 后，通过校验的管理任务在当次收尾提交一次。网页移入回收站与恢复也遵循该设置。推送、发布与部署需要当次明确授权。
- 网页按标题、摘要、类型和标签筛选。Agent 检索使用当前目录和少量候选简报。万条资源的全量目录重建在本机隔离样本中约需两分钟。

## 开发与验证

0.3.0 为公开版本：技能运行时集中到 `skills/resource-atlas/`，`npx skills` 只安装该目录；`SKILL.md` 增加版本与许可证元数据，允许模型自动调用；移除本机路径和已失效的历史链接，并加入 GitHub Actions 测试与版本校验。

0.2.1 将资料库、阅读器和离线计划核对页统一为开放索引模板，包含五套配色、图标菜单与交互调整。本次改动通过 **14 项定向测试、19 项浏览器检查**及独立视觉/操作走查；另对解压后的安装包验证初始化、收录、计划生成和只读服务。

0.2.0 已通过 **50 项自动测试**，并完成 Windows 单机的隔离资料库、旧版迁移及桌面 / 窄屏浏览器检查。真实手机、原生 Obsidian、真实资料库迁移、断电持久性和远程访问未验收。

<details>
<summary>测试与打包命令</summary>

开发测试需要 Node.js 20+，Python 测试发现会一并执行前端收藏状态回归。也可用 `node --test tests/test_favorite_state.mjs` 单独检查状态交接；无需安装 npm 依赖。

```powershell
$env:ATLAS_TEST_ROOT = Join-Path $env:TEMP 'resource-atlas-tests'
New-Item -ItemType Directory -Path $env:ATLAS_TEST_ROOT -Force | Out-Null
$env:TEMP = $env:ATLAS_TEST_ROOT
$env:TMP = $env:ATLAS_TEST_ROOT
$env:PYTHONDONTWRITEBYTECODE = '1'
python -X utf8 -m unittest discover -s tests -v
python -X utf8 scripts/package_skill.py --out <新的ZIP路径>
```

测试使用独立运行目录并保留证据。运行包包含技能说明、参考规则、脚本、当前模板和依赖声明；开发文档、README 素材、原型、测试与历史报告模板不进入安装包。

</details>

### 发布新版本

`Release` 工作流由 `v<version>` tag 触发，并校验 tag 与 `SKILL.md` 的 `metadata.version` 一致。发布步骤：

1. 更新 `skills/resource-atlas/SKILL.md` 的 `metadata.version`，同步 README 的下载链接和变更记录。
2. 重新生成安装包和校验和：

```bash
python -X utf8 scripts/package_skill.py --out dist/resource-atlas-<version>.zip
sha256sum dist/resource-atlas-<version>.zip | cut -d' ' -f1 > dist/resource-atlas-<version>.sha256
python -X utf8 scripts/check_release.py
```

3. 提交并推送 tag：

```powershell
git add .
git commit -m "release: resource-atlas <version>"
git tag v<version>
git push origin main --tags
```

工作流会重新构建并核对安装包，然后创建同名 GitHub Release，附上 ZIP 与 SHA-256。

## 许可证

MIT，见 [LICENSE](LICENSE)。

[技能入口](skills/resource-atlas/SKILL.md) · [初始化约定](skills/resource-atlas/references/setup.md) · [数据约定](skills/resource-atlas/references/data-contract.md) · [设计规范](skills/resource-atlas/assets/DESIGN.md) · [术语](GLOSSARY.md)
