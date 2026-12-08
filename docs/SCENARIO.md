# 艺术驻地合作主家的接待能力的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`recall-residency-hosts` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-host-rooms` | `accepted` |
| 2 | `publish-host-catchment` | `version` |
| 3 | `record-host-confirmation` | `event` |
| 4 | `recall-residency-hosts` | `status`、`version` |
| 5 | `open-residency-arrival` | `state`、`sequence` |
| 6 | `record-host-confirmation` | `event` |
| 7 | `recheck-proposal` | `validity` |
| 8 | `review-residency-arrival` | HTTP 409 |
| 9 | `recall-residency-hosts` | `status` |
| 10 | `record-host-confirmation` | `event` |
| 11 | `recall-residency-hosts` | `status` |
| 12 | `open-residency-arrival` | `state` |
| 13 | `review-residency-arrival` | `state`、`sequence` |
| 14 | `review-residency-arrival` | `state`、`sequence` |
