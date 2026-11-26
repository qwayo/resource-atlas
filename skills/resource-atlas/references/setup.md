# 初始化与调整

首次使用、修改配置或适配既有库时读取。配置保存在资料库 `.atlas/config.yaml`，分发技能中的默认模板只作为起点。

## 资料库位置登记

本机 `libraries.txt` 使用 UTF-8，每行一个资料库根目录的绝对路径。Windows 默认使用 `%LOCALAPPDATA%\Resource Atlas\libraries.txt`，其他平台默认使用 `${XDG_CONFIG_HOME:-~/.config}/resource-atlas/libraries.txt`。可用 `RESOURCE_ATLAS_CONFIG_DIR` 指定登记目录的绝对路径。空行会跳过，重复路径视为同一项。

```text
E:\Resources\工作资料
E:\Resources\个人阅读
```

运行 `python <skill>/scripts/atlas.py libraries` 查看已登记的根目录、库名与配置状态。`configured` 表示配置可读取，完整健康检查使用选定库的 `inspect` 和 `validate`。路径失效或配置损坏会在对应项中显示，其他库仍可单独使用。

定位顺序为显式 `--library`、当前目录及祖先中的库、位置文件里的唯一登记项。有多个登记项时，按用户指定的名称或路径匹配；同名或目标尚未明确时列出名称和路径供选择。后续命令都传选定的 `--library`。`RESOURCE_ATLAS_HOME` 已退出选库流程。

setup 的初始化计划应用成功后，脚本自动把根目录追加到位置文件。登记失败会返回具体原因，修复后重试同一份 apply 即可补登。已有库可以用 `python <skill>/scripts/atlas.py libraries --add <库路径>` 登记。用户也可直接编辑位置文件，移除某行即取消该位置的登记。

旧版在技能目录保存 `libraries.txt`。本机位置文件尚未创建时，新版仍可读取同一安装目录里的旧文件。改用 `npx skills` 前，从新版脚本执行以下命令，将当前安装的旧登记合并到本机配置目录，再用 `libraries` 确认库名和路径。可以重复执行，旧文件会保留。

```text
python -X utf8 "<新版技能>/scripts/atlas.py" libraries --migrate "<旧安装目录>/libraries.txt"
python -X utf8 "<新版技能>/scripts/atlas.py" libraries
```

每个库的配置、处理记录、资源和索引都随该库保存。本机位置文件只登记根目录。

## 发现与推荐

1. 获取用户指定的库路径；已有配置就先读。只读查看顶层目录、代表性 brief/文章属性、Git 状态与当前宿主工具。不要因发现一个文章目录就默认取得迁移授权。
2. 区分需要人决定的偏好与可查事实。目录存在、工具是否可用由 Agent 查；领域边界、预算和迁移范围由用户定。每轮提出当前可决定的项并给推荐，已确认的全局约定直接沿用。
3. 按[工具路由](tool-routing.md)给出各能力的首选与备用。脚本 doctor 只能查本地运行依赖；连接器与技能可用性必须从当前宿主核实，不能把配置字符串当工具已安装证明。

首次 setup 只问仍未确定的项目：库位置；领域归属与既有结构；需要改变的工具偏好；新生图模型与预算；Git 自动本地提交是否开启；需要使用 Obsidian 时的库名。默认领域按功能、类型多选、fav 布尔、标准研究深度、简单文章轻量、不自动提交、不自动生图。默认不预建大量空领域。

若用户坚持按来源或其他规则分类，解释推荐边界与代价，按用户最终明确选择保存覆盖项，不偷偷迁回推荐结构。

## 配置与计划

将推荐配置写到任务目录的 YAML。字段起点为 `assets/default-config.yaml`；用实际可调用的工具标识替换抽象能力名，缺项留待配置或给出降级。`storage.temp_root` 与 `storage.recycle_root` 按宿主约定选择；不复制当前开发机器路径到所有用户配置。

网页配置集中在 `viewer`：`port` 是本机端口，`page_size` 控制列表每页数量，`obsidian_vault` 为空时只提供网页阅读与路径。采用模板默认值即可；只有端口占用或用户偏好不符时调整。服务只绑定本机，远程部署另需授权。

```text
python <skill>/scripts/atlas.py init-plan --library <库路径> --config <候选配置.yaml> --out <任务目录/plan.json> --html <任务目录/plan.html>
```

已有目录和新库使用同样的预览原则。复杂结构调整用黑白计划 HTML 显示现状、目标、每项影响和冲突；简单工具设置变更用文字差异即可。目录迁移与资源接管要列出逐资源计划，保留原件；不要把 init-plan 的配置写入当作资源已整理。

按[计划与保全](plans.md)取得批准后应用，再检查 config、根 README/INDEX、网页入口与 Git 的实际状态，并核对返回的 `registration`。按[浏览入口](browse.md)提供启动方式；已有旧版报告需要单独的迁移计划，初始化不代表已转换它们。交付本机登记文件和本库配置的实际路径。

完成条件：配置可读、路径和能力可解释、批准范围已落实；未安装工具或未迁移资源如实标明。配置文件不是凭据仓库，只保存工具与安全凭据引用，不写密钥。
