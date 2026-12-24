# -*- coding: utf-8 -*-
"""process.py 对 papers.db 中未处理文章调用智谱API打分并生成学习卡片。

用法: python process.py
流程:
  1. 取 processed=0 的文章，逐篇打分（0-10 相关度）
  2. score>=6 的文章生成中文学习卡片
  3. 结果写回 items 表新增字段 score/direction/one_liner/card
     成功置 processed=1；重试仍失败置 processed=2 跳过
"""

import sqlite3
import sys
import time
from pathlib import Path

from zhipu import chat_json

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "papers.db"

SCORE_SYSTEM = """你是导航与时间频率领域的资深研究员。用户背景：导航专业研究生，
研究方向为自主导航、芯片原子钟超长守时，课题为导航战威胁风险与应对策略。
请对文章评估相关度（0-10分）。评分标准：
9-10：直接涉及原子钟守时技术、自主导航算法、导航对抗/拒止环境——必须精读
6-8：相关支撑技术（频标、惯性器件、信号处理、PNT体系）——值得快速了解
0-5：泛泛行业新闻或无关内容——丢弃
严格按JSON返回，不要其他内容：
{"score":数字,"reason":"一句话","direction":"原子钟/导航战/自主导航/通用","one_liner":"30字以内概括，不得与标题重复，需补充标题未含的信息（如机构、数字、结论、影响）"}"""

# 学习卡片固定为五段式结构（渲染见 render_card_markdown），各段内容与字段要求:
#   1. 原文信息 —— 中文标题/一句话概括/日期/来源/链接，元数据取自数据库保证准确，
#      模型只生成 title_zh；一句话概括不得与标题重复，需补充标题未含的信息
#   2. 摘要 —— summary，150-200字中文，按"对象-事件-关键数据-结论"顺序组织
#   3. 要点 —— key_points，3-4条具体事实，每条含一个独立信息点，禁止空泛表述
#   4. 对研究的启发 —— relevance_to_user，60字以内，必须落到芯片原子钟超长守时
#      或导航战课题的具体借鉴点，禁止"值得关注"类套话
#   5. 术语表 —— key_terms，3-5个，格式"中文名（英文全称/缩写）"
CARD_SYSTEM = """你是导航领域专家，读者背景：导航专业研究生，研究芯片原子钟超长守时，课题为导航战威胁风险与应对策略。
请阅读文章生成学习卡片，严格按JSON返回，不要其他内容：
{"title_zh":"英文原标题的准确中文翻译，保留M-Code等专业缩写",
"summary":"150-200字中文摘要，按对象-事件-关键数据-结论顺序组织",
"key_points":["3-4条具体事实要点，每条含一个独立信息点，禁止空泛"],
"relevance_to_user":"对用户研究的具体启发，60字以内，须落到芯片原子钟超长守时或导航战课题的具体借鉴点",
"key_terms":["术语中文名（英文全称/缩写）","3-5个"],
"is_english":true/false}
卡片最终呈现为五段式：原文信息（标题/日期/来源/链接）、摘要、要点、对研究的启发、术语表。
原文信息段由程序从数据库填充，你只需生成上述JSON内容。"""

RETRY_DELAY = 2   # 重试前等待秒数
LOOP_DELAY = 2    # 每篇之间等待秒数
CARD_MIN_SCORE = 6


def ensure_columns(conn):
    """给 items 表补齐 score/direction/one_liner/card 字段（幂等）。"""
    existing = {row[1] for row in conn.execute("PRAGMA table_info(items)")}
    for col in ("score INTEGER", "direction TEXT", "one_liner TEXT", "card TEXT"):
        name = col.split()[0]
        if name not in existing:
            conn.execute(f"ALTER TABLE items ADD COLUMN {col}")
    conn.commit()


def build_messages(article, system):
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": (
            f"标题: {article['title']}\n"
            f"来源: {article['source']} | 日期: {article['date']}\n"
            f"链接: {article['link']}\n\n"
            f"摘要/正文:\n{article['abstract']}"
        )},
    ]


def score_article(article):
    """第一步打分，返回校验后的字典，解析或取值非法时抛异常。"""
    data = chat_json(build_messages(article, SCORE_SYSTEM), temperature=0.1)
    score = int(data["score"])
    if not 0 <= score <= 10:
        raise ValueError(f"score 超出 0-10: {score}")
    return {
        "score": score,
        "direction": str(data.get("direction", "")),
        "one_liner": str(data.get("one_liner", "")),
    }


def make_card(article):
    """第二步生成学习卡片，返回模型输出的卡片 JSON 字典。"""
    return chat_json(build_messages(article, CARD_SYSTEM), temperature=0.4)


def render_card_markdown(article, data, one_liner):
    """把卡片 JSON 渲染为固定五段式 Markdown，作为 card 字段存库。

    原文信息段的日期/来源/链接直接取自数据库元数据，保证准确。
    """
    points = "\n".join(
        f"{i}. {p}" for i, p in enumerate(data.get("key_points", []), 1)
    )
    terms = "\n".join(f"- {t}" for t in data.get("key_terms", []))
    lang = "英文" if data.get("is_english") else "中文"
    return (
        f"# {data.get('title_zh', article['title'])}\n\n"
        "## 原文信息\n\n"
        f"- 原标题：{article['title']}\n"
        f"- 一句话概括：{one_liner}\n"
        f"- 日期：{article['date'][:10]}\n"
        f"- 来源：{article['source']}\n"
        f"- 链接：{article['link']}\n\n"
        "## 摘要\n\n"
        f"{data.get('summary', '')}\n\n"
        "## 要点\n\n"
        f"{points}\n\n"
        "## 对研究的启发\n\n"
        f"{data.get('relevance_to_user', '')}\n\n"
        "## 术语表\n\n"
        f"{terms}\n\n"
        f"> 原文语言：{lang}（卡片由 glm-5.3-flashx 生成）\n"
    )


def update_row(conn, item_id, score=None, direction=None, one_liner=None, card=None, processed=1):
    conn.execute(
        "UPDATE items SET score=?, direction=?, one_liner=?, card=?, processed=? WHERE id=?",
        (score, direction, one_liner, card, processed, item_id),
    )
    conn.commit()


def process_article(conn, article):
    """处理单篇。返回 'ok' 或 'failed'。"""
    # 第一步打分，失败重试一次
    try:
        s = score_article(article)
    except Exception as exc:
        print(f"    打分失败，{RETRY_DELAY}s 后重试: {exc}")
        time.sleep(RETRY_DELAY)
        try:
            s = score_article(article)
        except Exception as exc2:
            print(f"    重试仍失败，标记 processed=2: {exc2}")
            update_row(conn, article["id"], processed=2)
            return "failed"

    # 第二步 score>=6 生成卡片，失败重试一次
    card_data = None
    if s["score"] >= CARD_MIN_SCORE:
        try:
            card_data = make_card(article)
        except Exception as exc:
            print(f"    卡片生成失败，{RETRY_DELAY}s 后重试: {exc}")
            time.sleep(RETRY_DELAY)
            try:
                card_data = make_card(article)
            except Exception as exc2:
                # 打分结果已到手，仍按约定标记跳过，打分数据一并写回不丢失
                print(f"    重试仍失败，标记 processed=2: {exc2}")
                update_row(conn, article["id"], s["score"], s["direction"], s["one_liner"], None, 2)
                return "failed"

    # 卡片渲染为固定五段式 Markdown 后存库
    card = render_card_markdown(article, card_data, s["one_liner"]) if card_data else None
    update_row(conn, article["id"], s["score"], s["direction"], s["one_liner"], card, 1)
    tag = "已生成卡片" if card else "低分跳过"
    print(f"    -> score={s['score']} [{s['direction']}] {tag}")
    return "ok"


def main():
    conn = sqlite3.connect(DB_PATH)
    ensure_columns(conn)
    rows = conn.execute(
        "SELECT id, title, abstract, link, date, source FROM items "
        "WHERE processed=0 ORDER BY id"
    ).fetchall()

    total = len(rows)
    print(f"待处理 {total} 篇")
    if not total:
        return

    ok = failed = 0
    for idx, row in enumerate(rows, 1):
        article = dict(zip(("id", "title", "abstract", "link", "date", "source"), row))
        print(f"[{idx}/{total}] #{article['id']} {article['title'][:50]}")
        if process_article(conn, article) == "ok":
            ok += 1
        else:
            failed += 1
        if idx < total:
            time.sleep(LOOP_DELAY)

    print(f"完成: 成功 {ok} 篇, 失败跳过 {failed} 篇 -> {DB_PATH}")
    conn.close()


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        # 主要是 ZHIPU_API_KEY 缺失等配置错误，给出明确提示后退出
        print(exc, file=sys.stderr)
        sys.exit(1)
