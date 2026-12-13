from __future__ import annotations

import asyncio
import io
import struct
import sys
import threading
import time
import unittest
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.asr import ASRService, TranscriptionResult


class FakeModel:
    def __init__(self, responses: dict[float, str], delay: float = 0.01) -> None:
        self.responses = responses
        self.delay = delay
        self.calls = 0

    def generate(self, *, input, **_kwargs):
        self.calls += 1
        time.sleep(self.delay)
        first_sample = round(float(input[0]), 4)
        for key, text in self.responses.items():
            if abs(first_sample - key) < 0.01:
                return [{"text": text}]
        return [{"text": ""}]


class ASRServiceTests(unittest.IsolatedAsyncioTestCase):
    def test_odd_byte_pcm_is_safely_trimmed(self) -> None:
        # 5 bytes -> should safely decode first 2 int16 samples without ValueError
        pcm = struct.pack("<hh", 16384, -16384) + b"\xff"
        arr = ASRService._pcm_to_float32(pcm)
        self.assertEqual(arr.shape, (2,))
        self.assertAlmostEqual(float(arr[0]), 0.5, places=3)
        self.assertAlmostEqual(float(arr[1]), -0.5, places=3)

    def test_stereo_wav_is_downmixed_to_mono(self) -> None:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(16000)
            # Left = +16384 (+0.5), Right = 0 -> Mono average = +0.25
            wf.writeframes(struct.pack("<hh", 16384, 0))
        arr = ASRService._extract_audio_array(buf.getvalue())
        self.assertEqual(arr.shape, (1,))
        self.assertAlmostEqual(float(arr[0]), 0.25, places=3)

    def test_unsupported_wav_sample_width_raises(self) -> None:
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(1)
            wf.setframerate(16000)
            wf.writeframes(b"\x80\x80")
        with self.assertRaises(ValueError):
            ASRService._extract_audio_array(buf.getvalue())

    async def test_concurrent_transcribe_with_metadata_preserves_per_request_emotion(self) -> None:
        service = ASRService()
        service._model = FakeModel(
            {
                0.25: "<|zh|><|HAPPY|>你好呀",
                0.50: "<|en|><|ANGRY|>Stop now",
            },
            delay=0.02,
        )

        pcm_happy = struct.pack("<h", 8192)
        pcm_angry = struct.pack("<h", 16384)

        res1, res2 = await asyncio.gather(
            service.transcribe_with_metadata(pcm_happy),
            service.transcribe_with_metadata(pcm_angry),
        )

        self.assertIsInstance(res1, TranscriptionResult)
        self.assertIsInstance(res2, TranscriptionResult)
        self.assertEqual(res1.emotion, "happy")
        self.assertIn("你好呀", res1.text)
        self.assertEqual(res2.emotion, "angry")
        self.assertIn("Stop now", res2.text)

    async def test_empty_audio_returns_empty_result_without_loading_model(self) -> None:
        service = ASRService()
        result = await service.transcribe_with_metadata(b"")
        self.assertEqual(result, TranscriptionResult(text="", emotion=None))
        self.assertIsNone(service._model)

    def test_ensure_model_is_thread_safe(self) -> None:
        service = ASRService()
        load_count = 0
        count_lock = threading.Lock()

        def fake_ensure():
            nonlocal load_count
            if service._model is not None:
                return
            with service._model_lock:
                if service._model is not None:
                    return
                time.sleep(0.02)
                with count_lock:
                    load_count += 1
                service._model = object()

        threads = [threading.Thread(target=fake_ensure) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(load_count, 1)
        self.assertIsNotNone(service._model)
