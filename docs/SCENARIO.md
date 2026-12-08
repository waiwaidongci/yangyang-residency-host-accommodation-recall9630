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

## 补录安置复核演示

对另一位库复演晚到入口更正：`python3 -m service --db state/backfill.sqlite3 demo --scenario fixtures/backfill-review.json`。情景为河岸院已住两晚的轮椅艺术家住到周五，另一位轮椅艺术家获批周五起住三周；今晚补录的记录确认河岸院入口一直是楼梯，钟楼屋与街尾房无台阶且都能到两个工作室，街尾房每天多走一刻钟。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-host-rooms` | `accepted` |
| 2 | `publish-host-catchment` | `version` |
| 3–5 | `recall-residency-hosts`、`open-residency-arrival`、`review-residency-arrival` | 艺术家一获批入住河岸院 |
| 6–8 | 同上三动作 | 艺术家二获批周五起住河岸院三周 |
| 9 | `review-placement-backfill` | 艺术家一已住夜晚保留，艺术家二迁往钟楼屋 |
| 10 | `review-placement-backfill` | 同一复核重试返回同一结果，不重复占用或搬迁 |
| 11 | `inspect-placement-review` | 接待组回看两人唯一可执行的住宿结果 |
| 12–13 | `inspect-claimed-slots` | 两个住宿窗口各只有一条占用 |
