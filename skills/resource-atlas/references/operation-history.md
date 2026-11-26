# 操作日志与执行备份

进入 setup、collect、update、reindex 等写入类维护任务时读取。浏览、检索、`validate` 和普通巡检为只读操作。需要记录巡检结果时使用 `inspect --log` 或传入当前任务标识。

## 一次管理任务

选定资料库后，在研究或维护开始时创建任务；这样来源读取失败、取消或尚未生成计划的研究也有记录。

```text
python <skill>/scripts/atlas.py task-start --library <库路径> --kind collect --summary "研究并收录指定资源"
```

保存返回的 `task_id`，该值标识一次用户管理任务，区别于批准某份文件计划的 `plan_id`。批量任务共用一个任务标识，各计划仍分别按已有授权范围核对。将任务标识传给本任务的 `apply`、`inspect` 或 `recycle-backups`：

```text
python <skill>/scripts/atlas.py apply --plan <plan.json> --approved <plan_id> --task-id <task_id>
python <skill>/scripts/atlas.py inspect --library <库路径> --task-id <task_id>
```

在当次请求内调用 `task-finish`。它校验本次实际变更涉及的资源和入口，写入任务摘要，并按库设置完成一次本地提交。`--outcome` 可用 `success`、`partial`、`failed`、`unchanged` 或 `cancelled`。使用 `--summary` 写清结果、失败原因和缺项。

```text
python <skill>/scripts/atlas.py task-finish --library <库路径> --task-id <task_id> --outcome success --summary "资源及来源已验证，入口已同步"
```

批量任务可用 `partial` 交付已校验且入口一致的部分。若某份计划已尝试写入但结果未核实，先用同一批准计划续跑，再收尾。Git 失败时重复原 `task-finish` 调用即可重试提交。直接运行未传任务标识的 `apply`，以该计划作为独立管理任务校验并收尾。完整研究仍在读取来源前创建任务，以保留来源不可用时的记录。

生成计划继续只写库外任务目录；`task-start` 仅建立已选资料库的管理记录，不授权任何资料改造。计划批准、输入指纹和用户内容保全规则见[计划与保全](plans.md)。

## 日志阅读与结果

每个管理任务有独立的 `.atlas/logs/tasks/<task_id>.md` 摘要。网页移入回收站和恢复的摘要在 `.atlas/logs/trash/`，也可在网页的「操作记录」查看。时区为 `Asia/Shanghai`。本地执行记录保存逐文件明细、备份回收、失败和续跑依据。旧的每日日志兼容读取，按日期查询时汇总为任务摘要。

```text
python <skill>/scripts/atlas.py log --library <库路径> --date 2026-11-16
python <skill>/scripts/atlas.py log --library <库路径> --task-id <task_id>
```

任务明细记录关键属性的前后值及文件操作。原始正文和完整差异从原件、报告及 Git 查看。外部修改记录发现时可核实的状态。

资源处理、Git 提交和备份回收分别报告。资源成功而 Git 失败时，资源不会自动回滚；重试按恢复记录进行。日志开始写入失败时不修改资料；执行中日志写入失败时停止后续修改，报告已完成步骤与日志缺失，并保留恢复材料。

自动提交包含本次档案、派生入口和独立摘要，Git 提交号及备份回收的实际结果存到本地执行记录。任务开始前同路径已有未提交的改动且无法安全归入本次范围时，档案和执行记录可继续保全，Git 结果提示待核对。其他准备好的暂存保持原样。推送仍需当次明确授权。

## 备份回收

资源内 `original/` 保存原始摄入材料，继续作为研究依据保留。被替换文件的执行前副本位于 `.atlas/backups/<plan_id>/replaced/`；它们与来源原件用途不同。

常规计划完成后检查本次备份：恢复记录确认已结束，并且 Git 可达提交中同一路径存在逐字节一致的内容，才回收该副本。收藏计划本身不触发回收，网页与命令行续跑均如此。未提交版本、Git 字节不一致、未结束计划、缺恢复记录或无法核实的内容继续保留。首次符合条件的收尾会同时集中核对历史备份；以后也可显式运行：

```text
python <skill>/scripts/atlas.py recycle-backups --library <库路径>
```

使用配置中的 `storage.recycle_root`，回收目录须在库外并且不能是库的祖先。当前 Windows 宿主未配置时使用 `%LOCALAPPDATA%\Resource Atlas\RecycleBin`；其他宿主未配置时保留备份并说明。按库名与唯一批次建目录，保留计划与原相对路径，并写 `manifest.json` 记录原路径、回收路径及 Git 恢复依据，不覆盖已有内容、不永久删除。日志包含回收结果；原始来源材料不在此回收范围内。

执行记录和停止记录不属于执行备份。已停止计划的记录持续阻止旧计划再次执行，不能随备份回收移除。停止日志或收藏请求交接尚未完成时，巡检会分别报告待收尾或待交接状态；这些状态不等同于资源需要重新写入。
