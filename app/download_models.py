"""Download only the minimal open-source models needed for RTX 3050 6GB from ModelScope."""
import sys
from pathlib import Path
import httpx

COMFY = Path(sys.argv[1]) if len(sys.argv) > 1 else (
    Path(__file__).resolve().parent / 'comfy' / 'ComfyUI_windows_portable' / 'ComfyUI' / 'models'
)

FILES = [
    # Wan 2.1 VACE 1.3B Q4_0: image-to-video without CLIP Vision, ~1.35GB
    ('calcuis/wan-1.3b-gguf', 'wan2.1-vace-1.3b-q4_0.gguf', 'diffusion_models'),
    # umt5-xxl text encoder Q4_K_M, ~3.66GB
    ('calcuis/wan-1.3b-gguf', 'umt5-xxl-encoder-q4_k_m.gguf', 'text_encoders'),
    # Wan VAE in GGUF, ~254MB
    ('calcuis/wan-1.3b-gguf', 'pig_wan_vae_fp32-f16.gguf', 'vae'),
    # Anything-V5 anime SD1.5 checkpoint, ~2.13GB
    ('ckpt/anything-v5.0', 'AnythingV5V3_v5PrtRE.safetensors', 'checkpoints'),
]


def main():
    for repo, filename, folder in FILES:
        dest = COMFY / folder / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size > 10_000_000:
            print('SKIP', filename, dest.stat().st_size)
            continue
        url = f'https://www.modelscope.cn/models/{repo}/resolve/master/{filename}'
        print('GET', filename, flush=True)
        with httpx.stream('GET', url, follow_redirects=True, timeout=60.0) as r:
            r.raise_for_status()
            total = int(r.headers.get('content-length', 0))
            done = 0
            with open(dest, 'wb') as f:
                for chunk in r.iter_bytes(chunk_size=1024 * 1024):
                    f.write(chunk)
                    done += len(chunk)
                    if total and done % (50 * 1024 * 1024) < 1024 * 1024:
                        print(f'  {done/1e6:.0f}/{total/1e6:.0f} MB', flush=True)
        print('OK', filename, dest.stat().st_size, flush=True)


if __name__ == '__main__':
    main()
