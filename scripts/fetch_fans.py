#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""每日采集「枝江」5 位 UP 主的 B 站粉丝数，写入 data/fans_history.csv。

与旧的「封面 OCR」方案相比：直接读 B 站关注数接口，不依赖任何人投稿，
也没有 OCR 误差。

设计要点：
  * 纯标准库（urllib），GitHub Actions 的 ubuntu-latest 上不需要 pip install。
  * 主数据源 api.bilibili.com/x/relation/stat（无需登录），
    失败时退回全站用户搜索接口（搜索结果里的 fans 字段同样是实时粉丝数）。
  * 任何一位 UP 主取不到 → **每 30 秒整轮重试，默认不限次数直到成功**
    （`--retry-wait` / `--max-wait-minutes` 可调）；重试只补失败的那几位，
    并且每次换一套新 cookie 重新预热，412 风控更容易过。
  * 最终仍有成员失败才整次失败、不写文件，避免残缺数据污染历史。
  * 数据日期按北京时间（UTC+8）计算：定时任务若被 GitHub 延迟到零点之后，
    00:00–03:00 的运行仍记作「前一天」，避免日期错位。

用法：
  python scripts/fetch_fans.py                 # 采集并写入（失败自动重试）
  python scripts/fetch_fans.py --dry-run       # 只打印，不写文件
  python scripts/fetch_fans.py --date 2026-12-12
  python scripts/fetch_fans.py --max-wait-minutes 30   # 最多等 30 分钟就放弃
"""

import argparse
import csv
import http.cookiejar
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, time as dtime, timedelta, timezone

CST = timezone(timedelta(hours=8))
# 收盘采样窗口（北京时间）：当天 23:00 → 次日 05:00。
# 只有窗口内采到的值才算「收盘值」；窗口外（白天）的迟到定时任务一律不写数据。
# 实测 GitHub 自家 schedule 会迟到 6~7 小时（23:50 的点 06:46 才跑），
# 放进来就会把早盘值写进当天历史，并反复覆盖。
SETTLE_END_HOUR = 5
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
CSV_PATH = os.path.join(DATA_DIR, "fans_history.csv")
LATEST_JSON = os.path.join(DATA_DIR, "latest.json")

# 顺序即卡片展示顺序
MEMBERS = [
    ("贝拉", 672353429),
    ("嘉然", 672328094),
    ("乃琳", 672342685),
    ("心宜", 3537115310721181),
    ("思诺", 3537115310721781),
]

COLUMNS = ["日期"]
for _name, _ in MEMBERS:
    COLUMNS += [f"{_name}粉丝", f"{_name}涨粉", f"{_name}舰长", f"{_name}舰长变动"]
COLUMNS += ["标题", "封面", "采集时间"]

RELATION_URL = "https://api.bilibili.com/x/relation/stat"
SEARCH_URL = "https://api.bilibili.com/x/web-interface/search/type"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://space.bilibili.com/",
}


class CollectError(RuntimeError):
    """采集失败：调用方据此退出，且不写文件。"""


def make_session():
    """返回 (opener, cookiejar)。带上 cookie 能显著降低被风控的概率。"""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    return opener, jar


def warm_up(opener, jar, tries: int = 3) -> None:
    """访问主站拿 buvid3 cookie。失败不致命，只提示。"""
    for attempt in range(tries):
        try:
            req = urllib.request.Request("https://www.bilibili.com/", headers=HEADERS)
            with opener.open(req, timeout=20) as resp:
                resp.read(2048)
            if any(c.name == "buvid3" for c in jar):
                print("[预热] 已获得 buvid3 cookie", flush=True)
                return
            print(f"[预热] 未拿到 buvid3（{attempt + 1}/{tries}），重试…", flush=True)
        except Exception as exc:  # noqa: BLE001 - 网络异常都只提示
            print(f"[预热] 访问主站失败：{type(exc).__name__}: {exc}（{attempt + 1}/{tries}）", flush=True)
        time.sleep(2)
    print("[预热] 未拿到 buvid3，继续尝试（可能遇到风控）", flush=True)


def request_json(opener, url: str, params: dict, label: str, retries: int = 3):
    """GET 一个 JSON 接口，失败重试；全部失败返回 None。"""
    query = url + ("?" + urllib.parse.urlencode(params) if params else "")
    last = ""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(query, headers=HEADERS)
            with opener.open(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            last = f"HTTP {exc.code}" + ("（B 站风控）" if exc.code == 412 else "")
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
        if attempt + 1 < retries:
            wait = 2 * (attempt + 1)
            print(f"  [重试] {label} 第 {attempt + 1}/{retries} 次失败：{last}，等待 {wait}s", flush=True)
            time.sleep(wait)
    print(f"  [失败] {label}：{last}", flush=True)
    return None


def follower_via_relation(opener, mid: int, retries: int = 3):
    """主数据源：x/relation/stat → data.follower。"""
    data = request_json(opener, RELATION_URL, {"vmid": mid}, f"relation/stat({mid})", retries)
    if not isinstance(data, dict) or data.get("code") != 0:
        return None
    follower = (data.get("data") or {}).get("follower")
    return follower if isinstance(follower, int) and follower > 0 else None


def follower_via_search(opener, name: str, mid: int, retries: int = 2):
    """备用数据源：用户搜索接口，结果里的 fans 即实时粉丝数。"""
    data = request_json(
        opener, SEARCH_URL,
        {"search_type": "bili_user", "keyword": name, "page": 1},
        f"search(bili_user:{name})", retries,
    )
    if not isinstance(data, dict) or data.get("code") != 0:
        return None
    for item in ((data.get("data") or {}).get("result") or []):
        if item.get("mid") == mid:
            fans = item.get("fans")
            return fans if isinstance(fans, int) and fans > 0 else None
    return None


def collect(opener, retries: int, names=None):
    """返回 ({成员: 粉丝数}, {成员: 失败原因})。

    ``names`` 非空时只采指定成员（重试轮次只补失败的那几个，不重复骚扰已成功的）。
    """
    wanted = set(names) if names else None
    targets = [(name, mid) for name, mid in MEMBERS if wanted is None or name in wanted]
    values, errors = {}, {}
    for index, (name, mid) in enumerate(targets):
        if index:
            time.sleep(1.5)  # 温和间隔，避免短时间内连续请求
        print(f"[采集] {name}（mid={mid}）…", flush=True)
        follower = follower_via_relation(opener, mid, retries)
        if follower is None:
            print(f"  [回退] {name} 改用用户搜索接口", flush=True)
            follower = follower_via_search(opener, name, mid, max(2, retries - 1))
        if follower is None:
            errors[name] = "两个数据源都取不到粉丝数"
            continue
        print(f"  [OK] {name} = {follower:,}", flush=True)
        values[name] = follower
    return values, errors


def in_settle_window(now) -> bool:
    """是否在收盘采样窗口内：当天 23:00 → 次日 05:00（北京时间）。"""
    return now.hour >= 23 or now.hour < SETTLE_END_HOUR


def resolve_date(override: str, now=None):
    """数据日期：--date 优先；否则按北京时间，次日 05:00 前采到的归到前一天。"""
    if override:
        return datetime.strptime(override, "%Y-%m-%d").date()
    now = now or datetime.now(CST)
    if now.hour < SETTLE_END_HOUR:
        print(f"[日期] 运行时间 {now:%H:%M}（北京时间）在零点后，记作前一天的数据", flush=True)
        return (now - timedelta(days=1)).date()
    return now.date()


def detect_newline(path: str) -> str:
    """沿用原文件的换行符，避免 Linux 写回时整文件 diff。"""
    try:
        with open(path, "rb") as handle:
            head = handle.read(65536)
        return "\r\n" if b"\r\n" in head else "\n"
    except OSError:
        return "\r\n"


def load_rows(path: str):
    if not os.path.exists(path):
        return [], list(COLUMNS)
    with open(path, "r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        rows = [dict(row) for row in reader]
        fieldnames = list(reader.fieldnames or COLUMNS)
    return rows, fieldnames


def save_rows(path: str, rows: list, fieldnames: list) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    newline = detect_newline(path)
    rows = sorted(rows, key=lambda row: (row.get("日期") or ""))
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator=newline)
        writer.writeheader()
        for row in rows:
            writer.writerow({key: row.get(key, "") for key in fieldnames})


def previous_fans(rows: list, date_str: str) -> dict:
    """取每位成员「上一条早于 date_str 的记录」的粉丝数（用于算涨粉）。"""
    prev = {}
    earlier = sorted(
        (row for row in rows if (row.get("日期") or "") and row["日期"] < date_str),
        key=lambda row: row["日期"],
        reverse=True,
    )
    for name, _ in MEMBERS:
        key = f"{name}粉丝"
        for row in earlier:
            raw = str(row.get(key) or "").strip()
            if raw:
                try:
                    prev[name] = int(float(raw))
                except ValueError:
                    pass
                break
    return prev


def sanity_warnings(values: dict, prev: dict) -> list:
    """与上一条记录对比，异常跳变只告警不拦截（可能是真实事件）。"""
    warnings = []
    for name, follower in values.items():
        before = prev.get(name)
        if not before:
            continue
        gap = follower - before
        if abs(gap) > max(5000, before * 0.03):
            warnings.append(f"{name} 与上一条记录相比变化 {gap:+,}（{before:,} → {follower:,}），请留意")
    return warnings


def build_row(rows: list, fieldnames: list, date_str: str, values: dict, prev: dict) -> dict:
    existing = next((row for row in rows if row.get("日期") == date_str), {})
    row = {key: existing.get(key, "") for key in fieldnames}
    row["日期"] = date_str
    for name, _ in MEMBERS:
        if name not in values:
            continue
        row[f"{name}粉丝"] = values[name]
        before = prev.get(name)
        row[f"{name}涨粉"] = values[name] - before if before is not None else ""
    day = datetime.strptime(date_str, "%Y-%m-%d")
    row["标题"] = existing.get("标题") or f"{day.month}月{day.day}日枝江粉丝数据"
    row["封面"] = existing.get("封面", "")
    # 真实采样时刻：涨跌是「两条记录的差」，采样时刻跑偏了差值就不准，
    # 所以每次都如实记下来，事后能一眼看出哪天采早了/采晚了。
    row["采集时间"] = datetime.now(CST).isoformat(timespec="seconds")
    return row


def print_summary(date_str: str, row: dict) -> None:
    bar = "-" * 48
    print(f"\n{bar}\n  {date_str} 枝江粉丝数据\n{bar}", flush=True)
    for name, _ in MEMBERS:
        fans = row.get(f"{name}粉丝")
        delta = row.get(f"{name}涨粉")
        if fans in ("", None):
            print(f"  {name}：缺失", flush=True)
            continue
        tail = f"（{'+' if int(delta) >= 0 else ''}{int(delta):,}）" if delta not in ("", None) else ""
        print(f"  {name}：粉丝数 {int(fans):,}{tail}", flush=True)
    print(bar, flush=True)


def write_latest(date_str: str, row: dict, prev: dict) -> None:
    payload = {
        "data_date": date_str,
        "updated_at": datetime.now(CST).isoformat(timespec="seconds"),
        "members": [
            {
                "name": name,
                "mid": mid,
                "follower": int(row[f"{name}粉丝"]) if row.get(f"{name}粉丝") not in ("", None) else None,
                "delta": (int(row[f"{name}粉丝"]) - prev[name]) if (name in prev and row.get(f"{name}粉丝") not in ("", None)) else None,
            }
            for name, mid in MEMBERS
        ],
    }
    with open(LATEST_JSON, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def write_summary(path: str, date_str: str, row: dict) -> None:
    """写 GitHub Actions 运行页面的摘要（Markdown）。"""
    if not path:
        return
    lines = [f"### 粉丝数据采集 {date_str}", ""]
    for name, _ in MEMBERS:
        fans = row.get(f"{name}粉丝")
        delta = row.get(f"{name}涨粉")
        if fans in ("", None):
            lines.append(f"- {name}：缺失")
            continue
        tail = f"（{int(delta):+,}）" if delta not in ("", None) else ""
        lines.append(f"- {name}：{int(fans):,}{tail}")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


def already_settled(target_date) -> str | None:
    """该日期是否已有「收盘后」的采集记录；有则返回采集时间，否则 None。

    GitHub 偶尔会把 schedule 事件整个丢掉（不是失败，是没有运行），所以除了
    主定时点，还在 00:20 / 01:20（北京时间）各补一次。补的那两次靠这里判断：
    当天若已在 [23:00, 次日 05:00) 之间采过，说明收盘值已拿到，直接退出，
    不会用凌晨的数据把收盘值覆盖掉。
    """
    try:
        with open(LATEST_JSON, encoding="utf-8") as handle:
            payload = json.load(handle)
        if payload.get("data_date") != target_date.isoformat():
            return None
        at = datetime.fromisoformat(str(payload.get("updated_at") or ""))
        if at.tzinfo is None:
            at = at.replace(tzinfo=CST)
        at = at.astimezone(CST)
        window_start = datetime.combine(target_date, dtime(23, 0), tzinfo=CST)
        window_end = datetime.combine(target_date + timedelta(days=1), dtime(SETTLE_END_HOUR, 0), tzinfo=CST)
        if window_start <= at < window_end:
            return at.isoformat(timespec="minutes")
        return None
    except (OSError, ValueError, TypeError):
        return None


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

    parser = argparse.ArgumentParser(description="采集 5 位 UP 主的 B 站粉丝数")
    parser.add_argument("--date", default=None, help="数据日期 YYYY-MM-DD（默认按北京时间自动判断）")
    parser.add_argument("--csv", default=CSV_PATH, help="历史 CSV 路径")
    parser.add_argument("--dry-run", action="store_true", help="只打印结果，不写任何文件")
    parser.add_argument("--retries", type=int, default=3, help="单个接口重试次数（默认 3）")
    parser.add_argument("--retry-wait", type=int, default=30,
                        help="有成员没取到时，等多少秒再整轮重试（默认 30）")
    parser.add_argument("--max-wait-minutes", type=int, default=0,
                        help="最多重试多少分钟；0 = 不限，直到成功（默认 0，只受 job 超时限制）")
    parser.add_argument("--summary", default=None, help="额外把结果写成 Markdown（GitHub Actions 摘要用）")
    parser.add_argument("--skip-settled", action="store_true",
                        help="若该日期已有收盘后的记录（23:00 之后采的）就直接跳过，不做无谓请求")
    parser.add_argument("--force", action="store_true", help="配合 --skip-settled，忽略跳过判断强制采集")
    args = parser.parse_args()

    date = resolve_date(args.date)
    date_str = date.isoformat()
    print(f"[开始] 数据日期 {date_str}，目标 {len(MEMBERS)} 位 UP 主", flush=True)

    now = datetime.now(CST)
    if not args.date and not args.force and not in_settle_window(now):
        print(
            f"[跳过] 当前 {now:%m-%d %H:%M}（北京时间）不在收盘采样窗口 "
            f"23:00–次日 {SETTLE_END_HOUR:02d}:00 内，本次不采集、不写任何数据。"
            "（GitHub schedule 迟到时不会再把盘中值记成收盘值；确需手动采集请显式加 --date YYYY-MM-DD）",
            flush=True,
        )
        if args.summary:
            with open(args.summary, "w", encoding="utf-8") as handle:
                handle.write(f"### 跳过采集（窗口外）\n\n运行时间 {now:%m-%d %H:%M}（北京时间）"
                             f"不在收盘采样窗口 23:00–次日 {SETTLE_END_HOUR:02d}:00 内，"
                             "本次未请求 B 站、未写数据。\n")
        return 0

    if args.skip_settled and not args.force:
        settled_at = already_settled(date)
        if settled_at:
            print(f"[跳过] {date_str} 已有收盘采集记录（{settled_at}），本次不重复采集", flush=True)
            if args.summary:
                with open(args.summary, "w", encoding="utf-8") as handle:
                    handle.write(f"### 跳过采集\n\n{date_str} 已有收盘数据（{settled_at}），"
                                 f"本次为兜底触发，未重复请求 B 站。\n")
            return 0

    rows, fieldnames = load_rows(args.csv)
    prev = previous_fans(rows, date_str)
    if prev:
        print(f"[基线] 上一条记录：" + "、".join(f"{k} {v:,}" for k, v in prev.items()), flush=True)
    else:
        print("[基线] 没有更早的记录，涨粉将留空", flush=True)

    started = time.monotonic()
    opener, jar = make_session()
    warm_up(opener, jar)
    values, errors = collect(opener, args.retries)

    # ── 有成员失败就整轮重试，默认不限轮数，直到全部取到 ──
    rounds = 0
    while errors:
        if args.max_wait_minutes:
            left = args.max_wait_minutes * 60 - (time.monotonic() - started)
            if left <= 0:
                print(f"[重试] 已等满 {args.max_wait_minutes} 分钟，放弃本次采集", flush=True)
                break
        rounds += 1
        left_text = ("不限" if not args.max_wait_minutes
                     else f"剩余 {int(left // 60)} 分 {int(left % 60)} 秒")
        print(f"\n[重试] 第 {rounds} 轮：{'、'.join(errors)} 未取到，"
              f"{args.retry_wait} 秒后重试（{left_text}）…", flush=True)
        time.sleep(args.retry_wait)
        # 换一套新 cookie 再试：412 多半是风控/身份问题，换 buvid 更容易过
        opener, jar = make_session()
        warm_up(opener, jar, tries=2)
        retried, errors = collect(opener, args.retries, names=list(errors))
        values.update(retried)

    elapsed = int(time.monotonic() - started)
    if rounds and not errors:
        print(f"[重试] 共 {rounds} 轮后全部取到，累计用时 {elapsed} 秒", flush=True)

    if errors:
        print("\n[失败] 以下 UP 主没有取到数据，本次不写入任何文件：", flush=True)
        for name, reason in errors.items():
            print(f"  - {name}：{reason}", flush=True)
        print(f"[建议] 已连续重试 {rounds} 轮、用时 {elapsed} 秒仍失败（多为 B 站风控 HTTP 412）。"
              "稍后手动重跑 workflow 即可。", flush=True)
        return 1

    for warning in sanity_warnings(values, prev):
        print(f"[警告] {warning}", flush=True)

    row = build_row(rows, fieldnames, date_str, values, prev)
    print_summary(date_str, row)

    if args.dry_run:
        print("[dry-run] 未写入文件", flush=True)
        return 0

    replaced = any(existing.get("日期") == date_str for existing in rows)
    rows = [existing for existing in rows if existing.get("日期") != date_str]
    rows.append(row)
    save_rows(args.csv, rows, fieldnames)
    write_latest(date_str, row, prev)
    write_summary(args.summary, date_str, row)
    print(f"\n[完成] {'覆盖' if replaced else '新增'} {date_str} 记录 → {args.csv}", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CollectError as exc:
        print(f"[失败] {exc}", flush=True)
        sys.exit(1)
