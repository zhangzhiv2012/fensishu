# 枝江粉丝数据 · 每日自动采集

5 位 UP 主的 B 站粉丝数，每天北京时间 **23:53** 由 GitHub Actions（Linux）自动采集并提交到本仓库。
不再依赖任何第三方 UP 主发布封面，也不需要 OCR。

## 数据源

| 成员 | UID |
|---|---|
| 贝拉 | 672353429 |
| 嘉然 | 672328094 |
| 乃琳 | 672342685 |
| 心宜 | 3537115310721181 |
| 思诺 | 3537115310721781 |

- 主接口：`api.bilibili.com/x/relation/stat?vmid=UID` → `data.follower`（无需登录）
- 备用接口：全站用户搜索 `x/web-interface/search/type?search_type=bili_user`，结果里的 `fans` 字段
- 两个源都失败 → 整次运行失败、**不写文件**，历史数据不会被残缺记录污染

## 目录

```
.github/workflows/fans-daily.yml   # 定时任务：采集 + 提交
scripts/fetch_fans.py              # 采集脚本（纯标准库，无需依赖安装）
data/fans_history.csv              # 历史数据（UTF-8 BOM，Excel 可直接打开）
data/latest.json                   # 最近一次采集结果（给本地程序读，也可直接看）
```

CSV 列与旧版一致：`日期 + 每位成员(粉丝/涨粉/舰长/舰长变动) + 标题 + 封面`。
舰长数已不再采集（B 站关注数接口不提供），历史记录里的值保留不动。

## 首次启用

1. 在 GitHub 新建仓库（私有/公开都行），把本目录推上去：
   ```bash
   cd fans-daily
   git init -b main
   git add .
   git commit -m "init: 每日粉丝数据采集"
   git remote add origin git@github.com:你的账号/仓库名.git
   git push -u origin main
   ```
2. 仓库 **Settings → Actions → General → Workflow permissions** 选
   **Read and write permissions**（工作流需要 `contents: write` 才能把数据提交回来）。
3. 到 **Actions** 页面，选中「每日粉丝数据采集」，点 **Run workflow** 先手动跑一次验证。
4. 确认 `data/fans_history.csv` 多出当天的行、`data/latest.json` 更新，即完成。

> 定时任务只在**默认分支**上生效；改完 workflow 记得合并到默认分支。
> 仓库连续 60 天没有任何提交，GitHub 会自动停掉 schedule；本工作流每天都会提交
> `data/heartbeat.json`（含运行时间与耗时），不会触发这个限制。

## 触发方式

| 触发 | 说明 |
|---|---|
| `schedule` | 每天 15:53 UTC（23:53 北京时间） |
| `push`（`scripts/**`、`.github/workflows/**`）| 改了脚本或工作流就自动跑一次做验证；数据提交不匹配此路径，不会循环 |
| `workflow_dispatch` | 手动补跑，可指定日期或 dry-run |

每次运行会写 `data/heartbeat.json`：`last_run_utc` + `elapsed_seconds` + `trigger` + `run_id`。
数据没变化时也会因为 heartbeat 的时间戳而提交，顺便当仓库的「保活心跳」。

## Actions 额度（实测）

- 单次运行实测：**job 总耗时约 20 秒**（`scripts/fetch_fans.py` 本体 9 秒，其余是检出代码、装 Python、提交数据）。
  GitHub 计费规则是「每 job 按分钟向上取整，最少 1 分钟」，因此 **每次运行 = 1 分钟额度**。
- 每天 1 次：`1 × 30~31 = 每月约 30 分钟`。私有仓库免费额度是 **2000 分钟/月**，占用约 **1.5%**。
- 改成**公开仓库**则 Actions 完全不计额度。数据本身只是公开的粉丝数，公开也没问题。
- 精确用量在 GitHub 头像 → **Settings → Billing and plans → Actions** 看；单次运行时长的准确值在
  该次运行页面右上角 `Total duration`，`data/heartbeat.json` 里的 `elapsed_seconds` 也留了一份自查记录。
- 为了省额度：不要在脚本里加 `sleep`、不要给每个成员单独起 job、别加矩阵构建。当前实现已经是最省的一档。

## 时间与日期

- cron `53 15 * * *` = 北京时间 23:53。GitHub 免费 runner 在整点前后会有 5~30 分钟延迟，
  因此脚本把 **00:00–03:00（北京时间）的运行仍然记作前一天**，日期不会错位到第二天。
- 若发现经常跨零点，把 cron 改成 `45 15 * * *`（23:45）更稳。
- 手动补跑：`Run workflow` 时填 `date`（如 `2026-12-12`）即可覆盖指定日期的记录。

## 本地使用

本仓库由本地主项目（`D:\F\粉丝数`）的 `auto_card.py` 消费：`git pull` → 读最近两条记录
→ 算涨跌 → 用 Pillow 画数据卡 → 可选发到贴吧。命令见主项目 README。

## 常见问题

**Actions 报 `HTTP 412（B 站风控）`**
GitHub runner 是海外 IP，B 站的风控策略会波动。脚本已做：主站预热拿 `buvid3`、单接口重试 3 次（2s/4s/6s）、
失败自动换第二个接口。若仍连续失败，去 Actions 页面点一次 `Run workflow` 重跑即可；
长期不稳可把 `scripts/fetch_fans.py` 里的间隔 `time.sleep(1.5)` 调大，或改用自建 runner。

**某天缺记录**
不会补假数据。本地画图时会提示「最新数据距今 N 天」，卡片上会把涨跌标注成「较N日」而不是「较昨日」。

**要加/换 UP 主**
改 `scripts/fetch_fans.py` 顶部的 `MEMBERS`（名字, UID），CSV 列会随之新增；
旧的列不会自动删除，需要同时改 CSV 表头。
