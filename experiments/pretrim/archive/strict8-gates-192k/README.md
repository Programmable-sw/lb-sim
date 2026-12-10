# Strict8 192 KiB 门控封存

本目录保存 2026-12-02 配对实验使用的模型源码、每对 NIC 的路径随机键、Strict8 驱动和两个回放入口。生成模型时使用的源码替换已落实到文件。两种门控共享 MMU、传输与负载。运行入口固定为 OPS + DCTCP-v、32+32 Strict8、入口 α=1/16、192 KiB 提前量、1 μs 轮询及 1 μs 读取延迟。

|入口|触发和退出|
|---|---|
|Egress|观察到目标出口暂停时安装绝对水线 max(0, 最小入口 PG 余量 − 192 KiB)。新包完整入队将越线时裁剪。观察到出口恢复后关闭。|
|Ingress-XON|观察到暂停且关联 PG 达到动态 XOFF − 192 KiB 时开启。所有关联 PG 严格低于动态 XOFF − 224 KiB 后关闭。|

从本目录运行。回放参数依次为策略、seed、NIC56 消费速率和二进制路径。

```sh
sha256sum -c SHA256SUMS
./build.sh /tmp/frozen-gates
./replay.sh Egress 41 200 /tmp/frozen-gates > /tmp/egress.log
./replay.sh Ingress-XON 41 200 /tmp/frozen-gates > /tmp/ingress-xon.log
```

[历史逐点结果](../../results/strict8-beta-1us/RESULTS.csv)保留原 CC 标签。后续比较使用独立目录。
