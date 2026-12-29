# -*- coding: utf-8 -*-
"""daily_report.py 生成卫星导航情报日报电台口播文稿。

用法: python daily_report.py
- 从 papers.db 读取 score>=6 的文章及其五段式卡片，按 score 降序
- 调用 zhipu.py 整合为 2500-3000 字口播文稿（429 限流复用 chat() 内置退避，不另写）
- 文稿结构固定四部分: 开场白 / 头条板块 / 术语小课堂 / 结语
- 保存 radio_YYYYMMDD.md 并在终端打印全文
- 无 score>=6 头条时生成约 200 字「今日无头条」简版，不报错退出
"""

import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from zhipu import chat

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "papers.db"
MIN_CHARS, MAX_CHARS = 2500, 3000

REPORT_SYSTEM = """你是深夜科技电台「卫星导航情报日报」的主播，声线平和、有温度，擅长把专业内容讲得引人入胜。
听众画像：导航专业研究生，研究芯片原子钟超长守时，课题为导航战威胁风险与应对策略。
请根据提供的文章学习卡片撰写一期电台口播文稿，结构固定为四部分，用二级标题分节：

## 开场白
欢迎收听卫星导航情报日报，报出今天是几年几月几日、本期共几条头条，再用一两句话勾住听众。

## 头条板块
每条头条以「第一条」「第二条」等引导，逐条口语化转述卡片内容，摘要、要点、对研究的启发都要覆盖。
把书面语转成自然的口播语态，短句为主，有停顿感，重要数字、机构名、型号要说准确。
「对研究的启发」处可以适当展开，联系听众的芯片原子钟与导航战课题，像和朋友聊他关心的方向。

## 术语小课堂
从文章术语表中挑2-3个术语，用大白话解释，像跟朋友聊天，每个术语两三句话。

## 结语
用三五句话总结本期内容，一句有温度的话收尾，并预告下期。

写作要求：
1. 全文2500-3000字，按头条数量分配篇幅，宁可展开讲透，不要挤成一段摘要
2. 禁止照抄卡片书面语句式，全部转成口播语态
3. 事实忠于卡片内容，不得编造卡片以外的数据或事件
4. 直接输出文稿正文，不要任何解释性文字"""

# 「今日无头条」简版: 开场白 + 一句说明 + 结语, 本地模板拼接, 不调API
NO_HEADLINE_TEMPLATE = """## 开场白

晚上好，收音机前的朋友，欢迎收听卫星导航情报日报，今天是{date_cn}。翻遍今天的情报雷达，本期没有值得精读的头条——卫星导航与时间频率领域暂时风平浪静，没有新的原子钟进展，也没有新的导航战动态值得展开讲。没有消息，有时候也是一种消息，说明对抗的烈度暂时平稳。

## 结语

今晚就陪你到这里。原子钟还在走，轨道还在转，威胁场景也一直在更新。愿你的守时曲线稳稳当当，我们下期同一时间再见。晚安，好梦。
"""


def cn_today():
    now = datetime.now()
    return f"{now.year}年{now.month}月{now.day}日", f"{now:%Y%m%d}"


def load_headlines(conn):
    """读取本期播报素材: score>=6 的文章及卡片, 按 score 降序。

    口径说明: fetch 每日增量运行, 库内 score>=6 的文章即当日播报候选,
    不按 date 字段过滤, 以免发布延迟的文章错过播报。
    """
    return conn.execute(
        "SELECT id, title, score, direction, one_liner, card FROM items "
        "WHERE score >= 6 ORDER BY score DESC, id"
    ).fetchall()


def build_user_message(articles, date_cn):
    blocks = [
        f"【头条{i}】相关度 score={score} 方向={direction}\n标题: {title}\n学习卡片:\n{card}"
        for i, (aid, title, score, direction, one_liner, card) in enumerate(articles, 1)
    ]
    n = len(articles)
    if n == 1:
        hint = "本期只有1条头条，头条板块请写约2000字，把卡片内容充分展开讲透"
    elif n == 2:
        hint = f"本期共{n}条头条，每条约900字"
    else:
        hint = f"本期共{n}条头条，每条约700字"
    return (
        f"今天是{date_cn}。开场白中报日期时以此为准，不要使用文章卡片里的日期。\n\n"
        + "\n\n---\n\n".join(blocks)
        + f"\n\n（篇幅分配提示：{hint}）"
    )


def count_chars(text):
    """正文字数: 去掉空白与 markdown 标记字符后计数（含标点）。"""
    marks = set("#*>-`|")
    return sum(1 for c in text if not c.isspace() and c not in marks)


def generate_report(articles, date_cn):
    """生成口播文稿; 字数不达标时附差距提醒重试一次。

    429 限流退避由 zhipu.chat 内置处理, 此处不重复实现。
    """
    messages = [
        {"role": "system", "content": REPORT_SYSTEM},
        {"role": "user", "content": build_user_message(articles, date_cn)},
    ]
    report = chat(messages, temperature=0.6, timeout=180)
    n = count_chars(report)
    if not MIN_CHARS <= n <= MAX_CHARS:
        print(f"[daily_report] 首稿 {n} 字, 不在 {MIN_CHARS}-{MAX_CHARS} 区间, 重试一次")
        retry_user = build_user_message(articles, date_cn) + (
            f"\n\n（上一稿实际约{n}字，未达到2500-3000字要求，"
            f"请{'加大' if n < MIN_CHARS else '压缩'}篇幅，重新输出完整文稿）"
        )
        report = chat([messages[0], {"role": "user", "content": retry_user}],
                      temperature=0.6, timeout=180)
    return report


def main():
    date_cn, date_compact = cn_today()
    conn = sqlite3.connect(DB_PATH)
    articles = load_headlines(conn)
    conn.close()

    if articles:
        print(f"[daily_report] 取到 {len(articles)} 条头条, 调用智谱API生成文稿...")
        report = generate_report(articles, date_cn)
    else:
        print("[daily_report] 今日无 score>=6 头条, 生成「今日无头条」简版")
        report = NO_HEADLINE_TEMPLATE.format(date_cn=date_cn)

    out_path = BASE_DIR / "out" / f"radio_{date_compact}.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")
    print(f"[daily_report] 字数统计: {count_chars(report)} 字 -> {out_path}\n")
    print(report)


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        # ZHIPU_API_KEY 缺失等配置错误, 给出明确提示后退出
        print(exc, file=sys.stderr)
        sys.exit(1)
