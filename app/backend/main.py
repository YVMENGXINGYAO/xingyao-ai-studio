"""FastAPI service for the AI anime short-video APK."""
import json
import uuid
from pathlib import Path
from datetime import datetime
import socket
import uuid
import uvicorn
from fastapi import FastAPI, UploadFile, File, Form, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import pipeline
import local_ai
import drafts_store
import characters_store
from comfy_client import ComfyClient
from config import OUTPUTS, TEMP

app = FastAPI(title='AnimeVideoFactory API', version='1.0')
app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_methods=['*'], allow_headers=['*'])


class Shot(BaseModel):
    visual: str = ''
    motion: str = 'slow cinematic camera push-in, subtle natural motion'
    text: str = ''


class JobRequest(BaseModel):
    shots: list[Shot] = Field(..., min_length=1)
    style: str = 'Japanese anime cel-shaded, soft cinematic lighting, Kyoto Animation style'
    character: str = 'blue-haired maid girl with whale-fin ornaments, black-and-white maid dress'
    voice: str = 'zh-CN-XiaoxiaoNeural'
    clone_api: str | None = None
    clone_id: str | None = None
    character_id: str | None = None
    character_ref: str = ''
    shot_duration: float = 3.2


class BackendRequest(BaseModel):
    url: str = 'http://127.0.0.1:8188'
    profile: str = 'local'


class SpeakRequest(BaseModel):
    text: str
    voice_id: str = ''


class DraftEditRequest(BaseModel):
    id: str = ''
    name: str = ''
    source: str = ''
    edit: dict = Field(default_factory=dict)
    voice: str = ''
    mute_original: bool = False


def lan_ips() -> list:
    """Return reachable LAN IPv4 addresses so the phone app can suggest a backend URL."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith('127.'):
                ips.append(ip)
    except Exception:
        pass
    return [ip for ip in ips if not ip.startswith('169.254.')]


@app.get('/health')
def health():
    url = pipeline.COMFY_URL['value']
    return {
        'api': 'ok',
        'comfy_url': url,
        'comfy_online': ComfyClient(url).health(),
        'profile': pipeline.PROFILE['name'],
        'tts_clone_online': bool(local_ai.clone_health()),
        'tts_clone_ready': local_ai.VENV_PY.is_file() and local_ai.REF_XIAOBA.is_file(),
        'asr_ready': (local_ai.CLONE_ROOT / 'models' / 'whisper-small').is_dir(),
        'lan_ips': lan_ips(),
        'suggested_backend': ('http://' + lan_ips()[0] + ':8000') if lan_ips() else '',
    }


@app.post('/config/comfy')
def set_comfy(req: BackendRequest):
    pipeline.set_backend(req.url, req.profile)
    return {'ok': True, 'comfy_url': pipeline.COMFY_URL['value'],
            'profile': pipeline.PROFILE['name'], 'params': pipeline.get_profile()}


@app.post('/jobs')
def create_job(req: JobRequest):
    return pipeline.create_job(req.model_dump())


@app.get('/jobs')
def list_jobs():
    return pipeline.list_jobs()


@app.get('/jobs/{job_id}')
def get_job(job_id: str):
    return pipeline.get_job(job_id)


@app.get('/drafts')
def list_drafts():
    """Local drafts: both in-progress edits and finished videos."""
    return {'drafts': drafts_store.list_all()}


@app.get('/drafts/files/{filename}')
def draft_file(filename: str):
    p = drafts_store.FILES / filename
    if not p.is_file() or p.parent != drafts_store.FILES:
        raise HTTPException(404, 'not found')
    mt = 'video/mp4' if p.suffix.lower() == '.mp4' else 'image/jpeg'
    return FileResponse(p, media_type=mt)


@app.post('/drafts/upload')
async def upload_draft(file: UploadFile = File(...), name: str = Form(''),
                       cover: str = Form(''), duration: float = Form(0)):
    data = await file.read()
    if not data or len(data) > 400 * 1024 * 1024:
        raise HTTPException(400, 'empty or too large video')
    return drafts_store.register_upload(data, file.filename or 'video.mp4',
                                        name=name, cover_data=cover, duration=duration)


@app.post('/drafts/save')
def save_draft(req: DraftEditRequest):
    try:
        return drafts_store.save_edit(req.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post('/drafts/export')
def export_draft(req: DraftEditRequest):
    try:
        return drafts_store.export_edit(req.model_dump(),
                                        comfy_url=pipeline.COMFY_URL['value'])
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, str(e)[:400])


@app.post('/drafts/export_file')
async def export_phone_draft(file: UploadFile = File(...), payload: str = Form('{}')):
    """Render a phone-local draft: source video stays on the phone, only used for this render."""
    try:
        info = json.loads(payload or '{}')
    except Exception:
        raise HTTPException(400, 'invalid payload')
    data = await file.read()
    if not data or len(data) > 400 * 1024 * 1024:
        raise HTTPException(400, 'empty or too large video')
    ext = Path(file.filename or '').suffix.lower()
    if ext not in ('.mp4', '.mov', '.m4v', '.webm', '.mkv', '.avi'):
        ext = '.mp4'
    name = 'phone_src_' + uuid.uuid4().hex[:10] + ext
    p = drafts_store.FILES / name
    p.write_bytes(data)
    try:
        info['source'] = '/drafts/files/' + name
        return drafts_store.export_edit(info, comfy_url=pipeline.COMFY_URL['value'], persist=False)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, str(e)[:400])
    finally:
        p.unlink(missing_ok=True)


@app.post('/drafts/cleanup/{filename}')
def cleanup_render(filename: str):
    """Remove a transient render produced for a phone-local draft."""
    p = drafts_store.FILES / filename
    if p.is_file() and p.parent == drafts_store.FILES and (
            filename.startswith(('edit_', 'cov_new'))):
        p.unlink(missing_ok=True)
    return {'ok': True}


@app.get('/drafts/{did}')
def get_draft(did: str):
    rec = drafts_store.get_draft(did)
    if not rec:
        raise HTTPException(404, 'not found')
    return rec


@app.delete('/drafts/{did}')
def delete_draft(did: str):
    return {'ok': drafts_store.delete_draft(did)}


@app.get('/outputs/{filename}')
def get_output(filename: str):
    p = OUTPUTS / filename
    if not p.exists() or p.parent != OUTPUTS:
        raise HTTPException(404, 'not found')
    return FileResponse(p, media_type='video/mp4', filename=filename)


@app.get('/characters')
def list_characters():
    return {'characters': characters_store.list_all()}


@app.post('/characters/upload_ref')
async def upload_phone_ref(ref: UploadFile = File(...)):
    """Temporary upload of a phone-local character reference for AI generation only."""
    data = await ref.read()
    if not data or len(data) > 8 * 1024 * 1024:
        raise HTTPException(400, 'empty or too large reference image')
    url = characters_store.save_reference(data, 'phone')
    if not url:
        raise HTTPException(400, 'invalid reference image')
    return {'reference': url}


@app.get('/characters/files/{filename}')
def character_file(filename: str):
    p = characters_store.FILES / filename
    if not p.is_file() or p.parent != characters_store.FILES:
        raise HTTPException(404, 'not found')
    return FileResponse(p, media_type='image/jpeg')


@app.post('/characters')
async def create_character(name: str = Form(...), description: str = Form(''),
                           prompt: str = Form(''), tags: str = Form(''),
                           ref: UploadFile | None = File(None)):
    if not name.strip():
        raise HTTPException(400, 'name required')
    reference = ''
    if ref is not None:
        data = await ref.read()
        if data:
            reference = characters_store.save_reference(data, 'new')
    return characters_store.create(name, description, prompt,
                                   tags=[t for t in tags.split(',') if t.strip()],
                                   reference=reference)


@app.put('/characters/{cid}')
async def update_character(request: Request, cid: str, name: str | None = Form(None),
                           description: str | None = Form(None),
                           prompt: str | None = Form(None),
                           tags: str | None = Form(None),
                           ref: UploadFile | None = File(None)):
    fields = {}
    if 'application/json' in (request.headers.get('content-type') or ''):
        try:
            body = await request.json()
        except Exception:
            body = {}
        for k in ('name', 'description', 'prompt', 'tags', 'avatar', 'reference'):
            if k in body:
                fields[k] = body[k]
        if isinstance(fields.get('tags'), str):
            fields['tags'] = [t.strip() for t in fields['tags'].split(',') if t.strip()]
    else:
        for k, v in (('name', name), ('description', description), ('prompt', prompt)):
            if v is not None:
                fields[k] = v.strip()
        if tags is not None:
            fields['tags'] = [t.strip() for t in tags.split(',') if t.strip()]
    if ref is not None:
        data = await ref.read()
        if data:
            url = characters_store.save_reference(data, cid)
            if url:
                fields['avatar'] = url
                fields['reference'] = url
    rec = characters_store.update(cid, **fields)
    if not rec:
        raise HTTPException(404, 'not found')
    return rec


@app.delete('/characters/{cid}')
def remove_character(cid: str):
    ok = characters_store.delete(cid)
    if not ok:
        raise HTTPException(400, 'built-in character cannot be deleted')
    return {'ok': True}


@app.get('/voices')
def voices():
    return {'voices': local_ai.list_voices(), 'clone_online': bool(local_ai.clone_health())}


@app.post('/tts/clone/start')
def start_clone():
    local_ai.start_clone(pipeline.COMFY_URL['value'])
    return {'ok': True, 'health': local_ai.clone_health()}


@app.post('/tts/clone/stop')
def stop_clone():
    local_ai.stop_clone()
    return {'ok': True, 'health': local_ai.clone_health()}


@app.post('/tts/clone')
async def clone_voice(sample: UploadFile = File(...), speaker_id: str = Form(...),
                      prompt_text: str = Form('')):
    """Register a custom zero-shot voice sample for local CosyVoice2 cloning."""
    if speaker_id in ('xiaoba', 'default') or not speaker_id.replace('_', '').isalnum():
        raise HTTPException(400, 'invalid speaker_id')
    data = await sample.read()
    ext = Path(sample.filename or '').suffix.lower()
    if ext not in ('.wav', '.mp3', '.m4a', '.flac', '.ogg'):
        ext = '.wav'
    try:
        return local_ai.register_voice(speaker_id, data, ext=ext, prompt_text=prompt_text.strip())
    except RuntimeError as e:
        raise HTTPException(400, str(e))


@app.post('/tts/speak')
def tts_speak(req: SpeakRequest):
    """One-shot voice preview for the '智能配音' panel in the editor UI."""
    import media
    text = (req.text or '').strip()
    if not text:
        raise HTTPException(400, 'empty text')
    if len(text) > 200:
        raise HTTPException(400, 'text too long')
    was_online = bool(local_ai.clone_health())
    ext = '.wav' if req.voice_id else '.mp3'
    dest = TEMP / f'speak_{uuid.uuid4().hex[:10]}{ext}'
    try:
        if req.voice_id:
            media.tts(text, dest, clone_id=req.voice_id,
                      comfy_url=pipeline.COMFY_URL['value'])
        else:
            media.tts(text, dest, rate='-5%')
        if not dest.is_file() or dest.stat().st_size < 500:
            raise RuntimeError('配音生成失败')
        return FileResponse(dest, media_type='audio/wav' if ext == '.wav' else 'audio/mpeg')
    except Exception as e:
        raise HTTPException(500, str(e))
    finally:
        if req.voice_id and local_ai._clone_proc is not None and not was_online:
            local_ai.stop_clone()


@app.post('/asr')
async def asr(file: UploadFile = File(...)):
    """Transcribe an uploaded audio/video file with local whisper-small; return timed subtitles + storyboard."""
    dest = TEMP / ('asr_' + (file.filename or 'input').replace('/', '_').replace('\\', '_'))
    dest.write_bytes(await file.read())
    try:
        data = local_ai.asr_transcribe(dest)
        segments = data.get('segments', [])
        return {'text': data.get('text', ''), 'segments': segments,
                'storyboard': local_ai.segments_to_storyboard(segments),
                'device': data.get('device', '')}
    except Exception as e:
        raise HTTPException(500, str(e))


if __name__ == '__main__':
    uvicorn.run(app, host='0.0.0.0', port=8000)
