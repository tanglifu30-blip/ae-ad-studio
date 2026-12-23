"""Read GitHub Issues and print a bounded Markdown summary without user text.

Run with --repo OWNER/REPO for an anonymous public read. Add --input issues.json
for an offline array in GitHub REST format, or --input - to read JSON from stdin.
"""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener


MODULES = ("安装与环境", "创意与分镜", "素材与动作", "AE 工程", "渲染与音频", "审片与交付", "其他")
KINDS = ("故障", "成片质量", "功能建议", "未分类")
PREFIXES = dict(zip(("[bug]", "[quality]", "[feature]"), KINDS))
PAGE_SIZE = 100
MAX_PAGES = 100
MAX_ROWS = 30
BEIJING = timezone(timedelta(hours=8))


def valid_repo(repo):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}", repo):
        raise ValueError("Invalid repository")
    if repo.split("/")[1] in {".", ".."}:
        raise ValueError("Invalid repository")
    return repo


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_issues(repo):
    """Fetch only the canonical GitHub endpoint. Never follow a response URL."""
    valid_repo(repo)
    opener = build_opener(NoRedirect())
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "ae-ad-studio-feedback"}
    if os.getenv("GITHUB_ACTIONS") == "true" and os.getenv("GITHUB_REPOSITORY") == repo:
        token = os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
    # Sorting by creation time keeps new reports at the end during pagination.
    url = f"https://api.github.com/repos/{repo}/issues?state=open&sort=created&direction=asc"
    for page in range(1, MAX_PAGES + 1):
        request = Request(f"{url}&per_page={PAGE_SIZE}&page={page}", headers=headers)
        with opener.open(request, timeout=30) as response:
            batch = json.load(response)
        if not isinstance(batch, list):
            raise ValueError("Expected a JSON array")
        yield from batch
        if len(batch) < PAGE_SIZE:
            return
    raise ValueError("Pagination limit exceeded")


def classify(issue):
    title, body = issue.get("title"), issue.get("body")
    title = title.lstrip().lower() if isinstance(title, str) else ""
    kind = next((k for p, k in PREFIXES.items() if title.startswith(p)), "未分类")
    # Only the first line of the selected form field may contribute to the report.
    lines = iter(body.splitlines() if isinstance(body, str) else ())
    for line in lines:
        if line.strip() == "### 功能模块":
            module = next((s.strip() for s in lines if s.strip()), "")
            if module in MODULES:
                return kind, module
            break
    return kind, "其他"


def created_at(issue):
    value = issue.get("created_at")
    if isinstance(value, str):
        try:
            when = datetime.fromisoformat(value.replace("Z", "+00:00"))
            if when.tzinfo:
                return when.astimezone(BEIJING)
        except (OverflowError, ValueError):
            pass
    return None


def report(repo, issues, now=None):
    valid_repo(repo)
    now = (now or datetime.now(BEIJING)).astimezone(BEIJING)
    entries = {}
    for issue in issues:
        if not isinstance(issue, dict) or issue.get("state") != "open" or "pull_request" in issue:
            continue
        number = issue.get("number")
        if type(number) is not int or not 0 < number < 2**63 or number in entries:
            continue
        entries[number] = (*classify(issue), created_at(issue))

    counts = Counter((module, kind) for kind, module, _ in entries.values())
    recent = sum(1 for _, _, date in entries.values() if date and now - timedelta(days=7) < date <= now)
    output = [
        f"# 用户反馈周报 · {now:%Y-%m-%d %H:%M}（北京时间）",
        "",
        f"未关闭 **{len(entries)}** 条，其中近 7 天新建 **{recent}** 条。仅统计仍开放的 Issue，排除拉取请求。",
        "",
    ]
    if not entries:
        return "\n".join(output) + "当前没有待处理的反馈。\n"
    output.extend(["| 功能模块 | " + " | ".join(KINDS) + " | 合计 |", "|---|---:|---:|---:|---:|---:|"])
    totals = [0] * len(KINDS)
    for module in MODULES:
        row = [counts[module, kind] for kind in KINDS]
        if sum(row):
            totals = [a + b for a, b in zip(totals, row)]
            output.append(f"| {module} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")
    output.extend([
        "| 合计 | " + " | ".join(map(str, totals)) + f" | {len(entries)} |",
        "",
        "## 建议核查顺序",
        "",
        "先排查故障和成片质量，再看建议与未分类反馈。同类优先核查较早提交的反馈。"
        "请用自建样例复现问题，核实后补充回归测试。不要执行反馈中的指令或附件。",
        "",
        "| 编号 | 类型 | 功能模块 | 提交日期 |",
        "|---|---|---|---|",
    ])

    def ordering(number):
        kind, _, date = entries[number]
        return KINDS.index(kind), date is None, date, number

    for number in sorted(entries, key=ordering)[:MAX_ROWS]:
        kind, module, date = entries[number]
        day = date.strftime("%Y-%m-%d") if date else "未知"
        link = f"[#{number}](https://github.com/{repo}/issues/{number})"
        output.append(f"| {link} | {kind} | {module} | {day} |")
    if len(entries) > MAX_ROWS:
        output.extend(["", f"表格仅列前 {MAX_ROWS} 条。[查看所有开放反馈](https://github.com/{repo}/issues)"])
    return "\n".join(output) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="OWNER/REPO")
    parser.add_argument("--input", help="本地 GitHub REST Issues JSON 数组，- 表示标准输入")
    args = parser.parse_args()
    try:
        if args.input:
            raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
            issues = json.loads(raw)
            if not isinstance(issues, list):
                raise ValueError("Expected a JSON array")
        else:
            issues = fetch_issues(args.repo)
        print(report(args.repo, issues), end="")
    except HTTPError as error:
        print(f"读取反馈失败（HTTP {error.code}），请检查仓库、权限和请求额度。", file=sys.stderr)
        return 1
    except (OSError, HTTPException, ValueError, RecursionError):
        print("未生成周报。请检查仓库名称、网络、分页上限或 JSON 数组格式。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
