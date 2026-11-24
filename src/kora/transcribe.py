from functools import lru_cache
from pathlib import Path

from faster_whisper import WhisperModel


@lru_cache(maxsize=1)
def _model(name: str) -> WhisperModel:
    return WhisperModel(name, device="cpu", compute_type="int8")


def tem_audio(arquivo: Path) -> bool:
    """O arquivo baixado tem faixa de áudio? Vídeo de fundo mudo derruba o Whisper com IndexError."""
    import av
    try:
        with av.open(str(arquivo)) as c:
            return bool(c.streams.audio)
    except Exception:  # noqa: BLE001 — arquivo ilegível também não dá para transcrever
        return False


def transcribe(audio: Path, model: str = "small", language: str = "") -> str:
    """Um segmento por linha. Idioma vazio = detecção automática."""
    segments, _ = _model(model).transcribe(str(audio), language=language or None, vad_filter=True)
    return "\n".join(t for s in segments if (t := s.text.strip()))
