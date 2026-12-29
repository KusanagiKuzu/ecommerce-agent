"""工作台多模态服务：对话图片解析（视觉模型）与语音转文字（云端 ASR）。"""
from __future__ import annotations

import base64
import io
import re
import struct
import wave
from typing import Any

import httpx

MAX_CHAT_IMAGES = 3
MAX_IMAGE_BYTES = 4 * 1024 * 1024
MAX_AUDIO_BYTES = 12 * 1024 * 1024

_IMAGE_DATA_URL_RE = re.compile(
    r"^data:image/(png|jpeg|jpg|webp|gif);base64,([A-Za-z0-9+/=\s]+)$",
    re.IGNORECASE,
)

_AUDIO_MIME_BY_EXT = {
    ".webm": "audio/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".mpeg": "audio/mpeg",
    ".mp4": "audio/mp4",
    ".m4a": "audio/mp4",
    ".ogg": "audio/ogg",
    ".oga": "audio/ogg",
    ".opus": "audio/ogg",
    ".flac": "audio/flac",
}

_ALLOWED_AUDIO_MIMES = {
    "audio/webm",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/ogg",
    "audio/flac",
}


def validate_chat_images(images: list[str] | None) -> list[str]:
    if not images:
        return []
    if len(images) > MAX_CHAT_IMAGES:
        raise ValueError(f"单次最多上传 {MAX_CHAT_IMAGES} 张图片。")
    cleaned: list[str] = []
    for idx, raw in enumerate(images, start=1):
        if not isinstance(raw, str):
            raise ValueError(f"第 {idx} 张图片格式无效，请重新选择图片。")
        value = raw.strip()
        match = _IMAGE_DATA_URL_RE.match(value)
        if not match:
            raise ValueError(f"第 {idx} 张图片格式不受支持，仅支持 PNG、JPG、WebP 或 GIF。")
        subtype = match.group(1).lower()
        if subtype == "jpg":
            subtype = "jpeg"
        b64_payload = re.sub(r"\s+", "", match.group(2))
        try:
            decoded = base64.b64decode(b64_payload, validate=True)
        except Exception:
            raise ValueError(f"第 {idx} 张图片编码损坏，请重新粘贴或上传。") from None
        if not decoded:
            raise ValueError(f"第 {idx} 张图片内容为空，请重新选择。")
        if len(decoded) > MAX_IMAGE_BYTES:
            raise ValueError(f"第 {idx} 张图片超过 4MB 限制，请压缩后再试。")
        cleaned.append(f"data:image/{subtype};base64,{b64_payload}")
    return cleaned


def _extract_message_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    message = choices[0].get("message") if isinstance(choices[0], dict) else {}
    content = message.get("content") if isinstance(message, dict) else ""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, str) and item.strip():
                parts.append(item.strip())
            elif isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                parts.append(item["text"].strip())
        return "\n".join(parts).strip()
    return ""


def analyze_chat_images(cfg: dict[str, Any], images: list[str], user_message: str = "") -> str:
    valid_images = validate_chat_images(images)
    if not valid_images:
        return ""
    api_key = str(cfg.get("api_key") or "").strip()
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    model = str(cfg.get("model") or "").strip()
    if not api_key or not base_url or not model:
        raise ValueError("尚未配置视觉模型密钥，请先在「数据源与设置 → 模型与 API」中配置视觉模型。")

    prompt_lines = [
        "你是电商运营工作台的视觉信息提取助手，请忠实、准确地解析用户附带的图片，输出简洁清晰的中文要点：",
        "1. 完整提取图中可见的文字、商品标题、型号/SKU、价格、销量、店铺名、平台名、表格指标或界面报错提示；模糊或被遮挡的数字直接说明看不清，严禁编造。",
        "2. 说明图片属于哪类内容（商品详情/竞品截图、店铺数据报表、系统界面/报错截图、款式实拍图等）以及关键视觉特征（版型、颜色、卖点等）。",
        "3. 若图片可用于搭建分析方案或填写参数，在末尾单独提炼「可提取信息」：品类或商品关键词、平台、店铺名、价格带、用户关注点。",
    ]
    if user_message.strip():
        prompt_lines.append(f"用户附带提问：{user_message.strip()[:500]}")

    content: list[dict[str, Any]] = [{"type": "text", "text": "\n".join(prompt_lines)}]
    for uri in valid_images:
        content.append({"type": "image_url", "image_url": {"url": uri}})

    try:
        with httpx.Client(timeout=60) as client:
            response = client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"model": model, "messages": [{"role": "user", "content": content}]},
            )
            response.raise_for_status()
            text = _extract_message_text(response.json())
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise RuntimeError("视觉模型鉴权失败，请检查「数据源与设置 → 模型与 API」中的密钥配置。") from None
        raise RuntimeError("视觉模型暂时无法解析图片，请检查视觉模型配置或稍后重试。") from None
    except Exception:
        raise RuntimeError("视觉模型暂时无法解析图片，请检查网络连接或稍后重试。") from None

    if not text:
        raise RuntimeError("视觉模型未返回有效识别结果，请换一张清晰截图重试。")
    return text[:3500]


def build_silent_wav_data_uri(duration_sec: float = 0.25) -> str:
    sample_rate = 16000
    frames = max(1600, int(sample_rate * duration_sec))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack(f"<{frames}h", *([0] * frames)))
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:audio/wav;base64,{encoded}"


def _normalize_audio_mime(content_type: str, filename: str) -> str:
    raw = (content_type or "").split(";", 1)[0].strip().lower()
    if raw in _ALLOWED_AUDIO_MIMES:
        if raw in ("audio/x-wav", "audio/wave"):
            return "audio/wav"
        if raw == "audio/mp3":
            return "audio/mpeg"
        if raw in ("audio/m4a", "audio/x-m4a"):
            return "audio/mp4"
        return raw
    lower_name = (filename or "").strip().lower()
    for ext, mime in _AUDIO_MIME_BY_EXT.items():
        if lower_name.endswith(ext):
            return mime
    return "audio/webm"


def transcribe_audio(
    cfg: dict[str, Any],
    audio_bytes: bytes,
    content_type: str = "",
    filename: str = "",
) -> dict[str, str]:
    if not audio_bytes:
        raise ValueError("录音内容为空，请重新录制。")
    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise ValueError("音频文件超过 12MB 限制，请缩短单次录音时长。")
    api_key = str(cfg.get("api_key") or "").strip()
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    model = str(cfg.get("model") or "").strip()
    if not api_key or not base_url or not model:
        raise ValueError("尚未配置语音识别密钥，请先在「数据源与设置 → 模型与 API」中配置语音识别模型。")

    mime = _normalize_audio_mime(content_type, filename)
    b64 = base64.b64encode(audio_bytes).decode("ascii")
    audio_uri = f"data:{mime};base64,{b64}"

    try:
        with httpx.Client(timeout=45) as client:
            response = client.post(
                f"{base_url}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [{"type": "input_audio", "input_audio": {"data": audio_uri}}],
                        }
                    ],
                    "asr_options": {"language": "zh", "enable_itn": True},
                },
            )
            response.raise_for_status()
            text = _extract_message_text(response.json())
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in (401, 403):
            raise RuntimeError("语音识别鉴权失败，请检查「数据源与设置 → 模型与 API」中的密钥配置。") from None
        raise RuntimeError("语音识别服务暂时不可用，请检查模型配置或稍后重试。") from None
    except Exception:
        raise RuntimeError("语音识别请求失败，请检查网络连接或稍后重试。") from None

    return {"text": text.strip(), "model": model}
