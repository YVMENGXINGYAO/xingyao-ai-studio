"""Persistent local drafts and real FFmpeg-based video editing/export."""
import json
import re
import shutil
import threading
import uuid
from datetime import datetime
from pathlib import Path

from config import BASE, OUTPUTS, FFMPEG, FONT
import media

DRAFTS = BASE / 'drafts'
FILES = DRAFTS / 'files'
STORE = DRAFTS / 'drafts.json'
for d in (DRAFTS, FILES):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.RLock()
W, H, FPS = 672, 384, 24


def _now():
    return datetime.now().strftime('%m.%d %H:%M')


def _load():
    if not STORE.is_file():
        return []
    try:
        return json.loads(STORE.read_text(encoding='utf-8'))
    except Exception:
        return []


def _save(items):
    STORE.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding='utf-8')


def _url(filename):
    return '/drafts/files/' + filename


def probe_duration(path: Path) -> float:
    import subprocess
    r = subprocess.run([FFMPEG, '-hide_banner', '-i', str(path), '-f', 'null', '-'],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    txt = r.stderr.decode('utf-8', 'ignore')
    m = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', txt)
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def make_cover(video: Path, dest: Path, at: float = 0.15):
    media.run_ff(['-ss', f'{max(0, at):.3f}', '-i', str(video), '-frames:v', '1',
                  '-vf', f'scale={W}:{H}:force_original_aspect_ratio=decrease,'
                         f'pad={W}:{H}:(ow-iw)/2:(oh-ih)/2',
                  '-q:v', '4', str(dest)], check=False)
    return dest if dest.is_file() else None


def frame_at(video: Path, dest: Path, at: float):
    """Small thumbnail for a clip at source time `at`."""
    media.run_ff(['-ss', f'{max(0, at):.3f}', '-i', str(video), '-frames:v', '1',
                  '-vf', 'scale=240:136:force_original_aspect_ratio=decrease,'
                         'pad=240:136:(ow-iw)/2:(oh-ih)/2',
                  '-q:v', '5', str(dest)], check=False)
    return dest if dest.is_file() else None


def file_of(url_or_name: str) -> Path | None:
    """Resolve a /drafts/files/xxx or /outputs/xxx URL to a local Path safely."""
    if not url_or_name:
        return None
    name = url_or_name.split('?')[0].rstrip('/').split('/')[-1]
    if not name or '/' in name or '\\' in name:
        return None
    for root in (FILES, OUTPUTS):
        p = root / name
        if p.is_file() and p.parent == root:
            return p
    return None


def register_upload(data: bytes, filename: str = 'video.mp4',
                    name: str = '', cover_data: str = '', duration: float = 0):
    """Store an imported source video; return draft id + playable URLs."""
    did = uuid.uuid4().hex[:12]
    ext = Path(filename or '').suffix.lower()
    if ext not in ('.mp4', '.mov', '.m4v', '.webm', '.mkv', '.avi'):
        ext = '.mp4'
    src = FILES / f'src_{did}{ext}'
    src.write_bytes(data)
    dur = float(duration) or probe_duration(src)
    cover = FILES / f'cov_{did}.jpg'
    if cover_data and cover_data.startswith('data:image/') and ',' in cover_data:
        import base64
        try:
            cover.write_bytes(base64.b64decode(cover_data.split(',', 1)[1]))
        except Exception:
            make_cover(src, cover)
    else:
        make_cover(src, cover, min(0.15, max(0, dur / 4)))
    rec = dict(id=did, name=(name or '未命名剪辑').strip()[:32],
               type='editing', updated=_now(), duration=round(dur, 2),
               source=_url(src.name), cover=_url(cover.name) if cover.is_file() else '',
               video='', edit={'clips': [], 'voice': '', 'mute_original': False})
    with _lock:
        items = _load() + [rec]
        _save(items)
    return rec


def _clips_of(edit: dict, dur: float):
    clips = edit.get('clips') if isinstance(edit, dict) else None
    if not clips:
        return [{'start': 0.0, 'end': round(dur, 3), 'text': ''}]
    out = []
    for c in clips:
        try:
            s = max(0.0, float(c.get('start', 0)))
            e = float(c.get('end', 0))
            if e <= s:
                continue
            out.append({'start': s, 'end': e, 'text': str(c.get('text', ''))[:160]})
        except Exception:
            continue
    return out or [{'start': 0.0, 'end': round(dur, 3), 'text': ''}]


def save_edit(payload: dict):
    """Auto-save an in-progress editing project."""
    did = str(payload.get('id') or '').strip()
    src = file_of(payload.get('source', ''))
    if src is None:
        raise ValueError('source video not found')
    with _lock:
        items = _load()
        rec = next((x for x in items if x.get('id') == did), None)
        if rec is None:
            did = uuid.uuid4().hex[:12]
            rec = dict(id=did, name='未命名剪辑', type='editing', updated=_now(),
                       duration=0, source=payload['source'], cover='', video='', edit={})
            items.append(rec)
        elif rec.get('type') == 'finished':
            # Continuing to edit an exported video creates a separate draft.
            did = uuid.uuid4().hex[:12]
            rec = dict(id=did, name=rec.get('name', '未命名剪辑') + ' 副本',
                       type='editing', updated=_now(), duration=0,
                       source=payload['source'], cover='', video='', edit={})
            items.append(rec)
        dur = probe_duration(src) or rec.get('duration', 0)
        clips = _clips_of(payload.get('edit', {}), dur)
        rec['name'] = (payload.get('name') or rec.get('name') or '未命名剪辑').strip()[:32]
        rec['type'] = 'editing'
        rec['duration'] = round(sum(c['end'] - c['start'] for c in clips), 2)
        rec['updated'] = _now()
        rec['source'] = payload['source']
        edit = dict(payload.get('edit') or {})
        edit['clips'] = clips
        thumbs = []
        for i, c in enumerate(clips):
            p = frame_at(src, FILES / f'th_{did}_{i:02d}.jpg', c['start'] + 0.1)
            thumbs.append(_url(p.name) if p else '')
        edit['thumbs'] = thumbs
        rec['edit'] = edit
        if not rec.get('cover') and thumbs and thumbs[0]:
            rec['cover'] = thumbs[0]
        _save(items)
    return rec


def _cut_clip(src: Path, clip: dict, idx: int, work: Path,
              burn_subtitle: bool = True, keep_audio: bool = True):
    """Cut one standardized segment from the source video."""
    s, e = clip['start'], clip['end']
    length = e - s
    vout = work / f'seg_{idx:03d}.mp4'
    text = (clip.get('text') or '').strip()
    base = f'scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,fps={FPS},setsar=1,format=yuv420p'
    args = ['-ss', f'{s:.3f}', '-t', f'{length:.3f}', '-i', str(src)]
    if burn_subtitle and text:
        png = work / f'sub_{idx:03d}.png'
        media.make_subtitle(text, png, W, H, size=24)
        args += ['-i', str(png)]
        af = f"[0:v]{base}[b];[b][1:v]overlay=0:0:enable='between(t,0.12,{max(0.2, length - 0.12):.2f})'[v]"
        args += ['-filter_complex', af, '-map', '[v]']
    else:
        args += ['-vf', base, '-map', '0:v']
    args += ['-an', '-c:v', 'libx264', '-crf', '20', '-preset', 'fast', str(vout)]
    media.run_ff(args)

    aout = None
    if keep_audio:
        aout = work / f'aud_{idx:03d}.m4a'
        media.run_ff(['-ss', f'{s:.3f}', '-t', f'{length:.3f}', '-i', str(src),
                      '-vn', '-ac', '2', '-ar', '44100', '-c:a', 'aac', '-b:a', '128k',
                      str(aout)], check=False)
        if not aout.is_file() or aout.stat().st_size < 500:
            aout = None
    return vout, aout


def _concat(parts: list, out: Path, is_audio=False):
    lst = out.parent / ('alist.txt' if is_audio else 'vlist.txt')
    lst.write_text(''.join(f"file '{p.as_posix()}'\n" for p in parts), encoding='utf-8')
    media.run_ff(['-f', 'concat', '-safe', '0', '-i', str(lst),
                  '-c', 'copy' if not is_audio else 'copy', str(out)])
    return out


def export_edit(payload: dict, comfy_url: str = None, persist: bool = True):
    """Render real edited video: cut -> concat -> original audio + clone voice -> mux."""
    did = str(payload.get('id') or '').strip()
    src = file_of(payload.get('source', ''))
    if src is None:
        raise ValueError('source video not found')
    edit = dict(payload.get('edit') or {})
    clips = _clips_of(edit, probe_duration(src))
    voice = str(payload.get('voice') or edit.get('voice') or '').strip()
    mute_original = bool(payload.get('mute_original', edit.get('mute_original', False)))
    work = DRAFTS / f'work_{uuid.uuid4().hex[:8]}'
    work.mkdir(parents=True, exist_ok=True)
    try:
        vs, aus = [], []
        for i, c in enumerate(clips):
            v, a = _cut_clip(src, c, i, work, burn_subtitle=True, keep_audio=not mute_original)
            vs.append(v)
            if a:
                aus.append(a)
        video_only = _concat(vs, work / 'video_only.mp4')

        # Audio bed: original cut audio (if any) + optional per-clone-voice lines
        audio_inputs = []
        mix_labels = []
        count = 0
        if aus:
            orig = _concat(aus, work / 'orig.m4a', is_audio=True)
            audio_inputs += ['-i', str(orig)]
            mix_labels.append('[0:a]volume=0.28[orig]')
        offset = 0.0
        for i, c in enumerate(clips):
            length = c['end'] - c['start']
            text = (c.get('text') or '').strip()
            if voice and text and not text.startswith('（'):
                dest = work / f'vo_{i:03d}.wav'
                try:
                    media.tts(text, dest, clone_id=voice, comfy_url=comfy_url)
                    if dest.is_file() and dest.stat().st_size > 1000:
                        count += 1
                        idx = len(audio_inputs) // 2
                        audio_inputs += ['-i', str(dest)]
                        ms = int(offset * 1000)
                        mix_labels.append(f'[{idx}:a]adelay={ms}|{ms},volume=1.5[vo{count}]')
                except Exception as e:
                    print('export voice failed:', e, flush=True)
            offset += length

        total = offset
        mix_streams = []
        if not audio_inputs:
            audio_inputs = ['-f', 'lavfi', '-i', f'anullsrc=r=44100:cl=stereo']
        else:
            if aus:
                mix_streams.append('[orig]')
            mix_streams += [f'[vo{j}]' for j in range(1, count + 1)]
        if not mix_streams:
            mix_streams = ['[0:a]']
        mix_labels.append(''.join(mix_streams) +
                          f'amix=inputs={len(mix_streams)}:duration=first:normalize=0,alimiter=limit=0.95[aout]')

        audio_out = work / 'audio.m4a'
        media.run_ff(audio_inputs + ['-filter_complex', ';'.join(mix_labels),
                                     '-map', '[aout]', '-t', f'{total:.3f}',
                                     '-c:a', 'aac', '-b:a', '192k', str(audio_out)])

        out_name = f'edit_{did or uuid.uuid4().hex[:8]}.mp4'
        out = FILES / out_name
        media.run_ff(['-i', str(video_only), '-i', str(audio_out),
                      '-map', '0:v', '-map', '1:a', '-c:v', 'copy', '-c:a', 'copy',
                      '-shortest', '-movflags', '+faststart', str(out)])

        cover = FILES / f'cov_{did or "new"}.jpg'
        make_cover(out, cover, min(0.15, max(0, total / 4)))
        rec = dict(id=did or uuid.uuid4().hex[:12], name=(payload.get('name') or '未命名剪辑')[:32],
                   type='finished', updated=_now(), duration=round(total, 2),
                   source=payload['source'], video=_url(out.name),
                   cover=_url(cover.name) if cover.is_file() else '',
                   edit=dict(edit, clips=clips, voice=voice, mute_original=mute_original))
        if persist:
            with _lock:
                items = _load()
                old = next((x for x in items if x.get('id') == did), None)
                if old is None:
                    items.append(rec)
                else:
                    old.update(rec)
                _save(items)
        return rec
    finally:
        shutil.rmtree(work, ignore_errors=True)


def list_all():
    """Real drafts (editing + finished) plus AI outputs not yet registered."""
    with _lock:
        items = _load()
        known = set()
        for r in items:
            v = r.get('video') or ''
            if v:
                known.add(v.split('/')[-1])
        for p in sorted(OUTPUTS.glob('*.mp4'), key=lambda x: x.stat().st_mtime, reverse=True):
            if p.name in known:
                continue
            cov = FILES / f'out_{p.stem}.jpg'
            if not cov.is_file():
                make_cover(p, cov, 0.15)
            items.append(dict(id='out_' + p.stem, name='AI 成片 ' + p.stem[:4],
                              type='finished', updated=datetime.fromtimestamp(p.stat().st_mtime).strftime('%m.%d %H:%M'),
                              duration=round(probe_duration(p), 2),
                              source='', cover=_url(cov.name) if cov.is_file() else '',
                              video='/outputs/' + p.name, edit={'clips': [], 'voice': ''}))
        items.sort(key=lambda x: x.get('updated', ''), reverse=True)
        return items


def get_draft(did: str):
    with _lock:
        return next((x for x in _load() if x.get('id') == did), None)


def delete_draft(did: str):
    with _lock:
        items = _load()
        rec = next((x for x in items if x.get('id') == did), None)
        if rec:
            items.remove(rec)
            _save(items)
            for k in ('source', 'video', 'cover'):
                p = file_of(rec.get(k, ''))
                if p and p.parent == FILES:
                    p.unlink(missing_ok=True)
        return bool(rec)
