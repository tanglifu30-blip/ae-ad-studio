"""只读汇总最近两周的匿名日计数。默认读取本地 JSON，显式 --remote 才运行 Wrangler。"""
import argparse
from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
CODES = ROOT / "plugins/ae-ad-studio/skills/ae-ad-studio/scripts/feedback-codes.json"
VERSION = re.compile(r"0\.(?:7\.[1-9][0-9]?|8\.2|(?:9|10|11)\.(?:0|[1-9][0-9]?))")
KINDS = {"error": "错误", "dissatisfied": "不满意", "revision": "修改偏好", "resolved": "已解决"}
DATABASE = "ae-ad-studio-feedback"
SQL = (
    "SELECT day,v,kind,topic,n FROM daily "
    "WHERE (v GLOB '0.7.[1-9]' OR v GLOB '0.7.[1-9][0-9]' OR v = '0.8.2' "
    "OR v GLOB '0.9.[0-9]' OR v GLOB '0.9.[1-9][0-9]' "
    "OR v GLOB '0.10.[0-9]' OR v GLOB '0.10.[1-9][0-9]' "
    "OR v GLOB '0.11.[0-9]' OR v GLOB '0.11.[1-9][0-9]') "
    "AND day BETWEEN date('now','-13 days') AND date('now')"
)


def query_remote(wrangler=None, config=None):
    """Use only an existing local executable and its administrator's authentication."""
    program = wrangler or shutil.which("wrangler") or shutil.which("wrangler.js")
    if not program:
        raise OSError("Wrangler unavailable")
    executable = Path(program).resolve(strict=True)
    command = [str(executable)]
    if executable.suffix.lower() in (".js", ".cjs", ".mjs"):
        node = shutil.which("node")
        if not node:
            raise OSError("Node unavailable")
        command.insert(0, node)
    command.extend(["d1", "execute", DATABASE, "--remote", "--command", SQL, "--json",
                    "--profile", "ae-ad-studio"])
    if config:
        command.extend(["--config", str(Path(config).resolve(strict=True))])
    # Windows routes batch files through cmd.exe even with shell=False.
    if executable.suffix.lower() in (".cmd", ".bat") and any(
        re.search(r'[%!"&|<>^\r\n]', arg) for arg in command
    ):
        raise ValueError("Use the Node entry point")
    result = subprocess.run(
        command, stdin=subprocess.DEVNULL, capture_output=True, timeout=90, check=True,
        env={**os.environ, "WRANGLER_SEND_METRICS": "false", "CI": "true"},
    )
    return json.loads(result.stdout)


def rows(data):
    """Accept a bare REST row array or Wrangler's single SELECT result."""
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict) and "results" in data[0]:
        data = data[0]
    if isinstance(data, dict) and data.get("success", True) is True:
        data = data.get("results")
    if not isinstance(data, list):
        raise ValueError("Invalid query result")
    for row in data:
        if not isinstance(row, dict) or "results" in row or "success" in row:
            raise ValueError("Invalid row")
        yield row


def summarize(data, today=None):
    today = today or datetime.now(timezone.utc).date()
    topics = json.loads(CODES.read_text(encoding="utf-8-sig"))
    first = today - timedelta(days=13)
    split = today - timedelta(days=6)
    previous, current = Counter(), Counter()
    older_versions, newer_versions = Counter(), Counter()
    invalid = 0
    for row in rows(data):
        try:
            version = VERSION.fullmatch(row["v"])
            if not version:
                continue
            day = date.fromisoformat(row["day"])
            topic, kind, n = row["topic"], row["kind"], row["n"]
            if (day.isoformat() != row["day"] or topic not in topics
                    or kind not in KINDS or type(n) is not int or not 0 <= n < 2**63):
                raise ValueError("Invalid daily count")
        except (KeyError, TypeError, ValueError):
            invalid += 1
            continue
        if first <= day <= today and n:
            period, versions = (current, newer_versions) if day >= split else (previous, older_versions)
            period[topic, kind] += n
            versions[version.group(), kind] += n

    result = [
        "# AE Ad Studio 分版本匿名反馈",
        "",
        f"按 UTC 自然日汇总。本期 {split} 至 {today}，上期 {first} 至 {split - timedelta(days=1)}。",
        "当天数据可能尚不完整。计数代表收到的信号，无法据此推断用户人数或满意率。",
        "",
    ]
    if invalid:
        result.extend([f"已跳过 {invalid} 条无法验证的记录，统计可能不完整。", ""])
    if not current and not previous:
        result.append("两期均无可用信号，暂时无法判断趋势。")
        return "\n".join(result) + "\n"

    comparable = bool(current and previous)
    if not comparable:
        result.extend([("本期" if not current else "上期") + "没有可用信号，暂不计算变化量。", ""])
    result.extend(["| 类型 | 本期 | 上期 | 变化量 |", "|---|---:|---:|---:|"])
    for kind, name in KINDS.items():
        new = sum(current[topic, kind] for topic in topics)
        old = sum(previous[topic, kind] for topic in topics)
        delta = f"{new - old:+d}" if comparable else "—"
        result.append(f"| {name} | {new if current else '—'} | {old if previous else '—'} | {delta} |")

    result.extend([
        "",
        "## 模块核查顺序",
        "",
        "各项均为本期 / 上期。优先核查本期错误和不满意信号，再看修改偏好。"
        "偏好可用于设计可选项，单凭偏好无法认定缺陷。已解决独立统计，不能抵扣其他反馈。",
        "",
        "| 模块 | 错误 | 不满意 | 修改偏好 | 已解决 |",
        "|---|---:|---:|---:|---:|",
    ])

    def priority(topic):
        return (-(current[topic, "error"] + current[topic, "dissatisfied"]),
                -current[topic, "error"], -current[topic, "revision"], topic)

    def comparison(label, key, recent, older):
        values = [f"{recent[key, k] if recent else '—'} / {older[key, k] if older else '—'}"
                  for k in KINDS]
        return f"| {label} | " + " | ".join(values) + " |"

    active = {topic for topic, _ in current} | {topic for topic, _ in previous}
    for topic in sorted(active, key=priority):
        result.append(comparison(topics[topic], topic, current, previous))
    result.extend([
        "", "## 补丁版本对照", "",
        "各项均为本期 / 上期。缺少各版本使用量，不能直接比较故障率。",
        "", "| 版本 | 错误 | 不满意 | 修改偏好 | 已解决 |", "|---|---:|---:|---:|---:|",
    ])
    patches = {v for v, _ in newer_versions} | {v for v, _ in older_versions}
    for patch in sorted(patches, key=lambda s: tuple(map(int, s.split("."))), reverse=True):
        result.append(comparison(patch, patch, newer_versions, older_versions))
    return "\n".join(result) + "\n"


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse's default errors can echo untrusted command-line values.
        self.exit(2, "参数有误，请使用 --help 查看本地输入与远程只读查询选项。\n")


def main():
    parser = Parser(description=__doc__, allow_abbrev=False)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--input", metavar="FILE", default="-", help="JSON 数组或 Wrangler JSON，默认从标准输入读取")
    source.add_argument("--remote", action="store_true", help="使用已登录的 Wrangler 只读查询 D1")
    parser.add_argument("--wrangler", help="本地 Wrangler 的可执行文件或 wrangler.js 路径")
    parser.add_argument("--config", help="现有的 Wrangler 配置文件路径")
    args = parser.parse_args()
    if not args.remote and (args.wrangler or args.config):
        parser.error("Remote options require --remote")
    try:
        if args.remote:
            data = query_remote(args.wrangler, args.config)
        elif args.input == "-":
            if sys.stdin.isatty():
                parser.error("No JSON input")
            data = json.loads(sys.stdin.buffer.read())
        else:
            data = json.loads(Path(args.input).read_bytes())
        print(summarize(data), end="")
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        if args.remote:
            print("查询失败。请检查本地 Wrangler、管理员登录、数据库绑定与访问权限。", file=sys.stderr)
        else:
            print("未生成报告。请检查本地 JSON、查询结果状态和分类表。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
