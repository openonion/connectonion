"""Generic ASR command; reads no audio or account until explicitly invoked."""
import json
from typing import Optional

import typer


def transcribe_audio(
    audio: str = typer.Argument(..., help='Audio file, models, or install'),
    model: Optional[str] = typer.Argument(None, help='Provider name for install only'),
    correct: Optional[str] = typer.Option(None, '--correct', help='codex sends text for correction. Default off.'),
    provider: Optional[str] = typer.Option(None, '--provider', help='Overrides ASR_PROVIDER. See co asr models. Default codex.'),
    language: Optional[str] = typer.Option(None, '--language', help='Cloud language hint. Local models have fixed language support.'),
    json_out: bool = typer.Option(False, '--json', help='Return provider and text as JSON, or ok=false on failure'),
    resume: Optional[str] = typer.Option(None, '--resume', help='Job ID from an interrupted result; reuse completed parts of the same audio'),
):
    """Uploads audio to Codex by default or to ConnectOnion when selected.

    Local providers keep audio on this machine. --correct codex sends text only for correction.

    co asr models lists providers. co asr install paraformer downloads local weights.
    Local CPU inference needs connectonion[asr]. All providers require FFmpeg.
    Codex uses the unofficial ChatGPT dictation endpoint and a file-backed login.
    ConnectOnion uses co auth and credits. No automatic fallback.
    Long recordings save raw transcripts locally for --resume.
    """
    from ...asr_models import MODELS, install, installed
    from ...audio_asr import ASRError, ASRInterrupted, asr, request_provider

    try:
        if audio in ('models', 'install'):
            if any(v is not None for v in (language, resume, correct, provider)) or (audio == 'models' and model):
                raise ASRError('Usage: co asr models or co asr install [NAME]')
            if audio == 'models':
                items = [{'provider': name, 'installed': installed(name),
                          'download_bytes': spec.size, 'description': spec.description}
                         for name, spec in MODELS.items()]
                lines = ['Cloud: codex (default), connectonion', 'Local:']
                for item in items:
                    state = 'installed' if item['installed'] else 'not installed'
                    lines.append(f"{item['provider']}  {item['description']}  {item['download_bytes']/1e6:.0f} MB  {state}")
                result = {'models': items, 'cloud': ['codex', 'connectonion'], 'text': '\n'.join(lines)}
            else:
                name = model or 'paraformer'
                if name in MODELS and not installed(name):
                    typer.echo(f'Downloading {name} from GitHub ({MODELS[name].size/1e6:.0f} MB). '
                               f'{MODELS[name].description}', err=True)
                path = install(name)
                result = {'provider': name, 'path': str(path), 'text': f'Installed {name} weights at {path}'}
        else:
            if model:
                raise ASRError('Select one provider with --provider. Next: co asr --help')
            chosen = request_provider(provider, resume)
            destination = {'codex': 'ChatGPT (unofficial endpoint)', 'connectonion': 'OpenOnion for cloud processing'}
            typer.echo(f"ASR selected: {chosen}; processing destination: {destination.get(chosen, 'local CPU')}.", err=True)
            if correct == 'codex':
                typer.echo('Correction sends transcript text to Codex.', err=True)
            result = asr(audio, provider=chosen, language=language, resume=resume, correct=correct,
                         progress=lambda part, total: typer.echo(f'ASR part {part}/{total}', err=True))
            if 'correction_error' in result:
                typer.echo(result['correction_error'], err=True)
    except ASRError as error:
        if json_out:
            details = ({'job_id': error.job_id, 'completed_segments': error.completed_segments,
                        'partial_text': error.partial_text} if isinstance(error, ASRInterrupted) else {})
            typer.echo(json.dumps({'ok': False, 'error': str(error), **details}, ensure_ascii=False))
        else:
            typer.echo(str(error), err=True)
        raise typer.Exit(getattr(error, 'exit_code', 1)) from None
    typer.echo(json.dumps({'ok': True, **result}, ensure_ascii=False) if json_out else result['text'])
