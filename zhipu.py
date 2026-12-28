# -*- coding: utf-8 -*-
"""zhipu.py 智谱 AI 调用统一封装，供其他脚本 import。

- API Key 从环境变量 ZHIPU_API_KEY 读取，不写入代码
- chat/chat_json: 对话模型，默认 glm-5.3-flash
- speech: GLM-TTS 语音合成（专用模型 glm-tts），返回 wav 音频字节
- 429 限流在传输层自动退避重试（最多 3 次），业务层无需感知
"""

import json
import os
import re
import time

import requests

API_URL = "https://open.bigmodel.cn/api/paas/v4/chat/completions"
TTS_URL = "https://open.bigmodel.cn/api/paas/v4/audio/speech"
DEFAULT_MODEL = "glm-5.3-flash"
TTS_MODEL = "glm-tts"   # 智谱TTS专用模型，与对话模型相互独立


def _post_with_backoff(url, payload, timeout):
    """POST 请求 + 429 退避（最多 3 次），chat 与 speech 共用。

    返回最终响应对象；限流次数用尽时抛出最后一次的 HTTPError。
    """
    headers = {
        "Authorization": f"Bearer {get_api_key()}",
        "Content-Type": "application/json",
    }
    for attempt in range(4):  # 首次 + 最多 3 次限流重试
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
        except requests.exceptions.Timeout:
            if attempt == 3:
                raise  # 超时重试次数用尽，交由业务层处理
            wait = 30 * (attempt + 1)
            print(f"[zhipu] 请求超时，等待 {wait}s 后重试 ({attempt + 1}/3)")
            time.sleep(wait)
            continue
        if resp.status_code != 429:
            resp.raise_for_status()
            return resp
        retry_after = resp.headers.get("Retry-After", "")
        wait = int(retry_after) if retry_after.isdigit() else 15 * (attempt + 1)
        if attempt == 3:
            resp.raise_for_status()  # 退避次数用尽，交由业务层处理
        print(f"[zhipu] 429 限流, 等待 {wait}s 后重试 ({attempt + 1}/3)")
        time.sleep(wait)


def speech(input_text, voice="tongtong", speed=1.0, timeout=120):
    """调用智谱 GLM-TTS 语音合成，返回 wav 音频字节。

    input 上限 1024 字符，长文本需由调用方分段后逐段合成。
    """
    if len(input_text) > 1024:
        raise ValueError(f"TTS 输入超长: {len(input_text)} 字符 (上限 1024), 请先分段")
    resp = _post_with_backoff(
        TTS_URL,
        {
            "model": TTS_MODEL,
            "input": input_text,
            "voice": voice,
            "speed": speed,
            "response_format": "wav",
        },
        timeout,
    )
    if "application/json" in resp.headers.get("Content-Type", ""):
        # 错误响应（如音色不存在）以 JSON 返回, 正常音频为 audio/wav
        raise RuntimeError(f"智谱TTS返回错误: {resp.text[:300]}")
    return resp.content


def get_api_key():
    key = os.environ.get("ZHIPU_API_KEY", "").strip()
    if not key:
        raise RuntimeError(
            "未找到环境变量 ZHIPU_API_KEY。请先设置（设置后重开终端生效）:\n"
            '  PowerShell: setx ZHIPU_API_KEY "你的APIKey"\n'
            "  或当前会话临时生效: $env:ZHIPU_API_KEY = \"你的APIKey\""
        )
    return key


def chat(messages, model=DEFAULT_MODEL, temperature=0.3, timeout=60):
    """调用智谱 chat/completions，返回助手回复文本。"""
    resp = _post_with_backoff(
        API_URL,
        {"model": model, "messages": messages, "temperature": temperature},
        timeout,
    )
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"]
    except (KeyError, IndexError) as exc:
        raise RuntimeError(f"智谱API返回结构异常: {data}") from exc


def chat_json(messages, model=DEFAULT_MODEL, temperature=0.3, timeout=60):
    """调用智谱API并解析 JSON 输出，解析失败抛 ValueError/JSONDecodeError。"""
    return extract_json(chat(messages, model=model, temperature=temperature, timeout=timeout))


def extract_json(text):
    """从模型回复中提取第一个完整 JSON 对象。

    依次尝试: 直接解析 -> markdown 代码块 -> 平衡花括号截取。
    """
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except json.JSONDecodeError:
                        break
        start = text.find("{", start + 1)
    raise ValueError(f"无法从模型回复中解析JSON: {text[:200]}")
