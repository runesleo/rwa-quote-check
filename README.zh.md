# RWA Quote Check

[English](README.md) · [打开可交互演示](https://runesleo.github.io/rwa-quote-check/)

比较两笔代币化资产报价前，先核对代币身份、计价单位和报价时间。本项目参加 CoinMarketCap API Hackathon 的 Real World Assets 赛道。

## 三个可复现案例

- **黄金单位**。CGO 和 PAXG 的每枚报价之比为 31.05 倍。换成每金衡盎司纯金后，可并排查看 3,625.76 美元和 3,619.13 美元。两笔缺逐代币时间，演示暂缓计算报价差。
- **NVDA 重名**。同一代码对应两个 CMC ID，用 40685 可查到准确标的。
- **同刻黄金**。另一份快照中的 PAXG 和 XAUt 有相同时间戳。演示计算该时点的报价差为 5.46 个基点。

## 运行与核验

直接打开 `demo.html` 可离线运行。命令行需要 Python 3.9 或更高版本。

```sh
python3 rwa_quote_check.py compare CGO PAXG
python3 -m unittest -v
```

若 `quote_evidence.json` 无法读取或格式有误，命令行和页面生成器会输出一行错误信息后退出，MCP 会返回工具错误。价格缺失或无效时，系统会标记 `missing_token_price`，不计算价格比和报价差。

可选的 MCP 接入见[英文说明](README.md)。页面的 **Source and calculation** 展示端点、时间及回包哈希。正式 RWA 端点与 Keyless 快照的来源分别记在[实测报告](proof/verified-run.md)中。

CoinMarketCap RWA 端点让底层资产编号和多条代币编号能在一次查询里对照。RWA 回放没有逐代币报价时间，系统会标出缺失并暂缓比价。示例内置的是历史实测切片，网页、CLI 和 MCP 复跑均走本地数据。
