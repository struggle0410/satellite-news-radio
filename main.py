# -*- coding: utf-8 -*-
"""main.py 卫星导航情报日报全流程主控。

用法: python main.py
按顺序执行四步: fetch.py 抓取入库 -> process.py 打分出卡
              -> daily_report.py 电台文稿 -> tts.py 语音合成
- 每步执行前打印进度日志，完成后打印结果摘要
- 任何一步失败: 打印明确错误并停止后续步骤，已有步骤的产出保留
- 无新文章且无 score>=6 文章时流程照常走完，产出「今日无头条」版文稿和语音
"""

import os
import re
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "papers.db"

# (脚本, 步骤说明, 成功摘要所需的输出正则列表)
STEPS = [
    ("fetch.py", "正在抓取最新文章（arXiv + RSS）", [("新增条数", r"共新增 (\d+) 条记录")]),
    ("process.py", "正在对文章进行 AI 打分并生成学习卡片", [("成功篇数", r"完成: 成功 (\d+) 篇")]),
    ("daily_report.py", "正在生成电台口播文稿", [("文稿字数", r"字数统计: (\d+) 字")]),
    ("tts.py", "正在把文稿合成为 mp3 语音",
     [("音频文件", r"合成完成: (news_\d+\.mp3)"),
      ("音频规格", r"\(([\d.]+) MB, 时长 (\d+)分(\d+)秒")]),
    ("mix.py", "正在混入背景音乐",
     [("成品文件", r"混音完成: (news_\d+\.mp3)"),
      ("成品规格", r"\(([\d.]+) MB, 时长 (\d+)分(\d+)秒")]),
]


def high_score_count():
    """查询库内 score>=6 的文章总数（当日播报候选）。"""
    try:
        conn = sqlite3.connect(DB_PATH)
        n = conn.execute("SELECT COUNT(*) FROM items WHERE score >= 6").fetchone()[0]
        conn.close()
        return n
    except sqlite3.Error:
        return -1


def run_step(idx, script, desc, patterns):
    """执行单个脚本，返回 (是否成功, 摘要dict)。失败时打印 stderr 并返回 False。"""
    print(f"\n[步骤 {idx}/{len(STEPS)}] {desc} ({script})")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    proc = subprocess.run(
        [sys.executable, "-u", script],
        cwd=BASE_DIR, capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    if proc.stdout:
        print(proc.stdout.rstrip())
    summary = {}
    for label, pattern in patterns:
        m = re.search(pattern, proc.stdout or "")
        summary[label] = m.groups() if m else None
    if proc.returncode != 0:
        err_tail = (proc.stderr or "").strip().splitlines()[-3:]
        print(f"[main] 步骤 {idx} 失败 (exit {proc.returncode}): {desc}")
        for line in err_tail:
            print(f"    {line}")
        return False, summary
    return True, summary


def main():
    started = datetime.now()
    print(f"卫星导航情报日报 全流程启动 @ {started:%Y-%m-%d %H:%M:%S}")

    for idx, (script, desc, patterns) in enumerate(STEPS, 1):
        ok, summary = run_step(idx, script, desc, patterns)
        if not ok:
            print(f"[main] 流程中止于步骤 {idx}，已完成的产出保留在项目文件夹")
            sys.exit(1)
        parts = []
        if script == "fetch.py":
            parts.append(f"本次新增 {summary['新增条数'][0]} 篇" if summary["新增条数"] else "抓取完成")
        elif script == "process.py":
            if summary["成功篇数"]:
                parts.append(f"打分成功 {summary['成功篇数'][0]} 篇")
                hs = high_score_count()
                if hs >= 0:
                    parts.append(f"库内高分(score>=6) {hs} 篇")
        elif script == "daily_report.py":
            if summary["文稿字数"]:
                parts.append(f"文稿 {summary['文稿字数'][0]} 字")
        elif script == "tts.py":
            if summary["音频文件"]:
                parts.append(f"干声 {summary['音频文件'][0]}")
        elif script == "mix.py":
            if summary["成品文件"] and summary["成品规格"]:
                mb, mm, ss = summary["成品规格"]
                parts.append(f"成品 {summary['成品文件'][0]} ({mb} MB, {mm}分{ss}秒)")
        print(f"[步骤 {idx}/{len(STEPS)}] 完成: " + ("，".join(parts) if parts else "OK"))

    elapsed = (datetime.now() - started).total_seconds()
    print(f"\n[main] 全流程完成，总耗时 {int(elapsed // 60)}分{int(elapsed % 60):02d}秒")


if __name__ == "__main__":
    main()
