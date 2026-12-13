# 枝江粉丝数据 · 每日自动采集

5 位 UP 主的 B 站粉丝数，每天北京时间 **23:50** 由 GitHub Actions（Linux）自动采集并提交到本仓库。
不再依赖任何第三方 UP 主发布封面，也不需要 OCR。
**有成员取不到就每 30 秒重试一次，默认不限轮数直到全部成功**（详见「重试策略」）。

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
| `schedule` | 每天 15:50 UTC（23:50 北京时间） |
| `push`（`scripts/**`、`.github/workflows/**`）| 改了脚本或工作流就自动跑一次做验证；数据提交不匹配此路径，不会循环 |
| `workflow_dispatch` | 手动补跑，可指定日期或 dry-run |

每次运行会写 `data/heartbeat.json`：`last_run_utc` + `elapsed_seconds` + `trigger` + `run_id`。
数据没变化时也会因为 heartbeat 的时间戳而提交，顺便当仓库的「保活心跳」。

## Actions 额度（美元口径，实测）

GitHub 现在不再按「免费分钟数」算，而是每个账户每月给一笔**美元算力额度**：
GitHub Free = **$12/月**（Pro / Team $18，Enterprise Cloud $300）。不同 runner 按不同费率从这笔钱里扣。

| runner | 费率 |
|---|---|
| `ubuntu-slim`（Linux 1 核） | $0.002/分钟 |
| `ubuntu-latest`（Linux 2 核，本项目用这个） | **$0.006/分钟** |
| `windows-latest` | $0.010/分钟 |
| `macos-latest` | $0.062/分钟 |

仍在生效的规则：**每个 job 的分钟数向上取整，最少 1 分钟**。所以哪怕只跑 20 秒，也扣 1 分钟。

本项目的实测账：

- `scripts/fetch_fans.py` 本体 **9 秒**（`data/heartbeat.json` 的 `elapsed_seconds`），
  加上检出代码、装 Python、提交数据，job 总耗时约 **20 秒** → 取整计 **1 分钟**。
- 单次成本 = `1 分钟 × $0.006` = **$0.006**。
- 每天 1 次 → 每月 **30~31 次 ≈ $0.18**，占 $12 额度的 **约 1.5%**。
  换算回免费分钟数：$12 够跑约 2,000 次（每天一次能用 5 年多）。
- 改成**公开仓库**则标准 runner 完全不计费（$0）。数据只是公开的粉丝数，公开也安全。
  本仓库现已设为公开，实测该次运行的计时 API 返回
  `{"UBUNTU":{"total_ms":0,"jobs":1}}` —— **计费 0 毫秒**，而 `run_duration_ms = 21000`（21 秒只是时长记录）。
  也就是这一仓库不会从账号的 $12 共享额度里扣任何钱。
- 没有 artifact / cache 产生，不占那 500 MB 制品额度。

省钱的注意点（当前实现已经做到）：不要加 `sleep` 拖时间、不要给每个成员单独起 job（每 job 各自算整数分钟）、
不要用矩阵构建、能 `ubuntu-slim` 就别用 Windows/macOS。

查账位置：GitHub 头像 → **Settings → Billing and plans → Actions**；
单次运行的准确计费在该次运行页面底部的 `Billable time` / `Total duration`。

## 时间与日期

- 主定时点 `50 15 * * *` = 北京时间 23:50。GitHub 免费 runner 在整点前后会有 5~30 分钟延迟，
  因此脚本把 **00:00–03:00（北京时间）的运行仍然记作前一天**，日期不会错位到第二天。
- **两次兜底**：`20 16 * * *`（00:20）、`20 17 * * *`（01:20）。
  GitHub 的 `schedule` 事件**偶尔会被整个丢弃**——不报错、不产生任何运行记录，
  看起来就像"昨天没运行"（2026-12-12 就发生过一次，`event=schedule` 累计 0 次）。
  兜底点带 `--skip-settled`：若该日期已在 `[23:00, 次日 05:00)` 之间采过，
  直接跳过、不请求 B 站，所以不会用凌晨数据覆盖收盘值，也不会白占 runner。
- 判断依据是 `data/latest.json` 的 `data_date` 与 `updated_at`，不依赖运行历史。
- 手动补跑：`Run workflow` 时填 `date`（如 `2026-12-12`）；若提示"已有收盘数据"，
  勾选 `force` 强制重采。

## 重试策略

任何一位 UP 主没取到（多为 B 站风控 HTTP 412），脚本不会立刻失败，而是：

1. 等 **30 秒**；
2. **换一套新 cookie** 重新预热（412 常和 buvid 身份有关，换一次更容易过）；
3. 只重试**失败的那几位**，已成功的不再重复请求；
4. 回到第 1 步，直到 5 位全部取到。

默认 **不限轮数**（`--max-wait-minutes 0`），数据日期在脚本启动时就已定好，
所以哪怕重试到 00:30 成功，记的仍是前一天的数据，不会错位。

最后一道墙是 job 的 `timeout-minutes: 350`：极端情况下 B 站整夜不可用，
运行会在约 5 小时 50 分后被 GitHub 掐断并标记失败（公开仓库不计费）。
若想更早收工，可给脚本加 `--max-wait-minutes 120`（最多等 2 小时）。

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
