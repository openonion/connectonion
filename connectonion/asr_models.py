"""Pinned sherpa-onnx releases. Only explicit installation touches the network."""
import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import NamedTuple

import httpx

from .audio_asr import ASRError
from .environment import global_config_dir


class Model(NamedTuple):
    archive: str
    size: int
    digest: str
    files: tuple[str, ...]
    description: str


_PARA = ('tokens.txt', 'model.int8.onnx')
_MOON = ('tokens.txt', 'encoder_model.ort', 'decoder_model_merged.ort', 'LICENSE')
_ZIP = ('tokens.txt', *(f'{part}-epoch-99-avg-1.int8.onnx' for part in ('encoder', 'decoder', 'joiner')))
MODELS = {
    'paraformer': Model('paraformer-zh-2023-09-14', 234051698,
        '9c49fd9c6fb63de8e18c1054cf3d100f804741b7e608e187923cd8ff09fa9f03', _PARA, 'Mandarin + English'),
    'paraformer-small': Model('paraformer-zh-small-2024-03-09', 77920048,
        'da92b3db5218c5be53aad53e57d1b6e63e7fc98a0e054fbdd6dbe18e9c6b1450', _PARA, 'Mandarin + English, lightweight'),
    'moonshine': Model('moonshine-base-zh-quantized-2026-02-27', 99905420,
        '6495d4240f66bcdd2bbbbfefaa687c463150d467854001270934e88940b733c1', _MOON, 'Mandarin Base, Moonshine Community License'),
    'moonshine-tiny-en': Model('moonshine-tiny-en-quantized-2026-02-27', 29858559,
        '9ec31b342d8fa3240c3b81b8f82e1cf7e3ac467c93ca5a999b741d5887164f8d', _MOON, 'English Tiny'),
    'zipformer': Model('streaming-zipformer-bilingual-zh-en-2023-02-20', 511274346,
        '27ffbd9ee24ad186d99acc2f6354d7992b27bcab490812510665fa8f9389c5f8', _ZIP, 'Mandarin + English'),
}


def location(name: str) -> Path:
    return global_config_dir() / 'models' / 'asr' / MODELS[name].archive


def installed(name: str) -> bool:
    return all((location(name) / f).is_file() for f in MODELS[name].files)


def _download(model: Model, path: Path):
    url = f'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-{model.archive}.tar.bz2'
    digest = hashlib.sha256()
    with httpx.stream('GET', url, follow_redirects=True, timeout=90) as response, path.open('wb') as out:
        response.raise_for_status()
        for block in response.iter_bytes(1024 * 256):
            if out.tell() + len(block) > model.size:
                raise ASRError('Unexpected ASR download size. Next: co asr models')
            out.write(block)
            digest.update(block)
    if digest.hexdigest() != model.digest:
        raise ASRError('ASR download failed SHA-256 verification. Next: co asr models')


def install(name: str) -> Path:
    if name not in MODELS:
        raise ASRError('Choose a local provider. Next: co asr models')
    model, target = MODELS[name], location(name)
    if installed(name):
        return target
    try:
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
            archive, stage = Path(tmp)/'release', Path(tmp)/'weights'
            stage.mkdir()
            _download(model, archive)
            with tarfile.open(archive, 'r|bz2') as tar:
                for entry in tar:
                    if entry.isfile() and entry.name.split('/')[:-1] == ['sherpa-onnx-' + model.archive]:
                        filename = entry.name.split('/')[-1]
                        if filename in model.files:
                            with tar.extractfile(entry) as src, (stage/filename).open('xb') as dst:
                                shutil.copyfileobj(src, dst)
            if not all((stage/f).is_file() for f in model.files):
                raise ASRError('Missing files in ASR release. Next: co asr models')
            if target.exists():
                for f in model.files:
                    (stage/f).replace(target/f)
            else:
                stage.rename(target)
    except (httpx.HTTPError, tarfile.TarError, OSError, EOFError):
        raise ASRError(f'Cannot install ASR weights. Check network and disk. Next: co asr install {name}') from None
    return target
