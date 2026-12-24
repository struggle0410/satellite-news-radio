# -*- coding: utf-8 -*-
"""fetch.py 抓取 arXiv 与行业 RSS 最新内容，按标题去重后存入 SQLite。

用法: python fetch.py
数据库: papers.db（表 items，首次运行自动建表）
配置: config.json（RSSHub 地址与路由）
"""

import calendar
import html
import json
import re
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import feedparser
import requests

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
DB_PATH = BASE_DIR / "papers.db"

ARXIV_API = "https://export.arxiv.org/api/query"
ARXIV_MAX_RESULTS = 100
ARXIV_GROUPS = [
    ("arXiv:physics.atom-ph",
     '(all:"atomic clock" OR all:"frequency standard" OR all:"chip-scale") AND cat:physics.atom-ph'),
    ("arXiv:eess.SY",
     '(all:"autonomous navigation" OR all:PNT OR all:"visual odometry") AND cat:eess.SY'),
    ("arXiv:GNSS",
     'all:GNSS OR all:"navigation warfare" OR all:jamming OR all:spoofing'),
]

# insidegnss.com 全站启用 Cloudflare JS 人机验证（2026-12-23 记录在案）：
# requests/cloudscraper/curl_cffi 多浏览器指纹均 403，WordPress 备用入口
# （wp-json、wp-sitemap）同样 403，sitemap 与主页连接超时——纯 Python 客户端
# 无法绕过，保留该源并靠日志的数据源健康统计持续暴露状态。
# 可行替代：在 config.json 的 rsshub_routes 配置能产出其内容的 RSSHub 路由。
RSS_FEEDS = [
    ("https://insidegnss.com/feed/", "insidegnss.com"),
    ("https://www.gpsworld.com/feed/", "gpsworld.com"),
]

HEADERS = {"User-Agent": "Mozilla/5.0 (paper-monitor; research use)"}


def load_config():
    if CONFIG_PATH.exists():
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def init_db(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS items (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            title     TEXT NOT NULL,
            abstract  TEXT DEFAULT '',
            link      TEXT DEFAULT '',
            date      TEXT DEFAULT '',
            source    TEXT DEFAULT '',
            processed INTEGER DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_items_title ON items(title)")
    conn.commit()


def clean_text(text):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return " ".join(text.split())


def norm_title(title):
    return " ".join(title.split()).lower()


def entry_date(entry):
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if st:
        try:
            dt = datetime.fromtimestamp(calendar.timegm(st), tz=timezone.utc)
            return dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        except (TypeError, ValueError, OverflowError):
            pass
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_arxiv_group(session, label, query):
    now = datetime.now(timezone.utc)
    start = (now - timedelta(hours=24)).strftime("%Y%m%d%H%M")
    end = now.strftime("%Y%m%d%H%M")
    params = {
        "search_query": f"({query}) AND submittedDate:[{start} TO {end}]",
        "start": 0,
        "max_results": ARXIV_MAX_RESULTS,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    resp = session.get(ARXIV_API, params=params, timeout=30)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    return [
        {
            "title": clean_text(e.get("title", "")),
            "abstract": clean_text(e.get("summary", "")),
            "link": e.get("link", "") or e.get("id", ""),
            "date": entry_date(e),
            "source": label,
        }
        for e in feed.entries
    ]


def http_get(session, url):
    """先 requests 抓取，失败且装有 curl_cffi 时改用浏览器 TLS 指纹重试。

    部分 RSS 站点（如 gpsworld.com）启用 Cloudflare 人机验证，
    普通客户端库会被 403 拒绝，需模拟真实浏览器指纹。
    """
    last_error = ""
    try:
        resp = session.get(url, timeout=30)
        if resp.status_code == 200:
            return resp.content
        last_error = f"HTTP {resp.status_code}"
    except requests.RequestException as exc:
        last_error = str(exc)
    try:
        from curl_cffi import requests as curl_requests
    except ImportError:
        raise RuntimeError(f"抓取失败 {url}: {last_error}（安装 curl_cffi 可启用浏览器指纹重试）")
    # 不同站点拦截的指纹不同，依次尝试多种浏览器 TLS 指纹
    for impersonate in ("chrome", "chrome124", "safari184"):
        try:
            resp = curl_requests.get(url, timeout=30, impersonate=impersonate)
            if resp.status_code == 200:
                return resp.content
            last_error = f"HTTP {resp.status_code} (curl_cffi {impersonate})"
        except Exception as exc:
            last_error = str(exc)
    raise RuntimeError(f"抓取失败 {url}: {last_error}")


def fetch_rss(session, url, source):
    feed = feedparser.parse(http_get(session, url))
    items = []
    for e in feed.entries:
        title = clean_text(e.get("title", ""))
        if not title:
            continue
        items.append({
            "title": title,
            "abstract": clean_text(e.get("summary", "")),
            "link": e.get("link", ""),
            "date": entry_date(e),
            "source": source,
        })
    return items


def save_items(conn, items, seen_titles):
    new_count = 0
    for it in items:
        key = norm_title(it["title"])
        if not key or key in seen_titles:
            continue
        conn.execute(
            "INSERT INTO items (title, abstract, link, date, source, processed) "
            "VALUES (?, ?, ?, ?, ?, 0)",
            (it["title"], it["abstract"], it["link"], it["date"], it["source"]),
        )
        seen_titles.add(key)
        new_count += 1
    conn.commit()
    return new_count


def main():
    config = load_config()
    session = requests.Session()
    session.headers.update(HEADERS)

    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    seen_titles = {norm_title(row[0]) for row in conn.execute("SELECT title FROM items")}

    total_new = 0
    health = []  # (数据源, 是否成功, 说明)，结尾汇总打印避免某源静默挂掉

    for i, (label, query) in enumerate(ARXIV_GROUPS):
        if i:
            time.sleep(3)  # arXiv API 要求请求间隔 3 秒
        try:
            items = fetch_arxiv_group(session, label, query)
            new = save_items(conn, items, seen_titles)
            print(f"[arXiv] {label}: 抓取 {len(items)} 条, 新增 {new} 条")
            total_new += new
            health.append((label, True, f"抓取{len(items)}条"))
        except Exception as exc:
            print(f"[arXiv] {label}: 抓取失败 - {exc}")
            health.append((label, False, str(exc)[:60]))

    for url, source in RSS_FEEDS:
        try:
            items = fetch_rss(session, url, source)
            new = save_items(conn, items, seen_titles)
            print(f"[RSS] {source}: 抓取 {len(items)} 条, 新增 {new} 条")
            total_new += new
            health.append((source, True, f"抓取{len(items)}条"))
        except Exception as exc:
            print(f"[RSS] {source}: 抓取失败 - {exc}")
            health.append((source, False, str(exc)[:60]))

    rsshub_base = str(config.get("rsshub_base", "")).rstrip("/")
    for route in config.get("rsshub_routes", []):
        url = f"{rsshub_base}/{str(route).lstrip('/')}"
        source = f"rsshub:{route}"
        try:
            items = fetch_rss(session, url, source)
            new = save_items(conn, items, seen_titles)
            print(f"[RSSHub] {route}: 抓取 {len(items)} 条, 新增 {new} 条")
            total_new += new
            health.append((source, True, f"抓取{len(items)}条"))
        except Exception as exc:
            print(f"[RSSHub] {route}: 抓取失败 - {exc}")
            health.append((source, False, str(exc)[:60]))

    conn.close()
    print(f"完成, 共新增 {total_new} 条记录 -> {DB_PATH}")
    print("[数据源健康] " + " | ".join(
        f"{label} {'OK/' + note if ok else '失败: ' + note}" for label, ok, note in health
    ))


if __name__ == "__main__":
    main()
