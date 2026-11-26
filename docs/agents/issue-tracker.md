# GitHub Issues

规范、实现工单和 Wayfinder 决策单都发布到 [qwayo/resource-atlas 的 GitHub Issues](https://github.com/qwayo/resource-atlas/issues)。执行 `gh issue` 和 `gh label` 命令时加上 `--repo qwayo/resource-atlas`，明确指定目标仓库。

## 发布与读取

- 发布规范或工单用 `gh issue create --title "<标题>" --body-file "<正文文件>"`。正文文件使用 UTF-8。
- 读取工单用 `gh issue view <编号> --json number,title,body,state,labels,assignees,comments,author,createdAt,updatedAt,url`。
- 列出开放的工单用 `gh issue list --state open`，按需要加 `--label`、`--limit` 或调整 `--state`。
- 添加评论用 `gh issue comment <编号> --body-file "<评论文件>"`。结案时先评论处理结果，再用 `gh issue close <编号>` 关闭工单。
- 分诊时按[分诊标签映射](triage-labels.md)，用 `gh issue edit <编号> --add-label "<标签>"` 和 `--remove-label "<标签>"` 更新标签。

## 父子工单与阻塞关系

用 GitHub 原生子工单和依赖记录关系。以下关系写入命令适用于 `gh` 2.94 及以上版本。

- 创建子工单时加 `--parent <父单编号>`。关联已有工单用 `gh issue edit <父单编号> --add-sub-issue <子单编号>`。
- 创建工单时加 `--blocked-by <前置编号>,<前置编号>`。为已有工单添加依赖用 `gh issue edit <编号> --add-blocked-by <前置编号>`。
- 用 `gh issue view <编号> --json blockedBy` 查看前置工单。全部前置工单关闭后，当前工单才解除阻塞。

## 分诊入口

**PRs as a request surface: no.**

## Wayfinding operations

- 地图是带 `wayfinder:map` 标签的工单。正文记录目标、说明、已决事项和未决范围。
- 决策单是地图的子工单，按类型加 `wayfinder:research`、`wayfinder:prototype`、`wayfinder:grilling` 或 `wayfinder:task`。创建地图或决策单时用 `--label` 设置标签，首次用到的标签用 `gh label create <标签>` 补齐。
- 用 `gh api --paginate repos/qwayo/resource-atlas/issues/<地图编号>/sub_issues` 列出子单。按地图顺序选第一张开放、未被指派且已解除阻塞的决策单。
- 开始工作前，用 `gh issue edit <编号> --add-assignee '@me'` 认领决策单。
- 结案时评论答案并关闭决策单，再把结论概要和决策单链接追加到地图的 `Decisions so far`。
