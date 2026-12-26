# -*- coding: utf-8 -*-
"""Bridge to the user's existing local CosyVoice2-0.5B clone and whisper-small ASR.

Set CLONE_ROOT to the directory containing the tts-clone venv, models and server.py.
Because the GPU is a 6GB RTX 3050, ComfyUI and CosyVoice2 must run in turn:
we call ComfyUI /free before starting the clone engine, and stop it afterwards.
"""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import httpx

from config import FFMPEG, TEMP

CLONE_ROOT = Path(os.getenv('CLONE_ROOT', 'tts-clone'))
VENV_PY = CLONE_ROOT / 'venv' / 'Scripts' / 'python.exe'
CLONE_SERVER = CLONE_ROOT / 'server.py'
CLONE_PORT = 8899
CLONE_URL = f'http://127.0.0.1:{CLONE_PORT}'
REF_XIAOBA = Path(r'D:\xz\小八语音-20261029-2050.wav')
PROMPT_XIAOBA = '行，就给你一句啊，听完了别得寸进尺。'
VOICES_DIR = TEMP / 'voices'
BACKEND_DIR = Path(__file__).resolve().parent

_clone_proc = None  # only processes spawned by us


def clone_health() -> dict | None:
    try:
        r = httpx.get(CLONE_URL + '/health', timeout=2.0)
        if r.status_code == 200:
            return r.json()
    except Exception:
        pass
    return None


def free_comfy(comfy_url: str = 'http://127.0.0.1:8188'):
    """Ask ComfyUI to unload models so CosyVoice2 can use the 6GB card."""
    try:
        httpx.post(comfy_url.rstrip('/') + '/free',
                   json={'unload_models': True, 'free_memory': True}, timeout=15)
    except Exception:
        pass


def _spawn_detached(cmd: list, cwd: Path, log_path: Path):
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    log = open(log_path, 'ab')
    return subprocess.Popen(cmd, cwd=str(cwd), stdout=log, stderr=log,
                            stdin=subprocess.DEVNULL, creationflags=flags)


def start_clone(comfy_url: str | None = None, wait: float = 90.0) -> bool:
    """Start the existing CosyVoice2 HTTP service if not already up."""
    global _clone_proc
    if clone_health():
        return True
    if not VENV_PY.is_file() or not CLONE_SERVER.is_file() or not REF_XIAOBA.is_file():
        raise RuntimeError('本机 CosyVoice2 引擎或参考音缺失')
    if comfy_url:
        free_comfy(comfy_url)
    log_dir = TEMP / 'logs'
    log_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env['PYTHONUTF8'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    cmd = [str(VENV_PY), str(CLONE_SERVER)]
    flags = getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    _clone_proc = subprocess.Popen(cmd, cwd=str(CLONE_ROOT), env=env,
                                   stdout=open(log_dir / 'cosyvoice.log', 'ab'),
                                   stderr=subprocess.STDOUT,
                                   stdin=subprocess.DEVNULL, creationflags=flags)
    deadline = time.time() + wait
    while time.time() < deadline:
        if clone_health():
            return True
        if _clone_proc.poll() is not None:
            log = (log_dir / 'cosyvoice.log').read_text('utf-8', 'ignore')[-800:]
            raise RuntimeError(f'CosyVoice2 启动失败：{log}')
        time.sleep(1.5)
    raise RuntimeError('CosyVoice2 启动超时（查看 temp/logs/cosyvoice.log）')


def stop_clone():
    """Stop only the engine process we started, releasing ~3GB VRAM."""
    global _clone_proc
    if _clone_proc is None:
        return
    pid = _clone_proc.pid
    try:
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
    except Exception:
        try:
            _clone_proc.terminate()
        except Exception:
            pass
    _clone_proc = None
    for _ in range(15):
        if not clone_health():
            return
        time.sleep(0.4)


def register_voice(speaker_id: str, sample: bytes, ext: str = '.wav', prompt_text: str = '') -> dict:
    """Validate and store a custom reference voice sample for zero-shot cloning."""
    if not sample or len(sample) < 2048:
        raise RuntimeError('音频样本为空或过小（请录制/导入 5–15 秒清晰人声）')
    if len(sample) > 60 * 1024 * 1024:
        raise RuntimeError('音频样本超过 60MB，请截取 5–15 秒人声')
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    dest = VOICES_DIR / f'{speaker_id}{ext or ".wav"}'
    dest.write_bytes(sample)
    try:
        r = subprocess.run([FFMPEG, '-hide_banner', '-i', str(dest), '-f', 'null', '-'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=60)
        info = r.stderr.decode('utf-8', 'ignore')
        m = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', info)
        dur = (int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 0
        if 'Audio:' not in info or dur < 1.0:
            raise RuntimeError('未能从文件中读到有效人声（需至少 1 秒音频）')
    except RuntimeError:
        dest.unlink(missing_ok=True)
        raise
    except Exception as e:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f'音频校验失败：{e}')
    meta = VOICES_DIR / f'{speaker_id}.json'
    meta.write_text(json.dumps({'speaker_id': speaker_id, 'ref': str(dest),
                                'prompt_text': prompt_text, 'duration': round(dur, 2)},
                               ensure_ascii=False), encoding='utf-8')
    return {'speaker_id': speaker_id, 'ref': str(dest), 'prompt_text': prompt_text,
            'duration': round(dur, 2)}


def list_voices() -> list:
    voices = [{'id': 'xiaoba', 'name': '小八（本机 CosyVoice2 克隆）', 'type': 'clone'},
              {'id': '', 'name': '默认中文女声（edge-tts）', 'type': 'edge'}]
    if VOICES_DIR.is_dir():
        for p in sorted(VOICES_DIR.glob('*.json')):
            try:
                d = json.loads(p.read_text(encoding='utf-8'))
                voices.append({'id': d['speaker_id'], 'name': f"{d['speaker_id']}（自定义克隆）", 'type': 'clone'})
            except Exception:
                pass
    return voices


def get_voice(speaker_id: str) -> dict | None:
    meta = VOICES_DIR / f'{speaker_id}.json'
    if meta.is_file():
        try:
            return json.loads(meta.read_text(encoding='utf-8'))
        except Exception:
            return None
    return None


def clone_synth(text: str, dest: Path, speaker_id: str = 'xiaoba',
                speed: float = 1.0, comfy_url: str | None = None) -> Path:
    """Synthesize speech with the local CosyVoice2-0.5B zero-shot clone."""
    voice = get_voice(speaker_id) if speaker_id else None
    if voice:
        # Custom reference: run a one-shot worker with the user's sample.
        import subprocess
        worker = BACKEND_DIR / 'clone_once_worker.py'
        if not worker.is_file():
            raise RuntimeError('自定义音色推理脚本缺失')
        if comfy_url:
            free_comfy(comfy_url)
        cmd = [str(VENV_PY), str(worker), voice['ref'], voice.get('prompt_text', ''),
               text, str(dest), str(speed)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if r.returncode or not dest.is_file() or dest.stat().st_size < 1000:
            raise RuntimeError(f'自定义音色合成失败：{r.stderr[-600:] or r.stdout[-600:]}')
        return dest
    if not start_clone(comfy_url):
        raise RuntimeError('CosyVoice2 服务未就绪')
    r = httpx.post(CLONE_URL + '/tts', json={'text': text, 'speed': speed}, timeout=180)
    r.raise_for_status()
    dest.write_bytes(r.content)
    return dest


def asr_transcribe(path: Path) -> dict:
    """Transcribe an audio/video file with the local whisper-small model."""
    worker = BACKEND_DIR / 'asr_worker.py'
    if not VENV_PY.is_file() or not worker.is_file() or not (CLONE_ROOT / 'models' / 'whisper-small').is_dir():
        raise RuntimeError('本机 whisper-small ASR 模型不可用')
    r = subprocess.run([str(VENV_PY), str(worker), str(path)],
                       capture_output=True, text=True, timeout=900,
                       encoding='utf-8', errors='replace')
    try:
        data = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        raise RuntimeError(f'ASR 输出异常：{r.stderr[-600:] or r.stdout[-600:]}')
    if 'error' in data:
        raise RuntimeError(data['error'])
    return data


def segments_to_storyboard(segments: list, max_chars: int = 26) -> list:
    """Turn timed ASR subtitles into a shot list for the video pipeline."""
    shots = []
    for s in segments:
        text = (s.get('text') or '').strip()
        if not text:
            continue
        # Split long lines into readable subtitle-sized chunks
        parts = [text[i:i + max_chars] for i in range(0, len(text), max_chars)] if len(text) > max_chars else [text]
        for part in parts:
            shots.append({'visual': f'cinematic anime scene illustrating: {part}',
                          'text': part,
                          'motion': 'slow cinematic camera push-in, subtle natural motion',
                          'start': s.get('start', 0), 'end': s.get('end', 0)})
    return shots
