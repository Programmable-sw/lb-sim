# 流大小分布与负载生成

[WebSearch](WebSearch.txt) 和 [AliStorage](AliStorage2019.txt) 沿用 [HPCC 的流量分布文件](https://github.com/alibaba-edu/High-Precision-Congestion-Control/tree/9f4be2a9ead8a90e8bf732c66bd758c00e58e5be/traffic_gen)。两列分别为流大小（字节）和累积百分比。

| 分布 | 平均大小 | 中位数 | P95 | P99 |
|---|---:|---:|---:|---:|
| WebSearch | 1,711,250 B | 73,077 B | 8,571,429 B | 23,333,333 B |
| AliStorage | 40,870 B | 6,340 B | 93,037 B | 1,293,927 B |

每个源按独立指数间隔发起流，均匀选择自身以外的目的，从 CDF 线性插值得到 Payload 字节数。启动负载按每个活跃源的期望 Payload 速率除以 400 Gbit/s 计算。包头、ACK 和重传另占链路带宽。同等字节负载下，AliStorage 的期望流数约为 WebSearch 的 42 倍。

生成器使用独立随机种子，保留小数纳秒，收录生成窗口左闭右开区间内的到达。它与 HPCC 的流量模型一致，随机调用和时间取整方式不同。128 卡、每 Leaf 16 卡的拓扑中，若只启用连续的一小段 NIC 编号，流量可能全部落在同一 Leaf。
