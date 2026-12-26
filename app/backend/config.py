import os
import shutil
from pathlib import Path

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent
OUTPUTS = BASE / 'outputs'
WORKFLOWS = BASE / 'workflows'
TEMP = BASE / 'temp'
for d in (OUTPUTS, WORKFLOWS, TEMP):
    d.mkdir(parents=True, exist_ok=True)

# ComfyUI endpoint: local 6GB by default, switch to a rented 16-24GB GPU URL anytime
COMFYUI_URL = os.getenv('COMFYUI_URL', 'http://127.0.0.1:8188')
# Local low-VRAM profile for RTX 3050 6GB; remote profile can request 720p
LOCAL_PROFILE = {
    'width': 672, 'height': 384, 'frames': 49, 'steps': 12,
    'workflow_i2v': 'wan21_vace_1.3b_6gb.json',
    'workflow_t2i': 'sd15_anime_6gb.json',
}
REMOTE_PROFILE = {
    'width': 1280, 'height': 720, 'frames': 81, 'steps': 24,
    'workflow_i2v': 'wan21_vace_1.3b_6gb.json',
    'workflow_t2i': 'sd15_anime_6gb.json',
}
def _find_ffmpeg():
    env = os.getenv('FFMPEG_EXE')
    if env:
        return env
    found = shutil.which('ffmpeg')
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return 'ffmpeg'


FFMPEG = _find_ffmpeg()
FONT = 'C:/Windows/Fonts/msyh.ttc'
