# -*- coding: utf-8 -*-
"""tts.py — 文稿转 mp3（edge-tts 免费版：无需 API Key，无限量）"""
import asyncio, os, re, sys, datetime
import edge_tts

VOICE     = "zh-CN-XiaoxiaoNeural"   # 女声"晓晓"；想要男声改成 zh-CN-YunxiNeural
OUT_DIR   = "out"
MAX_CHARS = 900

def _clean(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"[#*`>\[\]()!]", "", text)
    text = re.sub(r"\n{2,}", "\n", text)
    return text.strip()

def _split(text: str, limit: int = MAX_CHARS):
    paras, segs, buf = text.split("\n"), [], ""
    for p in paras:
        if len(buf) + len(p) + 1 > limit and buf:
            segs.append(buf.strip()); buf = p
        else:
            buf = (buf + "\n" + p).strip()
    if buf.strip():
        segs.append(buf.strip())
    return segs

async def _synth(text: str, path: str):
    await edge_tts.Communicate(text, VOICE).save(path)

def synthesize(md_path: str, mp3_path: str) -> str:
    raw = open(md_path, encoding="utf-8").read()
    text = _clean(raw)
    print(f"[tts] 读取文稿：{md_path}")
    print(f"[tts] 纯文本 {len(text)} 字")
    segs = _split(text)
    print(f"[tts] 按 {MAX_CHARS} 字上限分为 {len(segs)} 段")
    tmp_files = []
    for i, seg in enumerate(segs, 1):
        tmp = f"{mp3_path}.part{i}.mp3"
        print(f"[tts] 第 {i}/{len(segs)} 段（{len(seg)} 字）合成中...")
        asyncio.run(_synth(seg, tmp))
        tmp_files.append(tmp)
    # MP3 直接拼接
    with open(mp3_path, "wb") as out:
        for t in tmp_files:
            out.write(open(t, "rb").read())
            os.remove(t)
    print(f"[tts] 完成：{mp3_path}")
    return mp3_path

if __name__ == "__main__":
    d = sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().strftime("%Y%m%d")
    os.makedirs(OUT_DIR, exist_ok=True)
    synthesize(os.path.join(OUT_DIR, f"radio_{d}.md"),
               os.path.join(OUT_DIR, f"news_{d}.mp3"))
