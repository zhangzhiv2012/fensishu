/**
 * fensishu-trigger —— 用 Cloudflare Worker 的 Cron 准点触发 GitHub Actions
 *
 * 为什么需要它：
 *   GitHub 的 `schedule` 事件是"尽力而为"，高峰期会延迟甚至整个丢弃，
 *   而丢弃不报错、不留运行记录，看起来就像"昨天没运行"。
 *   改为由 Cloudflare 的 Cron 准点调用 workflow_dispatch API —— 这是"请求"，
 *   不是"排队等调度"，可靠性高一个数量级。
 *
 * 需要的两个环境变量：
 *   GITHUB_TOKEN  必填，细粒度 PAT，仅勾选本仓库 + Repository permissions → Actions: Read and write
 *   CRON_SECRET   选填，设了之后可以用浏览器 GET /?key=xxx 手动触发一次（方便测试）
 */

const OWNER = "zhangzhiv2012";
const REPO = "fensishu";
const WORKFLOW = "fans-daily.yml";
const REF = "main";

async function dispatch(env, reason, inputs) {
  const url = `https://api.github.com/repos/${OWNER}/${REPO}/actions/workflows/${WORKFLOW}/dispatches`;
  const payload = inputs ? { ref: REF, inputs } : { ref: REF };
  const res = await fetch(url, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "Content-Type": "application/json",
      "User-Agent": `fensishu-trigger-worker (${reason})`,
    },
    body: JSON.stringify(payload),
  });

  // GitHub 成功时返回 204 No Content，没有响应体
  const detail = res.status === 204 ? "" : (await res.text()).slice(0, 300);
  return { ok: res.ok, status: res.status, reason, detail };
}

export default {
  // Cron 触发：wrangler.toml 或后台里配置的时间点
  async scheduled(controller, env, ctx) {
    const result = await dispatch(env, `cron:${controller.cron}`);
    if (result.ok) {
      console.log(`[ok] 已触发 workflow_dispatch（${result.reason}）`);
    } else {
      console.error(`[fail] ${JSON.stringify(result)}`);
    }
  },

  // 手动触发 + 自检：GET /?key=<CRON_SECRET>
  //   加 &dry=1 只验证「Cloudflare 能连上 GitHub、token 有权限」，不真的触发采集
  async fetch(request, env) {
    const url = new URL(request.url);
    if (!env.CRON_SECRET || url.searchParams.get("key") !== env.CRON_SECRET) {
      return new Response("not found\n", { status: 404 });
    }

    let result;
    if (url.searchParams.get("dry") === "1") {
      // 只读一次 workflows 列表：能读通说明 token 有效、Actions 权限在、出网正常
      const res = await fetch(
        `https://api.github.com/repos/${OWNER}/${REPO}/actions/workflows`,
        {
          headers: {
            Authorization: `Bearer ${env.GITHUB_TOKEN}`,
            Accept: "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "fensishu-trigger-worker (probe)",
          },
        },
      );
      const detail = res.ok ? "" : (await res.text()).slice(0, 300);
      result = { ok: res.ok, status: res.status, reason: "dry-probe", detail, dispatched: false };
    } else if (url.searchParams.get("mode") === "dry") {
      // 真调用 dispatch，但让那次运行只打印不写文件（workflow 的 dry_run 输入）
      // 用来验证「Cloudflare → GitHub 能叫醒工作流」，又不会多出一条盘中值
      // 注意：GitHub API 的 inputs 值必须是字符串，传布尔会被拒（422）
      result = {
        ...(await dispatch(env, "manual-dry", { dry_run: "true" })),
        dispatched: true,
        note: "已触发一次 dry_run 运行：会出现在 Actions 里，但不会写入任何数据",
      };
    } else {
      result = { ...(await dispatch(env, "manual")), dispatched: true };
    }

    return new Response(JSON.stringify(result, null, 2) + "\n", {
      status: result.ok ? 200 : 502,
      headers: { "content-type": "application/json; charset=utf-8" },
    });
  },
};
