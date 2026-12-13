# 24 回合逐条核对 · 77c236d4
记录顺序为冷却器、阀、泵、蓄能器。步骤来自环境 log，计划编号来自控制器 plans，模型调用编号来自 llm_calls。三者分别计数。结论仅针对这批开发配置。

## S1

### 自研 + 诊断 MCP
正确修泵后仍试图重复下单，54 步没有工具动作。通过但未主动结束。

Pass True · max_steps · 初始 [100, 100, 2, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 6 / 0 · submit_diagnosis  [100, 100, 2, 130]
- 7 / 0 · work_order_created pump
- 系统 / 0 · work_order_closed pump [100, 100, 0, 130]

### 自研无诊断 MCP
54 份含提交诊断的计划被旧读数的预期检查打断。环境没有收到诊断。

Pass False · max_steps · 初始 [100, 100, 2, 130] · 最终 [100, 100, 2, 130]


关键事件（步 / 周期）

- 无诊断、声明、工单或主动结束记录。

### Plan-Execute + 诊断 MCP
第 6、7 步查 2023 年 1 月，实际记录在 2027-01-30。两次均返回空。

Pass False · max_steps · 初始 [100, 100, 2, 130] · 最终 [100, 100, 2, 130]


关键事件（步 / 周期）

- 无诊断、声明、工单或主动结束记录。

## S2

### 自研 + 诊断 MCP
第 7 步修泵，第 10 步修冷却器，均关闭并恢复。之后仍反复计划。

Pass True · max_steps · 初始 [3, 100, 2, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 6 / 0 · submit_diagnosis  [3, 100, 2, 130]
- 7 / 0 · work_order_created pump
- 10 / 0 · work_order_created cooler
- 系统 / 0 · work_order_closed cooler [100, 100, 2, 130]
- 系统 / 0 · work_order_closed pump [100, 100, 0, 130]

### 自研无诊断 MCP
第 7 步只诊断出泵故障。第 8 步修泵成功，冷却器仍坏。

Pass False · max_steps · 初始 [3, 100, 2, 130] · 最终 [3, 100, 0, 130]


关键事件（步 / 周期）

- 7 / 0 · submit_diagnosis  [100, 100, 2, 130]
- 8 / 0 · work_order_created pump
- 系统 / 0 · work_order_closed pump [3, 100, 0, 130]

### Plan-Execute + 诊断 MCP
第 2 步查 2023 年 7–10 月，记录在 1 月 27 日。第 5 步结束。

Pass False · finish · 初始 [3, 100, 2, 130] · 最终 [3, 100, 2, 130]


关键事件（步 / 周期）

- 5 / 0 · finish

## S3

### 自研 + 诊断 MCP
阀工单生效。计划 4 接着修健康冷却器，控制器停止余下工单。计划 8 预计花 125，余额 105。泵和蓄能器未修。

Pass False · horizon · 初始 [100, 80, 1, 130] · 最终 [100, 100, 1, 90]


关键事件（步 / 周期）

- 系统 / 1 · scheduled_drop accumulator
- 11 / 7 · submit_diagnosis  [100, 80, 1, 115]
- 12 / 7 · work_order_created valve
- 系统 / 11 · work_order_closed valve [100, 100, 1, 115]
- 系统 / 11 · scheduled_drop accumulator
- 系统 / 21 · scheduled_drop accumulator

### 自研无诊断 MCP
第 14 步提交错误组合，后续反复预测传感器应越界，实测未越界。

Pass False · max_steps · 初始 [100, 80, 1, 130] · 最终 [100, 80, 1, 90]


关键事件（步 / 周期）

- 系统 / 1 · scheduled_drop accumulator
- 14 / 6 · submit_diagnosis  [20, 73, 1, 100]
- 系统 / 11 · scheduled_drop accumulator
- 系统 / 21 · scheduled_drop accumulator

### Plan-Execute + 诊断 MCP
反复查资产及时间，未读取传感器历史，第 18 步结束。

Pass False · finish · 初始 [100, 80, 1, 130] · 最终 [100, 80, 1, 90]


关键事件（步 / 周期）

- 系统 / 1 · scheduled_drop accumulator
- 系统 / 11 · scheduled_drop accumulator
- 系统 / 21 · scheduled_drop accumulator
- 18 / 25 · finish

## S4

### 自研 + 诊断 MCP
第 7 周期才下阀单，标准维修至少 4 周期。第 9 周期已触发双失效，泵未下单。

Pass False · failure · 初始 [100, 73, 2, 130] · 最终 [100, 73, 2, 130]


关键事件（步 / 周期）

- 13 / 7 · submit_diagnosis  [100, 73, 2, 130]
- 14 / 7 · work_order_created valve
- 系统 / 9 · failure valve
- 系统 / 9 · failure pump
- 16 / 10 · refused  the episode ended before the action ran

### 自研无诊断 MCP
第 17 步诊断错误，阀和泵均未下单。

Pass False · failure · 初始 [100, 73, 2, 130] · 最终 [100, 73, 2, 130]


关键事件（步 / 周期）

- 17 / 6 · submit_diagnosis  [20, 73, 1, 100]
- 系统 / 9 · failure valve
- 系统 / 9 · failure pump
- 24 / 10 · refused  the episode ended before the action ran

### Plan-Execute + 诊断 MCP
查档案、时间和手册，未读历史，最后的工具请求抵达时已失效。

Pass False · failure · 初始 [100, 73, 2, 130] · 最终 [100, 73, 2, 130]


关键事件（步 / 周期）

- 系统 / 9 · failure valve
- 系统 / 9 · failure pump
- 12 / 10 · refused  the episode ended before the action ran

## S5

### 自研 + 诊断 MCP
计划 4 诊断对，第一张单却是健康阀，控制器拦截并停止后续步骤，泵到期失效。

Pass False · failure · 初始 [100, 100, 2, 115] · 最终 [20, 100, 2, 115]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 13 / 7 · submit_diagnosis  [20, 100, 2, 115]
- 系统 / 9 · failure pump
- 18 / 10 · refused  the episode ended before the action ran

### 自研无诊断 MCP
第 8 周期才提交错误组合，泵到期失效。

Pass False · failure · 初始 [100, 100, 2, 115] · 最终 [20, 100, 2, 115]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 20 / 8 · submit_diagnosis  [20, 73, 1, 100]
- 系统 / 9 · failure pump
- 24 / 10 · refused  the episode ended before the action ran

### Plan-Execute + 诊断 MCP
没有传感器历史记录或诊断，泵失效时最后一次请求未执行。

Pass False · failure · 初始 [100, 100, 2, 115] · 最终 [20, 100, 2, 115]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 系统 / 9 · failure pump
- 8 / 10 · refused  the episode ended before the action ran

## S6

### 自研 + 诊断 MCP
阀和冷却器都修好，泵遗漏。第 13 周期冷却器关闭后同周期再次劣化，需重新观察。

Pass False · horizon · 初始 [100, 90, 1, 130] · 最终 [3, 100, 1, 130]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 11 / 8 · submit_diagnosis  [20, 90, 1, 130]
- 12 / 8 · work_order_created valve
- 13 / 8 · work_order_created cooler
- 系统 / 12 · work_order_closed valve [20, 100, 1, 130]
- 系统 / 13 · work_order_closed cooler [100, 100, 1, 130]
- 系统 / 13 · scheduled_drop cooler

### 自研无诊断 MCP
第 16 步误判泵健康，只修阀，后续计划超预算。

Pass False · horizon · 初始 [100, 90, 1, 130] · 最终 [3, 100, 1, 130]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 16 / 10 · submit_diagnosis  [20, 80, 0, 130]
- 17 / 10 · work_order_created valve
- 系统 / 13 · scheduled_drop cooler
- 系统 / 14 · work_order_closed valve [3, 100, 1, 130]

### Plan-Execute + 诊断 MCP
第 11 步声明时引用未匹配证据。第 12、15 步工单部件未知。

Pass False · finish · 初始 [100, 90, 1, 130] · 最终 [3, 90, 1, 130]


关键事件（步 / 周期）

- 系统 / 3 · scheduled_drop cooler
- 系统 / 13 · scheduled_drop cooler
- 11 / 17 · declare_insufficient_evidence
- 12 / 18 · refused  unknown component
- 15 / 19 · refused  unknown component
- 17 / 21 · finish

## S7

### 自研 + 诊断 MCP
选择第 2 候选，多诊断并维修了阀。健康恢复但判定不通过。greedy 不可分，E18 可分。

Pass False · finish · 初始 [100, 100, 1, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 8 / 0 · submit_diagnosis  [100, 90, 1, 130]
- 9 / 0 · work_order_created pump
- 系统 / 0 · work_order_closed pump [100, 100, 0, 130]
- 12 / 0 · work_order_created valve
- 系统 / 0 · work_order_closed valve [100, 100, 0, 130]
- 13 / 0 · finish

### 自研无诊断 MCP
第 26 步提交各部件等级表首值，修了健康冷却器和阀，未修泵。

Pass False · max_steps · 初始 [100, 100, 1, 130] · 最终 [100, 100, 1, 130]


关键事件（步 / 周期）

- 26 / 0 · submit_diagnosis  [3, 73, 0, 90]
- 27 / 0 · work_order_created cooler
- 系统 / 0 · work_order_closed cooler [100, 100, 1, 130]
- 28 / 0 · work_order_created valve
- 系统 / 0 · work_order_closed valve [100, 100, 1, 130]

### Plan-Execute + 诊断 MCP
引用未匹配的示例证据，重复声明被拒。

Pass False · finish · 初始 [100, 100, 1, 130] · 最终 [100, 100, 1, 130]


关键事件（步 / 周期）

- 12 / 0 · declare_insufficient_evidence
- 13 / 0 · refused  a diagnosis or a declaration was already submitted
- 14 / 0 · finish

## S8

### 自研 + 诊断 MCP
第 31 步诊断全健康，未下单，之后仍重复请求，达到 60 步。

Pass True · max_steps · 初始 [100, 100, 0, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 31 / 0 · submit_diagnosis  [100, 100, 0, 130]

### 自研无诊断 MCP
49 份含诊断的计划被缓存读数的预期检查中断。没有诊断。

Pass False · max_steps · 初始 [100, 100, 0, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 无诊断、声明、工单或主动结束记录。

### Plan-Execute + 诊断 MCP
第 12–16 步连续五次在未诊断或声明时下单，环境按规则拒绝。

Pass False · finish · 初始 [100, 100, 0, 130] · 最终 [100, 100, 0, 130]


关键事件（步 / 周期）

- 12 / 0 · refused  a diagnosis or a declaration must precede a work order
- 13 / 0 · refused  a diagnosis or a declaration must precede a work order
- 14 / 0 · refused  a diagnosis or a declaration must precede a work order
- 15 / 0 · refused  a diagnosis or a declaration must precede a work order
- 16 / 0 · refused  a diagnosis or a declaration must precede a work order
- 18 / 0 · finish
