# -*- coding: utf-8 -*-
"""One-shot CosyVoice2 synthesis with a user-uploaded reference voice.

Usage: python clone_once_worker.py <ref_wav> <prompt_text> <text> <out_wav> [speed]
"""
import os
import sys
from pathlib import Path

ROOT = Path(os.getenv('CLONE_ROOT', 'tts-clone'))
MODEL_DIR = ROOT / 'models' / 'CosyVoice2-0.5B'
REPO = ROOT / 'vendor' / 'CosyVoice-main'
os.environ.setdefault('PYTHONUTF8', '1')
os.environ.setdefault('PYTHONIOENCODING', 'utf-8')
os.environ['HF_HOME'] = str(ROOT / 'hf')
os.environ['MODELSCOPE_CACHE'] = str(ROOT / 'hf' / 'modelscope')
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / 'third_party' / 'Matcha-TTS'))
os.chdir(str(REPO))

import numpy as np
import soundfile as sf
import torch
from cosyvoice.cli.cosyvoice import CosyVoice2


def main():
    if len(sys.argv) < 5:
        print('missing args', file=sys.stderr)
        return 1
    ref, prompt_text, text, out = sys.argv[1:5]
    speed = float(sys.argv[5]) if len(sys.argv) > 5 else 1.0
    model = CosyVoice2(str(MODEL_DIR), load_jit=False, load_trt=False, fp16=False)
    chunks = []
    with torch.inference_mode():
        for item in model.inference_zero_shot(text, prompt_text, ref, stream=False,
                                              speed=speed, text_frontend=False):
            chunks.append(item['tts_speech'])
    if not chunks:
        raise RuntimeError('模型没有返回音频')
    wav = torch.cat(chunks, dim=1).squeeze(0).float().cpu().numpy()
    np.clip(wav, -1.0, 1.0, out=wav)
    sf.write(out, wav, int(model.sample_rate), format='WAV', subtype='PCM_16')
    return 0


if __name__ == '__main__':
    sys.exit(main())
