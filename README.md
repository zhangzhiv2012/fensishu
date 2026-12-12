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
> 仓库连续 60 天没有任何提交，GitHub 会自动停掉 schedule；本工作流每天提交数据，不会触发。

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
