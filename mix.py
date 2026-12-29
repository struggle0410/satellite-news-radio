# -*- coding: utf-8 -*-
"""mix.py 把背景音乐混入 tts.py 产出的干声，生成带 BGM 的成品 mp3。

用法: python mix.py [YYYYMMDD]
- 干声: news_YYYYMMDD.mp3 (tts.py 产出)，混音前备份为 news_YYYYMMDD_dry.mp3
- BGM: assets/bgm/ 下的 mp3 (免版权，来源见 assets/bgm/CREDITS.md)
- BGM 循环铺满全时长，音量约 -20dB，人声结束前 3 秒淡出，人声音量不变
- 闪避(ducking, DUCKING_ENABLED 开关): BGM 经 sidechaincompress 由人声侧链触发，
  说话时自动压低、句间停顿浮起；开关关闭时退回恒定垫底的简单版
- ffmpeg 优先用系统安装的，否则用 imageio-ffmpeg 自带二进制
"""

import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
BGM_DIR = BASE_DIR / "assets" / "bgm"
BGM_GAIN_DB = -20   # BGM 音量，负 dB 垫底不抢人声
FADE_OUT_SEC = 3    # 人声结束前 BGM 淡出时长
MP3_BITRATE = 128   # 成品比特率 kbps，与 tts.py 一致

# 闪避(ducking)开关: True=BGM 随人声自动压低/停顿浮起; False=恒定垫底(简单版后备, 方便回退)
DUCKING_ENABLED = True
# sidechaincompress 参数(阈值是线性值 0~1 不是 dB):
#   threshold=0.02 约 -34dB, 触发更早; ratio 8:1 压得更狠——
#   说话段 BGM 目标比人声低 21~24dB(有效电平约 -44dB 以下), 停顿段维持基础音量(-32.7dB 附近);
#   attack 10ms 人声一出立刻压, release 500ms 停顿后浮起但不会机械抽动;
#   detection=rms 按侧链 RMS 检测——默认 peak 按瞬时样本触发, 语音瞬时值大多低于
#   RMS, 触发率低导致闪避量几乎失效(实测仅 ~1dB), rms 检测后说话段稳定压 ~10dB;
#   makeup 保持默认 1(不加增益), 压缩增益变化直接作用于 BGM。
#   2026-12-24 调整: ratio 4:1→8:1, threshold 0.03→0.02, 加深说话段闪避约 6dB,
#   句间停顿的基础音量不变。
DUCK_PARAMS = {"threshold": 0.02, "ratio": 8, "attack": 10, "release": 500,
               "detection": "rms"}


def ffmpeg_path():
    """优先系统 ffmpeg，其次 imageio-ffmpeg 自带二进制。"""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        raise RuntimeError("未找到 ffmpeg: 请安装 ffmpeg 或 pip install imageio-ffmpeg")


def probe_duration(ff, path):
    """用 ffmpeg -i 从 stderr 解析音频时长（秒）。"""
    proc = subprocess.run([ff, "-i", str(path)], capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    m = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr)
    if not m:
        raise RuntimeError(f"无法解析音频时长: {path}")
    h, mi, s = m.groups()
    return int(h) * 3600 + int(mi) * 60 + float(s)


def build_filter_complex(fade_start):
    """按 DUCKING_ENABLED 生成 filter_complex。

    两版共用: BGM 先对齐 24kHz 单声道并降 -20dB, 淡出包络, amix normalize=0
    保证人声零衰减, duration=first 以人声时长为准。
    闪避版把人声 asplit 出一路作侧链触发 sidechaincompress, 压低说话段 BGM。
    BGM 采样率/声道与人声对齐是 sidechaincompress 的输入要求。
    """
    bgm_base = (
        f"[1:a]aformat=sample_rates=24000:channel_layouts=mono,"
        f"volume={BGM_GAIN_DB}dB"
    )
    fade = f"afade=t=out:st={fade_start:.2f}:d={FADE_OUT_SEC}"
    amix = "amix=inputs=2:duration=first:normalize=0[out]"

    if not DUCKING_ENABLED:
        return f"{bgm_base},{fade}[bgm];[0:a][bgm]{amix}"

    p = DUCK_PARAMS
    return (
        f"{bgm_base}[bgm_base];"
        f"[0:a]asplit=2[vm][vsc];"
        f"[bgm_base][vsc]sidechaincompress=threshold={p['threshold']}:"
        f"ratio={p['ratio']}:attack={p['attack']}:release={p['release']}[bgm_ducked];"
        f"[bgm_ducked]{fade}[bgm];"
        f"[vm][bgm]{amix}"
    )


def mix(voice_path, bgm_path, out_path):
    """一次 ffmpeg 调用完成: BGM 降音量(可选闪避)、淡出, 与人声混合, 以人声时长为准。"""
    ff = ffmpeg_path()
    dur = probe_duration(ff, voice_path)
    fade_start = max(dur - FADE_OUT_SEC, 0)
    proc = subprocess.run(
        [ff, "-y",
         "-i", str(voice_path),
         "-stream_loop", "-1", "-i", str(bgm_path),
         "-filter_complex", build_filter_complex(fade_start),
         "-map", "[out]", "-b:a", f"{MP3_BITRATE}k", str(out_path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 混音失败:\n{proc.stderr[-800:]}")


MIX_STATE = BASE_DIR / ".mix_state.json"   # 记录上次混音成品的 md5, 区分新干声与上轮成品


def _md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare_dry(voice, dry):
    """维护干声副本, 避免成品被误当干声造成多次有损代际叠加。

    全流程中 tts.py 每天产出新干声(此时 voice 是干净干声, 刷新副本);
    手动重跑 mix.py 时 voice 是上轮成品(哈希与状态记录一致, 复用副本)。
    """
    state = {}
    if MIX_STATE.exists():
        state = json.loads(MIX_STATE.read_text(encoding="utf-8"))
    voice_md5 = _md5(voice)
    if dry.exists() and state.get("processed") == voice_md5:
        source = dry   # voice 是上一轮成品, 复用首次保留的干净干声
    else:
        shutil.copy2(voice, dry)   # voice 是新干声, 刷新副本
        source = dry
    return source, voice_md5


def main():
    date_compact = sys.argv[1] if len(sys.argv) > 1 else f"{datetime.now():%Y%m%d}"
    voice = BASE_DIR / "out" / f"news_{date_compact}.mp3"
    if not voice.exists():
        raise FileNotFoundError(f"未找到干声 {voice}，请先运行 tts.py")
    bgm_files = sorted(BGM_DIR.glob("*.mp3"))
    if not bgm_files:
        raise FileNotFoundError(f"BGM 目录为空: {BGM_DIR}，请放入免版权曲目并登记 CREDITS.md")
    bgm = bgm_files[0]

    dry_path = BASE_DIR / "out" / f"news_{date_compact}_dry.mp3"
    source, _ = prepare_dry(voice, dry_path)
    mix(source, bgm, voice)   # 成品覆盖 news_YYYYMMDD.mp3
    MIX_STATE.write_text(json.dumps({"processed": _md5(voice)}, ensure_ascii=False),
                         encoding="utf-8")

    ff = ffmpeg_path()
    dur = probe_duration(ff, voice)
    size_mb = voice.stat().st_size / 1024 / 1024
    ducking = "闪避开启" if DUCKING_ENABLED else "恒定垫底"
    print(f"[mix] 混音完成: {voice.name} ({size_mb:.2f} MB, "
          f"时长 {int(dur // 60)}分{int(dur % 60):02d}秒, "
          f"BGM: {bgm.name}, {BGM_GAIN_DB}dB, 淡出{FADE_OUT_SEC}s, {ducking})")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, FileNotFoundError) as exc:
        print(f"[mix] 失败: {exc}", file=sys.stderr)
        sys.exit(1)
