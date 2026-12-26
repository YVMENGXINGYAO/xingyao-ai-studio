# -*- coding: utf-8 -*-
"""Run local whisper-small from the existing tts-clone venv; print JSON segments."""
import json
import sys
import os
import shutil
from pathlib import Path

ROOT = Path(os.getenv('CLONE_ROOT', 'tts-clone'))
MODEL_DIR = ROOT / 'models' / 'whisper-small'
os.environ.setdefault('HF_HUB_OFFLINE', '1')
os.environ.setdefault('TRANSFORMERS_OFFLINE', '1')
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')

import torch
from transformers import AutoProcessor, WhisperForConditionalGeneration
import soundfile as sf
import numpy as np


def load_audio(path: Path, sr: int = 16000):
    """Read audio/video via ffmpeg into mono float32 16kHz; fall back to soundfile."""
    import subprocess
    ffmpeg = os.getenv('FFMPEG_EXE') or shutil.which('ffmpeg')
    if ffmpeg and os.path.isfile(ffmpeg):
        r = subprocess.run([ffmpeg, '-v', 'error', '-i', str(path), '-f', 'f32le',
                            '-ac', '1', '-ar', str(sr), '-'],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode == 0 and r.stdout:
            return np.frombuffer(r.stdout, dtype=np.float32)
    data, rate = sf.read(str(path), dtype='float32')
    if data.ndim > 1:
        data = data.mean(axis=1)
    if rate != sr:
        import torchaudio.functional as F
        data = F.resample(torch.from_numpy(data), rate, sr).numpy()
    return data


def split_on_silence(audio: np.ndarray, sr: int = 16000,
                     min_silence: float = 0.50, max_len: float = 11.0):
    """Split audio into sentence-like chunks at quiet gaps; also hard-cap length."""
    hop = 320  # 20ms
    n = len(audio) // hop
    if n == 0:
        return []
    frames = audio[:n * hop].reshape(n, hop)
    rms = np.sqrt((frames ** 2).mean(axis=1) + 1e-10)
    peak = max(float(np.percentile(rms, 92)), 1e-4)
    quiet = rms < peak * 0.08
    cuts = [0]
    gap_start = None
    for i, q in enumerate(quiet):
        t = i * hop / sr
        if q and gap_start is None:
            gap_start = t
        elif not q and gap_start is not None:
            if t - gap_start >= min_silence and (t - cuts[-1]) >= 0.6:
                cuts.append(round((gap_start + t) / 2, 2))
            gap_start = None
        if t - cuts[-1] >= max_len:
            cuts.append(round(t, 2))
    cuts.append(round(len(audio) / sr, 2))
    spans = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        if b - a >= 0.35:
            spans.append((a, b))
    return spans or [(0.0, round(len(audio) / sr, 2))]


def main():
    if len(sys.argv) < 2:
        print(json.dumps({'error': 'missing input path'}, ensure_ascii=False))
        return 1
    path = Path(sys.argv[1])
    if not path.is_file():
        print(json.dumps({'error': 'file not found'}, ensure_ascii=False))
        return 1
    try:
        audio = load_audio(path)
        device = 'cuda' if torch.cuda.is_available() and torch.cuda.mem_get_info()[0] > 1.2e9 else 'cpu'
        dtype = torch.float16 if device == 'cuda' else torch.float32
        processor = AutoProcessor.from_pretrained(str(MODEL_DIR), local_files_only=True)
        model = WhisperForConditionalGeneration.from_pretrained(
            str(MODEL_DIR), local_files_only=True, torch_dtype=dtype).to(device).eval()
        spans = split_on_silence(audio)
        segments = []
        for start, end in spans:
            chunk = audio[int(start * 16000):int(end * 16000)]
            if len(chunk) < 1600:
                continue
            raw = processor(chunk, sampling_rate=16000, return_tensors='pt')
            inputs = {k: (v.to(device, dtype=dtype) if v.is_floating_point() else v.to(device))
                      for k, v in raw.items()}
            with torch.inference_mode():
                out = model.generate(**inputs, language='zh', task='transcribe',
                                     num_beams=3, condition_on_prev_tokens=False)
            txt = processor.batch_decode(out, skip_special_tokens=True)[0].strip()
            if txt:
                segments.append({'start': start, 'end': end, 'text': txt})
        text = ''.join(s['text'] for s in segments)
        print(json.dumps({'text': text, 'segments': segments, 'device': device}, ensure_ascii=False))
        return 0
    except Exception as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    sys.exit(main())
