#!/usr/bin/env python3
"""
review_tracker.py — 经济学论文审稿底账初始化、状态校验与停手收敛判定脚本

用法示例：
  python3 review_tracker.py init --project /path/to/paper --journal "《经济研究》"
  python3 review_tracker.py status --project /path/to/paper
  python3 review_tracker.py validate --project /path/to/paper
  python3 review_tracker.py check-stop --project /path/to/paper
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

VALID_LEVELS = {"P0", "P1", "P2", "P3"}
VALID_STATUSES = {"待修改", "已解决", "决定不改", "留待外审"}

CHARTER_FILENAME = "00_本文底线与客观限制.md"
TRACKER_FILENAME = "01_历次问题跟踪表.md"

DEFAULT_CHARTER_TEMPLATE = """# 本文底线与客观限制（审稿收敛锚点）

- **最后确认时间**：{today}
- **目标投稿期刊**：{journal}
- **当前所处阶段**：初稿诊断 / 第一轮全面审稿

## 1. 不可退让的核心经济学命题（防免责改稿底线）
- **核心研究问题**：[请填写 1 句话概括本文回答的核心经济学问题]
- **核心结论主线**：[请填写 1-2 句话概括核心机制与实证发现；后续修改严禁将其退化为纯相关关系免责套话]

## 2. 客观数据与研究范围硬边界（后续轮次禁挑清单）
> 说明：以下限制属于客观数据可得性或作者明确划定的研究边界（已在正文或脚注客观交代）。后续所有审稿轮次**严禁**要求突破以下边界补充不可得数据。

1. [请填写数据客观边界，例如：样本仅覆盖上市公司公开披露数据，非上市企业微观逐笔财务数据不可观测]

## 3. 已明确否决的修改方向（防止跨轮次反复横跳）
- [暂无；后续轮次经作者决定不采纳的扩展方向将锁定于此]
"""

DEFAULT_TRACKER_TEMPLATE = """# 历次审稿问题跟踪表

> 状态仅限：`待修改` | `已解决` | `决定不改` | `留待外审`
> 凡状态标为 `决定不改` 或 `已解决` 的条目，后续审稿轮次严禁重复翻案。

| 编号 | 首出轮次 | 级别 | 证据类型 | 问题简述与原稿位置 | 当前状态 | 处理说明 / 锁定理由 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
"""


def parse_tracker_table(tracker_path: Path) -> list[dict[str, str]]:
    if not tracker_path.exists():
        return []
    rows: list[dict[str, str]] = []
    for raw_line in tracker_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line.startswith("|") or not line.endswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if len(cells) < 7:
            continue
        first = cells[0]
        # Skip header and markdown separator rows
        if first in {"编号", ""} or set(first) <= {":", "-", " "}:
            continue
        rows.append(
            {
                "id": cells[0],
                "round": cells[1],
                "level": cells[2].upper(),
                "evidence": cells[3],
                "summary": cells[4],
                "status": cells[5],
                "note": cells[6],
            }
        )
    return rows


def cmd_init(project_dir: Path, journal: str, force: bool) -> int:
    review_dir = project_dir / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    charter_path = review_dir / CHARTER_FILENAME
    tracker_path = review_dir / TRACKER_FILENAME

    created = []
    if force or not charter_path.exists():
        charter_path.write_text(
            DEFAULT_CHARTER_TEMPLATE.format(
                today=dt.date.today().isoformat(),
                journal=journal,
            ),
            encoding="utf-8",
        )
        created.append(str(charter_path))

    if force or not tracker_path.exists():
        tracker_path.write_text(DEFAULT_TRACKER_TEMPLATE, encoding="utf-8")
        created.append(str(tracker_path))

    print(
        json.dumps(
            {
                "ok": True,
                "review_dir": str(review_dir),
                "created_files": created,
                "existing_charter": charter_path.exists(),
                "existing_tracker": tracker_path.exists(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_status(project_dir: Path) -> int:
    review_dir = project_dir / "review"
    charter_path = review_dir / CHARTER_FILENAME
    tracker_path = review_dir / TRACKER_FILENAME
    rows = parse_tracker_table(tracker_path)

    reports = sorted(
        p.name
        for p in review_dir.glob("*.md")
        if p.name not in {CHARTER_FILENAME, TRACKER_FILENAME}
    ) if review_dir.exists() else []

    open_blocking = [
        r for r in rows if r["level"] in {"P0", "P1"} and r["status"] == "待修改"
    ]
    locked_wontfix = [r for r in rows if r["status"] == "决定不改"]

    summary = {
        "review_dir_exists": review_dir.exists(),
        "charter_exists": charter_path.exists(),
        "tracker_exists": tracker_path.exists(),
        "existing_reports": reports,
        "total_issues": len(rows),
        "open_P0_P1_count": len(open_blocking),
        "open_P0_P1_items": open_blocking,
        "locked_wontfix_items": locked_wontfix,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


def cmd_validate(project_dir: Path) -> int:
    tracker_path = project_dir / "review" / TRACKER_FILENAME
    if not tracker_path.exists():
        print("ERROR: 尚未找到 review/01_历次问题跟踪表.md，请先运行 init。", file=sys.stderr)
        return 1

    rows = parse_tracker_table(tracker_path)
    errors: list[str] = []
    seen_ids: set[str] = set()
    p1_by_round: dict[str, int] = {}

    for idx, row in enumerate(rows, start=1):
        issue_id = row["id"]
        if not re.match(r"^#\d+$", issue_id):
            errors.append(f"第 {idx} 行编号 '{issue_id}' 格式不合法，应为 #1, #2 等。")
        if issue_id in seen_ids:
            errors.append(f"存在重复的问题编号 '{issue_id}'。")
        seen_ids.add(issue_id)

        if row["level"] not in VALID_LEVELS:
            errors.append(
                f"问题 {issue_id} 的级别 '{row['level']}' 不合法，仅允许 {sorted(VALID_LEVELS)}。"
            )
        if row["status"] not in VALID_STATUSES:
            errors.append(
                f"问题 {issue_id} 的状态 '{row['status']}' 不合法，仅允许 {sorted(VALID_STATUSES)}。"
            )
        if row["level"] == "P1":
            rnd = row["round"]
            p1_by_round[rnd] = p1_by_round.get(rnd, 0) + 1

    for rnd, count in p1_by_round.items():
        if count > 3:
            errors.append(
                f"轮次 {rnd} 新增了 {count} 条 P1 必改项，超出单轮最多 3 条 P1 的防过度审稿上限。"
            )

    result = {"valid": len(errors) == 0, "issue_count": len(rows), "errors": errors}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if not errors else 2


def cmd_check_stop(project_dir: Path) -> int:
    tracker_path = project_dir / "review" / TRACKER_FILENAME
    if not tracker_path.exists():
        print("ERROR: 尚未找到 review/01_历次问题跟踪表.md。", file=sys.stderr)
        return 1

    rows = parse_tracker_table(tracker_path)
    blocking = [
        r for r in rows if r["level"] in {"P0", "P1"} and r["status"] == "待修改"
    ]
    ready = len(rows) > 0 and len(blocking) == 0
    verdict = (
        "READY_TO_SUBMIT：所有 P0/P1 必改项均已清零，建议立即停止修改，直接投稿。"
        if ready
        else (
            "EMPTY_TRACKER：跟踪表尚无记录，请先执行至少一轮正式审稿。"
            if len(rows) == 0
            else f"HOLD：尚有 {len(blocking)} 项 P0/P1 必改项处于待修改状态。"
        )
    )
    print(
        json.dumps(
            {
                "ready_to_submit": ready,
                "verdict": verdict,
                "remaining_blocking_items": blocking,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="经济学审稿底账与收敛状态管理")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_init = sub.add_parser("init", help="初始化 review/ 目录与两份底账 .md")
    p_init.add_argument("--project", default=".", help="论文项目根目录")
    p_init.add_argument("--journal", default="[待填写目标期刊]", help="目标投稿期刊")
    p_init.add_argument("--force", action="store_true", help="覆盖已有底账模板")

    for name in ("status", "validate", "check-stop"):
        p = sub.add_parser(name)
        p.add_argument("--project", default=".", help="论文项目根目录")

    args = parser.parse_args()
    project_dir = Path(args.project).expanduser().resolve()

    if args.cmd == "init":
        return cmd_init(project_dir, args.journal, args.force)
    if args.cmd == "status":
        return cmd_status(project_dir)
    if args.cmd == "validate":
        return cmd_validate(project_dir)
    if args.cmd == "check-stop":
        return cmd_check_stop(project_dir)
    return 1


if __name__ == "__main__":
    sys.exit(main())
