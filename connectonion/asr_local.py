"""Local CPU inference, with one reusable recognizer per process."""
import wave
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock

from .asr_media import export_window
from .asr_models import MODELS, installed, location
from .audio_asr import ASRError

_lock = Lock()


@lru_cache(maxsize=1)
def _recognizer(name: str, root: Path):
    import sherpa_onnx as s
    opts = dict(tokens=str(root/'tokens.txt'), num_threads=2)
    if name == 'zipformer':
        parts = {f.split('-')[0]: str(root/f) for f in MODELS[name].files[1:]}
        return s.OnlineRecognizer.from_transducer(**opts, **parts)
    if name.startswith('moonshine'):
        return s.OfflineRecognizer.from_moonshine_v2(
            encoder=str(root/'encoder_model.ort'), decoder=str(root/'decoder_model_merged.ort'), **opts)
    return s.OfflineRecognizer.from_paraformer(paraformer=str(root/'model.int8.onnx'), **opts)


def _chunks(samples, np):
    """Bound offline attention cost. Prefer a quiet 100 ms frame in the last third."""
    while len(samples) > 16_000 * 15:
        frames = samples[160_000:240_000].reshape(-1, 1600)
        cut = 160_000 + int(np.argmin(np.mean(frames ** 2, axis=1))) * 1600 + 800
        yield samples[:cut]
        samples = samples[cut:]
    if len(samples):
        yield samples


def recognize(path: Path, name: str, duration: float | None = None) -> str:
    if not installed(name):
        raise ASRError(f'Missing local model. Next: co asr install {name}')
    try:
        import numpy as np
        with TemporaryDirectory() as tmp:
            if duration is not None:
                wav = Path(tmp)/'input.wav'
                export_window(path, wav, 0, duration)
                path = wav
            with wave.open(str(path), 'rb') as f:
                samples = np.frombuffer(f.readframes(f.getnframes()), dtype='<i2').astype('float32') / 32768
        with _lock:
            engine = _recognizer(name, location(name))
            lines = []
            for chunk in _chunks(samples, np):
                if not chunk.any():
                    continue
                stream = engine.create_stream()
                stream.accept_waveform(16000, chunk)
                if name == 'zipformer':
                    stream.accept_waveform(16000, np.zeros(12000, dtype='float32'))
                    stream.input_finished()
                    while engine.is_ready(stream):
                        engine.decode_stream(stream)
                    text = engine.get_result(stream)
                else:
                    engine.decode_stream(stream)
                    text = stream.result.text
                if text.strip():
                    lines.append(text.strip())
            return '\n'.join(lines)
    except ImportError:
        raise ASRError("Missing ASR runtime. Next: install 'connectonion[asr]' with your package manager") from None
    except ASRError:
        raise
    except Exception:
        raise ASRError(f'Local inference failed for {name}. Check the runtime and model. Next: co asr models') from None
