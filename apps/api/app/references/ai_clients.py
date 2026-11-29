from __future__ import annotations

from pathlib import Path
from typing import Protocol

from app.core.llm import DEFAULT_CLAUDE_MODEL, claude_json, create_claude_client
from app.references.files import write_reference_raw_stt, write_reference_script


class TranscriptionClient(Protocol):
    def transcribe(self, audio_path: Path) -> dict:
        ...


class LocalWhisperTranscriptionClient:
    """faster-whisper 로컬 STT. OpenAI Whisper verbose_json과 같은 형태를 반환한다.

    반환: {"text": str, "language": str, "duration": float,
           "segments": [{"id", "start", "end", "text"}]}
    """

    SAMPLE_RATE = 16000
    # 언어 감지 단위. faster-whisper는 30초 창마다 언어를 하나만 정하므로, 해외 방송 원음 위에
    # 한국어 내레이션을 얹은 레퍼런스(예: 프랑스어 인터뷰 + 한국어 도입/마무리)를 통째로 돌리면
    # 외국어 구간이 누락되거나 엉터리 한국어 번역·환각("MBC 뉴스 ○○○입니다")으로 바뀐다.
    CHUNK_MAX_SECONDS = 6
    # 이보다 짧은 VAD 조각은 잡음이며 "Thank you." 같은 환각만 만든다.
    CHUNK_MIN_SECONDS = 0.5

    def __init__(self, model: str = "small", device: str = "cpu", *, per_chunk_language: bool = False):
        self.model_name = model or "small"
        self.device = device or "cpu"
        self.per_chunk_language = per_chunk_language
        self._model = None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel

            compute_type = "int8" if self.device == "cpu" else "float16"
            self._model = WhisperModel(self.model_name, device=self.device, compute_type=compute_type)
        return self._model

    def transcribe(self, audio_path: Path) -> dict:
        if self.per_chunk_language:
            return self._transcribe_per_chunk_language(audio_path)
        # condition_on_previous_text=True(기본값)이면 BGM이 깔린 쇼츠에서 첫 문장 뒤
        # 디코딩이 멈춰 세그먼트가 1개만 나온다 (58초 음원 → 1문장). 끄면 전체가 전사된다.
        segments_iter, info = self._load().transcribe(
            str(audio_path), vad_filter=True, condition_on_previous_text=False
        )
        segments = [
            {"id": i, "start": float(s.start), "end": float(s.end), "text": s.text.strip()}
            for i, s in enumerate(segments_iter)
        ]
        return {
            "text": " ".join(s["text"] for s in segments).strip(),
            "language": getattr(info, "language", ""),
            "duration": float(getattr(info, "duration", 0.0) or 0.0),
            "segments": segments,
        }

    def _transcribe_per_chunk_language(self, audio_path: Path) -> dict:
        """VAD로 짧게 나눈 조각마다 언어를 감지해 그 언어로 받아쓴다."""
        from faster_whisper import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps

        sr = self.SAMPLE_RATE
        model = self._load()
        audio = decode_audio(str(audio_path), sampling_rate=sr)
        chunks = get_speech_timestamps(
            audio, VadOptions(max_speech_duration_s=self.CHUNK_MAX_SECONDS, min_silence_duration_ms=200)
        )
        segments: list[dict] = []
        speech_seconds: dict[str, float] = {}
        for chunk in chunks:
            start, end = chunk["start"] / sr, chunk["end"] / sr
            if end - start < self.CHUNK_MIN_SECONDS:
                continue
            piece = audio[chunk["start"] : chunk["end"]]
            language, _, _ = model.detect_language(piece)
            parts, _ = model.transcribe(piece, language=language, condition_on_previous_text=False)
            text = " ".join(p.text.strip() for p in parts).strip()
            if not text:
                continue
            segments.append(
                {"id": len(segments), "start": start, "end": end, "text": text, "language": language}
            )
            speech_seconds[language] = speech_seconds.get(language, 0.0) + (end - start)
        languages = sorted(speech_seconds, key=lambda lang: speech_seconds[lang], reverse=True)
        return {
            "text": " ".join(s["text"] for s in segments).strip(),
            # 가장 오래 말한 언어. 조각별 언어는 segments[].language에 있다.
            "language": languages[0] if languages else "",
            "languages": languages,
            "duration": len(audio) / sr,
            "segments": segments,
        }


def create_reference_transcription_client(model: str, device: str) -> LocalWhisperTranscriptionClient:
    """레퍼런스 영상용 STT. 해외 원음 + 한국어 내레이션이 섞이므로 조각별 언어 감지를 켠다."""
    return LocalWhisperTranscriptionClient(model, device, per_chunk_language=True)


class AnalysisClient(Protocol):
    def analyze(self, prompt: str) -> dict:
        ...


class ClaudeAnalysisClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_CLAUDE_MODEL,
        *,
        openai_api_key: str = "",
        openai_model: str = "",
    ):
        self.client = create_claude_client(
            api_key, openai_api_key=openai_api_key, openai_model=openai_model
        )
        self.model = model or DEFAULT_CLAUDE_MODEL

    def analyze(self, prompt: str) -> dict:
        result = claude_json(self.client, prompt, model=self.model)
        if not isinstance(result, dict):
            raise ValueError("Claude analysis response must be a JSON object")
        return result


def write_reference_stt_outputs(project_dir: Path, raw_stt: dict) -> str:
    text = str(raw_stt.get("text", "")).strip()
    write_reference_raw_stt(project_dir, raw_stt)
    write_reference_script(project_dir, f"{text}\n")
    return text
