#!/usr/bin/env python3
"""
manuscript_audit_scan.py — 经济学文稿（.tex / .md）快速体检扫描脚本

自动扫描以下硬指标（只读，不修改原稿）：
1. 防御型免责退让句式定位（含行号与原句摘录）
2. 浮夸最高级副词、跨界比喻与互联网工程黑话预警
3. 未填完的占位符（[待补...]、TODO、TBD、??）
4. LaTeX 交叉引用断链检查（\\ref / \\eqref 是否有匹配的 \\label）
5. 表格样本量（Observations / 样本量 / N）跨列提取概览，辅助检查异常掉样本

用法：
  python3 manuscript_audit_scan.py /path/to/working_paper_draft.tex
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

DEFENSIVE_PATTERNS = [
    r"仅识别.{0,18}相关关系",
    r"不构成严格意义上的因果",
    r"本文无意识别因果",
    r"并不试图识别.{0,12}因果",
    r"无法完全排除其他.{0,10}解释",
    r"不能排除其他潜在机制",
    r"结果依赖于代理变量的测量精度",
    r"存在诸多不足",
    r"存在一定局限性",
    r"有待未来研究进一步",
]

HYPERBOLE_AND_JARGON_PATTERNS = [
    r"彻底揭开",
    r"颠覆了传统",
    r"决定性的理论基石",
    r"极其显著",
    r"强有力地证明",
    r"晴雨表",
    r"定海神针",
    r"注入强心针",
    r"赋能",
    r"颗粒度",
    r"抓手",
    r"底层密码",
]

PLACEHOLDER_PATTERNS = [
    r"\[待补[^\]]*\]",
    r"\bTODO\b",
    r"\bTBD\b",
    r"\?\?\?",
]


def scan_lines(lines: list[str], patterns: list[str]) -> list[dict[str, object]]:
    combined = re.compile("|".join(f"({p})" for p in patterns))
    hits: list[dict[str, object]] = []
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("%"):
            continue
        m = combined.search(stripped)
        if m:
            hits.append(
                {
                    "line": idx,
                    "matched": m.group(0),
                    "excerpt": stripped[:160],
                }
            )
    return hits


def check_latex_refs(text: str) -> dict[str, list[str]]:
    # Strip LaTeX comment lines first
    active_lines = [
        ln for ln in text.splitlines() if not ln.lstrip().startswith("%")
    ]
    clean = "\n".join(active_lines)
    labels = set(re.findall(r"\\label\{([^}]+)\}", clean))
    refs = set(re.findall(r"\\(?:eq|autoref|Cref|cref|ref)\{([^}]+)\}", clean))
    broken_refs = sorted(
        r for raw in refs for r in (x.strip() for x in raw.split(",")) if r and r not in labels
    )
    return {
        "total_labels": len(labels),
        "total_referenced_keys": len(refs),
        "broken_refs": broken_refs,
    }


def extract_sample_size_rows(lines: list[str]) -> list[dict[str, object]]:
    obs_re = re.compile(
        r"(Observations|Obs\.|样本量|观测值|样本数)\s*[&|]", re.IGNORECASE
    )
    rows: list[dict[str, object]] = []
    for idx, line in enumerate(lines, start=1):
        if obs_re.search(line):
            nums = re.findall(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{3,8}\b", line)
            rows.append(
                {
                    "line": idx,
                    "numbers": nums,
                    "raw": line.strip()[:180],
                }
            )
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="经济学论文文稿快速审计扫描")
    parser.add_argument("manuscript", help=".tex 或 .md 文稿路径")
    args = parser.parse_args()

    path = Path(args.manuscript).expanduser().resolve()
    if not path.exists():
        print(f"ERROR: 找不到文稿文件 {path}", file=sys.stderr)
        return 1

    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()

    report: dict[str, object] = {
        "file": str(path),
        "line_count": len(lines),
        "char_count": len(text),
        "defensive_disclaimer_hits": scan_lines(lines, DEFENSIVE_PATTERNS),
        "hyperbole_or_jargon_hits": scan_lines(lines, HYPERBOLE_AND_JARGON_PATTERNS),
        "placeholder_hits": scan_lines(lines, PLACEHOLDER_PATTERNS),
        "table_observation_rows": extract_sample_size_rows(lines),
    }

    if path.suffix.lower() == ".tex":
        report["latex_cross_refs"] = check_latex_refs(text)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
