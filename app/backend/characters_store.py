"""Character library: persistent character profiles with optional reference images.

Reference images are normalized to 672x384 JPEG and used by the SD1.5 img2img
keyframe workflow so generated shots keep a consistent character appearance.
"""
import json
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path

from config import BASE, ROOT, FFMPEG, TEMP

DATA = BASE / 'characters.json'
FILES = BASE / 'characters'
FILES.mkdir(parents=True, exist_ok=True)
_lock = threading.Lock()

DEFAULT_CHARACTER = {
    'id': 'whale_maid',
    'name': '小八 · 蓝发女仆鲸鱼娘',
    'description': '蓝长发女仆鲸鱼娘，深蓝白女仆装，白色蕾丝头饰，鲸鱼尾鳍装饰，蓝色眼睛',
    'prompt': 'blue long hair maid girl, whale-fin hair ornaments, navy and white maid dress, '
              'white lace headband, bright blue eyes, gentle expression, anime cel shading',
    'tags': ['默认', '女仆', '蓝发'],
    'avatar': '/characters/files/ref_whale_maid.jpg',
    'reference': '/characters/files/ref_whale_maid.jpg',
    'builtin': True,
}


def _now():
    return datetime.now().strftime('%m.%d %H:%M')


def _url(filename: str) -> str:
    return '/characters/files/' + filename


def normalize_image(src: Path, dest: Path, ss: str = '', crop_bottom: float = 0.0) -> bool:
    """Resize/crop any image or video frame to 672x384 JPEG for img2img and avatar use."""
    vf = ''
    if crop_bottom > 0:
        vf += f'crop=iw:ih*{1 - crop_bottom:.3f}:0:0,'
    vf += 'scale=672:384:force_original_aspect_ratio=increase,crop=672:384'
    cmd = [FFMPEG, '-y', '-hide_banner', '-loglevel', 'error']
    if ss:
        cmd += ['-ss', ss]
    cmd += ['-i', str(src), '-frames:v', '1', '-vf', vf, '-q:v', '3', str(dest)]
    try:
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=90)
        return r.returncode == 0 and dest.is_file() and dest.stat().st_size > 1000
    except Exception:
        return False


def _seed_default():
    if DATA.exists():
        return
    ref = FILES / 'ref_whale_maid.jpg'
    candidates = [
        (ROOT.parent / 'style_sample_10s.mp4', '8.0', 0.12),
        (ROOT / 'AnimeFactory_local_sample.mp4', '0.0', 0.12),
        (ROOT.parent / 'AnimeFactory_local_sample.mp4', '0.0', 0.12),
    ]
    for sample, ss, crop in candidates:
        if sample.is_file() and not ref.is_file():
            normalize_image(sample, ref, ss=ss, crop_bottom=crop)
    rec = dict(DEFAULT_CHARACTER)
    if not ref.is_file():
        rec['avatar'] = ''
        rec['reference'] = ''
    else:
        rec['avatar'] = _url(ref.name)
        rec['reference'] = _url(ref.name)
    rec['updated'] = _now()
    _write([rec])


def _read() -> list:
    if not DATA.exists():
        _seed_default()
    try:
        return json.loads(DATA.read_text(encoding='utf-8')).get('characters', [])
    except Exception:
        return []


def _write(items: list):
    DATA.write_text(json.dumps({'characters': items}, ensure_ascii=False, indent=2), encoding='utf-8')


def list_all() -> list:
    with _lock:
        return _read()


def get(cid: str) -> dict | None:
    with _lock:
        for c in _read():
            if c['id'] == cid:
                return c
    return None


def save_reference(data: bytes, cid: str) -> str:
    """Persist an uploaded reference image and return its URL."""
    raw = TEMP / f'char_ref_{uuid.uuid4().hex[:8]}.bin'
    raw.write_bytes(data)
    dest = FILES / f'ref_{cid}_{uuid.uuid4().hex[:6]}.jpg'
    try:
        if normalize_image(raw, dest):
            return _url(dest.name)
    finally:
        raw.unlink(missing_ok=True)
    return ''


def create(name: str, description: str, prompt: str = '', tags: list | None = None,
           reference: str = '') -> dict:
    cid = 'ch_' + uuid.uuid4().hex[:10]
    with _lock:
        items = _read()
        rec = {
            'id': cid,
            'name': name.strip(),
            'description': description.strip(),
            'prompt': (prompt or description).strip(),
            'tags': [t.strip() for t in (tags or []) if t.strip()][:4],
            'avatar': reference,
            'reference': reference,
            'builtin': False,
            'updated': _now(),
        }
        items.insert(0, rec)
        _write(items)
        return rec


def update(cid: str, **fields) -> dict | None:
    with _lock:
        items = _read()
        for rec in items:
            if rec['id'] == cid:
                for k in ('name', 'description', 'prompt', 'tags', 'avatar', 'reference'):
                    if k in fields and fields[k] is not None:
                        rec[k] = fields[k]
                rec['updated'] = _now()
                _write(items)
                return rec
    return None


def delete(cid: str) -> bool:
    with _lock:
        items = _read()
        target = next((c for c in items if c['id'] == cid), None)
        if not target or target.get('builtin'):
            return False
        items = [c for c in items if c['id'] != cid]
        for key in ('avatar', 'reference'):
            url = target.get(key, '')
            if url and url.startswith('/characters/files/'):
                (FILES / url.rsplit('/', 1)[-1]).unlink(missing_ok=True)
        _write(items)
        return True


def resolve_reference(value: str) -> Path | None:
    """Map an API reference URL, filename or absolute path to a local image file."""
    if not value:
        return None
    if value.startswith('/characters/files/'):
        p = FILES / value.rsplit('/', 1)[-1]
    elif value.startswith('/'):
        p = ROOT / value.lstrip('/')
    else:
        p = Path(value)
    return p if p.is_file() else None


def cleanup_reference(url: str):
    """Remove an unreferenced uploaded reference image."""
    if url and url.startswith('/characters/files/'):
        (FILES / url.rsplit('/', 1)[-1]).unlink(missing_ok=True)
