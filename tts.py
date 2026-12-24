# -*- coding: utf-8 -*-
"""tts.py 把电台文稿合成为 mp3 语音（智谱 GLM-TTS）。

用法: python tts.py [YYYYMMDD]
- 输入 radio_YYYYMMDD.md 全文（默认当天，可传日期参数）
- 去掉 Markdown 标记与链接行，得到纯文本
- TTS 单次输入上限 1024 字符，按小节和句子边界分段合成
- 本机无 ffmpeg: 各段 wav 用标准库 wave 拼接，lameenc 纯 Python 编码 mp3
- 输出 news_YYYYMMDD.mp3 到项目文件夹，打印文件大小与时长
"""

import io
import re
import sys
import wave
from datetime import datetime
from pathlib import Path

import lameenc

from zhipu import speech

BASE_DIR = Path(__file__).resolve().parent
VOICE = "tongtong"    # 官方音色: tongtong彤彤(默认)/chuichui锤锤/xiaochen小陈等，可替换试听
SPEED = 0.95          # 语速略缓，深夜电台不催促；取值范围 [0.5, 2]
CHUNK_LIMIT = 900     # 单段字符上限（API 硬上限 1024，留余量）
MP3_BITRATE = 128     # kbps


def md_to_plain(md_text):
    """去掉 Markdown 标记，删除无法朗读的 URL 行，返回纯文本。"""
    lines = []
    for line in md_text.splitlines():
        if "http" in line.lower():
            continue  # 链接无法朗读
        line = re.sub(r"^#{1,6}\s*", "", line)   # 标题标记
        line = re.sub(r"^>\s*", "", line)        # 引用标记
        line = re.sub(r"^\s*[-|]\s*", "", line)  # 列表符号
        line = line.replace("**", "").replace("`", "")
        lines.append(line)
    plain = "\n".join(lines)
    plain = re.sub(r"\n{2,}", "\n", plain)       # 压缩连续空行
    return plain.strip()


def split_sections(plain_text):
    """按二级标题切成小节，标题行保留（播报时的自然分隔）。"""
    sections, current = [], []
    for line in plain_text.splitlines():
        if line.startswith("## "):
            if current:
                sections.append("\n".join(current).strip())
            current = [line[len("## "):].strip()]
        else:
            current.append(line)
    if current:
        sections.append("\n".join(current).strip())
    return [s for s in sections if s]


def split_long(text, limit=CHUNK_LIMIT):
    """把超长小节按句子边界切成多段，每段不超过 limit 字符。"""
    if len(text) <= limit:
        return [text]
    sentences = re.split(r"(?<=[。！？!?…])", text)
    chunks, buf = [], ""
    for s in sentences:
        if buf and len(buf) + len(s) > limit:
            chunks.append(buf.strip())
            buf = s
        else:
            buf += s
    if buf.strip():
        chunks.append(buf.strip())
    return chunks


def synth_chunks(chunks):
    """逐段合成 wav，返回 (pcm帧列表, wave参数, 总帧数)。任何一段失败即抛出。"""
    frames, params, total_frames = [], None, 0
    for i, chunk in enumerate(chunks, 1):
        print(f"[tts] 第 {i}/{len(chunks)} 段 ({len(chunk)} 字) 合成中...")
        audio = speech(chunk, voice=VOICE, speed=SPEED)
        w = wave.open(io.BytesIO(audio), "rb")
        if params is None:
            params = w.getparams()
        elif w.getparams()[:3] != params[:3]:
            w.close()
            raise RuntimeError(f"第{i}段音频参数与前段不一致，无法拼接")
        frames.append(w.readframes(w.getnframes()))
        total_frames += w.getnframes()
        w.close()
    return frames, params, total_frames


def encode_mp3(frames, params):
    """拼接各段 PCM 并用 lameenc 编码为 mp3 字节（无 ffmpeg 依赖）。"""
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(MP3_BITRATE)
    encoder.set_in_sample_rate(params.framerate)
    encoder.set_channels(params.nchannels)
    encoder.set_quality(2)  # 2 = 高质量
    mp3 = b"".join(encoder.encode(f) for f in frames) + encoder.flush()
    return mp3


def find_script(date_compact):
    path = BASE_DIR / f"radio_{date_compact}.md"
    if not path.exists():
        existing = sorted(BASE_DIR.glob("radio_*.md"))
        avail = ", ".join(p.name for p in existing) if existing else "（无）"
        raise FileNotFoundError(f"未找到文稿 {path}。可用的文稿: {avail}")
    return path


def main():
    date_compact = sys.argv[1] if len(sys.argv) > 1 else f"{datetime.now():%Y%m%d}"
    script_path = find_script(date_compact)
    print(f"[tts] 读取文稿: {script_path.name}")

    plain = md_to_plain(script_path.read_text(encoding="utf-8"))
    if not plain:
        raise RuntimeError("文稿去 Markdown 后为空，无法合成")
    print(f"[tts] 纯文本 {len(plain)} 字")

    chunks = []
    for sec in split_sections(plain):
        chunks.extend(split_long(sec))
    print(f"[tts] 按 {CHUNK_LIMIT} 字上限分为 {len(chunks)} 段")

    frames, params, total_frames = synth_chunks(chunks)
    duration = total_frames / params.framerate

    mp3 = encode_mp3(frames, params)
    out_path = BASE_DIR / f"news_{date_compact}.mp3"
    out_path.write_bytes(mp3)

    size_mb = out_path.stat().st_size / 1024 / 1024
    print(
        f"[tts] 合成完成: {out_path.name} "
        f"({size_mb:.2f} MB, 时长 {int(duration // 60)}分{int(duration % 60):02d}秒, "
        f"{len(chunks)}段拼接, {MP3_BITRATE}kbps)"
    )


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, FileNotFoundError, ValueError) as exc:
        print(f"[tts] 合成失败: {exc}", file=sys.stderr)
        sys.exit(1)
