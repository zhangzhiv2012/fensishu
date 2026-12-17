# Cloudflare Worker：准点触发采集（可选，但强烈建议）

GitHub 的 `schedule` 是**尽力而为**：高峰期会延迟，负载足够高时会**整个丢弃**——
丢弃不报错、不留运行记录（2026-12-12 就发生过一次，`event=schedule` 累计 0 次）。
这份 Worker 用 Cloudflare 的 Cron 在 23:50 准点调一次 `workflow_dispatch` API，
把「等 GitHub 想起来」换成「我主动敲它」。

GitHub 自带的 `schedule` 已于 2026-12-17 **全部移除**（实测迟到 4~7 小时，23:50 的点 06:46 才跑，
会把早盘值写成收盘值），Cloudflare Worker 的 Cron 是唯一的自动触发器。
脚本只认每天 23:50–23:59 这一个采样窗口，窗口外即使被触发也会直接跳过（不请求、不写文件）。

## 一、生成 GitHub Token（细粒度）

1. GitHub → 右上头像 → **Settings** → 左侧最下 **Developer settings**
2. **Personal access tokens** → **Fine-grained tokens** → **Generate new token**
3. 填写：
   - Token name：`fensishu-trigger`
   - Expiration：建议 1 年（到期前记得换，token 过期是最常见的"突然不触发"原因）
   - Resource owner：`zhangzhiv2012`
   - Repository access：**Only select repositories** → 只选 `fensishu`
   - Permissions → **Repository permissions** → 找到 **Actions** → 设为 **Read and write**
     （只加这一项就够，其它全部保持 No access）
4. 生成后**立刻复制**（页面只显示一次）

## 二、建 Worker（网页版，不用装 wrangler）

1. 打开 <https://dash.cloudflare.com/> → 左侧 **Workers & Pages** → **Create** → **Workers** → **Start with Hello World**
2. 名称填 `fensishu-trigger` → **Deploy**
3. 点 **Edit code**，把 `trigger-worker.js` 的内容整份粘进去，覆盖原来的示例
4. 右上 **Deploy**

## 三、存两个变量

Worker 页面 → **Settings** → **Variables and Secrets** → **Add**：

| 名称 | 类型 | 值 |
|---|---|---|
| `GITHUB_TOKEN` | **Secret** | 第 1 步复制的 token |
| `CRON_SECRET` | **Secret**（可选） | 自己随便定一个字符串，用于手动触发时校验 |

加完点 **Deploy** 生效。

## 四、加定时

Worker 页面 → **Settings** → **Triggers** → **Cron Triggers** → **Add Cron Trigger**：

```
50 15 * * *
```

（UTC 15:50 = 北京时间 23:50。Cloudflare 的 cron **只认 UTC**，没有时区参数。）

**只加这一条**，不要加备份时间点（如 `10 16 * * *`）：采集脚本只认 23:50–23:59，
其他时刻触发会被跳过、不写数据，加了只是多余运行。

## 五、立刻测一次

**先做只读探针（不触发采集）**，确认「Cloudflare 能出网 + token 有权限」：

```
https://fensishu-trigger.<你的子域>.workers.dev/?key=<你设的 CRON_SECRET>&dry=1
```

返回 `{"ok": true, "status": 200, "reason": "dry-probe", "dispatched": false}` 就是通了。
`status` 401 → token 失效；403 → Actions 权限没给 Read and write；404 → CRON_SECRET 填错。

**再做真实触发**（去掉 `&dry=1`）：

```
https://fensishu-trigger.<你的子域>.workers.dev/?key=<你设的 CRON_SECRET>
```

返回 `{"ok": true, "status": 204, "dispatched": true}`，同时 Actions 页面会立刻多出一条
`event=workflow_dispatch` 的运行。

> 注意：在 23:50–23:59 之外点这一步，Actions 会多出一条运行记录，但采集脚本会直接跳过、
> 不写任何数据（不会产生盘中值）。所以任何时间测都安全。

## 六、命令行方式（可选）

装了 Node 的话也可以全用 wrangler：

```bash
cd fans-daily/cloudflare
npx wrangler@latest login
npx wrangler@latest secret put GITHUB_TOKEN     # 粘贴 token
npx wrangler@latest secret put CRON_SECRET      # 可选
npx wrangler@latest deploy
```

`wrangler.toml` 里已经写好了 cron。

## 排查

| 现象 | 原因 |
|---|---|
| 返回 401 | token 没填对，或细粒度 token 没勾 **Actions: Read and write** |
| 返回 404 | 仓库名/工作流文件名写错，或 token 没有该仓库权限 |
| 返回 422 | `ref` 分支不存在（应为 `main`） |
| 204 但 Actions 没记录 | 极罕见；去 Actions 页面刷新一次，或检查 workflow 是否被禁用 |
| 某天完全没跑 | 先看 Worker 的 **Logs**（`Workers Logs`）里当天有没有 `[ok]` |
