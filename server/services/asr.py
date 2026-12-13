"""
ASR 语音识别服务
使用 SenseVoice-Small (FunASR) 将 PCM/WAV 音频转换为文字

音频格式约定:
- ESP32 → 服务端: PCM 16kHz 16bit 单声道 (raw bytes, little-endian)
- SenseVoice 输入: numpy float32 数组 (归一化到 [-1, 1])
"""
from __future__ import annotations

import asyncio
import io
import re
import threading
import wave
from dataclasses import dataclass
from typing import Optional

import numpy as np
from loguru import logger

# 情感标签映射
_EMOTION_PATTERN = re.compile(r"<\|(HAPPY|SAD|ANGRY|NEUTRAL)\|>", re.IGNORECASE)


@dataclass(frozen=True)
class TranscriptionResult:
    """Thread-safe transcription payload returned by ASRService."""

    text: str
    emotion: Optional[str] = None


class ASRService:
    """基于 SenseVoice-Small (FunASR) 的语音识别服务。"""

    def __init__(
        self,
        model: str = "FunAudioLLM/SenseVoiceSmall",
        language: str = "auto",
        device: str = "cpu",
        use_vad: bool = True,
        use_itn: bool = True,
    ):
        self.model_name = model
        self.language = language
        self.device = device
        self.use_vad = use_vad
        self.use_itn = use_itn
        self._model = None
        self._model_lock = threading.Lock()
        self.last_emotion: Optional[str] = None

    def _ensure_model(self):
        """懒加载 SenseVoice 模型（线程安全，首次调用时加载）。"""
        if self._model is not None:
            return
        with self._model_lock:
            if self._model is not None:
                return
            from funasr import AutoModel

            logger.info("正在加载 SenseVoice 模型: {} (device={})", self.model_name, self.device)

            model_kwargs = {
                "model": self.model_name,
                "device": self.device,
                "hub": "hf",
            }
            if self.use_vad:
                model_kwargs["vad_model"] = "fsmn-vad"
                model_kwargs["vad_kwargs"] = {"max_single_segment_time": 30000}

            self._model = AutoModel(**model_kwargs)
            logger.info("SenseVoice 模型加载完成")

    @staticmethod
    def pcm_to_wav(
        pcm_data: bytes,
        sample_rate: int = 16000,
        channels: int = 1,
        sample_width: int = 2,
    ) -> bytes:
        """将 PCM 原始数据转为 WAV 格式。"""
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sample_width)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_data)
        return buf.getvalue()

    @staticmethod
    def _pcm_to_float32(pcm_data: bytes, channels: int = 1) -> np.ndarray:
        """将 PCM 16bit 原始字节转为归一化单声道 float32 numpy 数组。"""
        if not pcm_data:
            return np.zeros(0, dtype=np.float32)
        frame_bytes = max(1, channels) * 2
        usable_len = len(pcm_data) - (len(pcm_data) % frame_bytes)
        if usable_len <= 0:
            return np.zeros(0, dtype=np.float32)
        audio_int16 = np.frombuffer(pcm_data[:usable_len], dtype="<i2")
        audio = audio_int16.astype(np.float32) / 32768.0
        if channels > 1:
            audio = audio.reshape(-1, channels).mean(axis=1)
        return audio

    @classmethod
    def _extract_audio_array(cls, audio_bytes: bytes) -> np.ndarray:
        """解析 WAV 或原始 16-bit PCM 字节流为单声道 float32 数组。"""
        if audio_bytes[:4] == b"RIFF":
            with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                sampwidth = wf.getsampwidth()
                if sampwidth != 2:
                    raise ValueError(f"Unsupported WAV sample width: {sampwidth} bytes (expected 16-bit PCM)")
                channels = wf.getnchannels()
                pcm_data = wf.readframes(wf.getnframes())
            return cls._pcm_to_float32(pcm_data, channels=channels)
        return cls._pcm_to_float32(audio_bytes, channels=1)

    @staticmethod
    def _postprocess_text(raw_text: str) -> str:
        """清洗 SenseVoice 特殊标签（优先使用 FunASR 官方后处理）。"""
        try:
            from funasr.utils.postprocess_utils import rich_transcription_postprocess
            return rich_transcription_postprocess(raw_text)
        except ImportError:
            return re.sub(r"<\|[^|]+\|>", "", raw_text).strip()

    def _parse_emotion(self, raw_text: str) -> Optional[str]:
        """从 SenseVoice 原始输出中解析情感标签。"""
        match = _EMOTION_PATTERN.search(raw_text)
        if match:
            return match.group(1).lower()
        return None

    def _transcribe_sync_result(self, audio_bytes: bytes) -> TranscriptionResult:
        """同步识别并返回不可变结果，避免并发读写共享情绪字段。"""
        audio_array = self._extract_audio_array(audio_bytes)
        if audio_array.size == 0:
            logger.debug("ASR 收到有效长度为 0 的音频")
            return TranscriptionResult(text="", emotion=None)

        self._ensure_model()

        res = self._model.generate(
            input=audio_array,
            cache={},
            language=self.language,
            use_itn=self.use_itn,
            batch_size_s=60,
            merge_vad=True,
        )

        if not res or not res[0].get("text"):
            logger.debug("ASR 识别结果为空")
            self.last_emotion = None
            return TranscriptionResult(text="", emotion=None)

        raw_text = res[0]["text"]
        emotion = self._parse_emotion(raw_text)
        self.last_emotion = emotion
        result_text = self._postprocess_text(raw_text)

        logger.debug("ASR 识别结果: '{}' (情感={}, 语言={})", result_text, emotion, self.language)
        return TranscriptionResult(text=result_text, emotion=emotion)

    def _transcribe_sync(self, audio_bytes: bytes) -> str:
        """兼容旧同步调用接口。"""
        return self._transcribe_sync_result(audio_bytes).text

    async def transcribe_with_metadata(self, audio_bytes: bytes) -> TranscriptionResult:
        """线程安全的异步识别接口，返回文本与情感元数据。"""
        if not audio_bytes:
            logger.warning("ASR 收到空音频数据")
            return TranscriptionResult(text="", emotion=None)

        logger.info("ASR 开始识别, 音频大小: {} bytes", len(audio_bytes))
        result = await asyncio.to_thread(self._transcribe_sync_result, audio_bytes)
        logger.info(
            "ASR 识别完成: '{}'",
            result.text[:50] + "..." if len(result.text) > 50 else result.text,
        )
        return result

    async def transcribe(self, audio_bytes: bytes) -> str:
        """异步识别音频，不阻塞主事件循环（保留纯文本返回兼容旧调用方）。"""
        return (await self.transcribe_with_metadata(audio_bytes)).text
