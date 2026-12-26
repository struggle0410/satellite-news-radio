# -*- coding: utf-8 -*-
"""扫描仓库根目录的节目音频，生成小宇宙可收录的 podcast RSS feed"""
import html
import shutil
from datetime import datetime
from email.utils import formatdate
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
OUT_DIR = REPO_ROOT / "podcast"
BASE_URL = "https://struggle0410.github.io/satellite-news-radio"

TITLE = "卫星导航情报日报"
LINK = BASE_URL
DESCRIPTION = "arXiv/RSS 抓取 - AI 打分 - 电台文稿 - TTS 混音，每天清晨自动播报卫星导航行业情报"
OWNER_NAME = "struggle0410"
EMAIL = "2607515104@qq.com"
COVER = REPO_ROOT / "cover.jpg"


def main():
    OUT_DIR.mkdir(exist_ok=True)

    if COVER.exists():
        shutil.copy(COVER, OUT_DIR / "cover.jpg")

    items = []
    mp3s = sorted(REPO_ROOT.glob("news_????????.mp3"), reverse=True)
    for mp3 in mp3s:
        date_str = mp3.stem.split("_")[1]
        try:
            pub = datetime.strptime(date_str, "%Y%m%d")
        except ValueError:
            continue

        dest = OUT_DIR / mp3.name
        if not dest.exists() or dest.stat().st_size != mp3.stat().st_size:
            shutil.copy(mp3, dest)

        desc = "今日卫星导航行业情报播报"
        md = REPO_ROOT / ("radio_" + date_str + ".md")
        if md.exists():
            text = md.read_text(encoding="utf-8", errors="ignore")
            lines = [l.strip() for l in text.splitlines()
                     if l.strip() and not l.strip().startswith("#")]
            if lines:
                desc = html.escape(" ".join(lines)[:300])

        url = BASE_URL + "/podcast/" + mp3.name
        size = mp3.stat().st_size
        pub_date = formatdate(pub.replace(hour=7, minute=30).timestamp(), useutc=True)
        items.append(
            "    <item>\n"
            "      <title>卫星导航情报日报 " + date_str + "</title>\n"
            "      <link>" + LINK + "</link>\n"
            '      <guid isPermaLink="true">' + url + "</guid>\n"
            "      <description>" + desc + "</description>\n"
            "      <pubDate>" + pub_date + "</pubDate>\n"
            '      <enclosure url="' + url + '" length="' + str(size) + '" type="audio/mpeg"/>\n'
            "    </item>"
        )

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">\n'
        "  <channel>\n"
        "    <title>" + TITLE + "</title>\n"
        "    <link>" + LINK + "</link>\n"
        "    <language>zh-cn</language>\n"
        "    <copyright>struggle0410</copyright>\n"
        "    <description>" + DESCRIPTION + "</description>\n"
        "    <itunes:author>" + OWNER_NAME + "</itunes:author>\n"
        "    <itunes:summary>" + DESCRIPTION + "</itunes:summary>\n"
        '    <itunes:image href="' + BASE_URL + '/podcast/cover.jpg"/>\n'
        '    <itunes:category text="Technology"/>\n'
        "    <itunes:explicit>false</itunes:explicit>\n"
        "    <itunes:owner>\n"
        "      <itunes:name>" + OWNER_NAME + "</itunes:name>\n"
        "      <itunes:email>" + EMAIL + "</itunes:email>\n"
        "    </itunes:owner>\n" +
        "\n".join(items) + "\n"
        "  </channel>\n"
        "</rss>\n"
    )

    (OUT_DIR / "feed.xml").write_text(rss, encoding="utf-8")
    print("feed.xml generated with " + str(len(items)) + " episodes")


if __name__ == "__main__":
    main()
