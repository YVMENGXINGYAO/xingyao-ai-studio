"""End-to-end shot pipeline: storyboard -> keyframe -> I2V -> TTS -> concat."""
import threading
import time
import uuid
from pathlib import Path
from comfy_client import ComfyClient
from config import LOCAL_PROFILE, REMOTE_PROFILE, TEMP, OUTPUTS
from media import concat_shots, tts, transcribe
import characters_store

JOBS = {}
_lock = threading.Lock()
COMFY_URL = {'value': 'http://127.0.0.1:8188'}
PROFILE = {'name': 'local'}


def set_backend(url: str, profile: str = 'local'):
    COMFY_URL['value'] = url.rstrip('/')
    PROFILE['name'] = profile if profile in ('local', 'remote') else 'local'


def get_profile():
    return REMOTE_PROFILE if PROFILE['name'] == 'remote' else LOCAL_PROFILE


def _update(job_id, status, progress, step, **extra):
    with _lock:
        job = JOBS[job_id]
        job.update(status=status, progress=progress, step=step)
        job.update(extra)


def _run_job(job_id, payload):
    client = ComfyClient(COMFY_URL['value'])
    prof = get_profile()
    job_dir = TEMP / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    shots = payload.get('shots') or []
    if not shots:
        raise ValueError('shots must not be empty')
    style = payload.get('style', 'Japanese anime cel-shaded, soft cinematic lighting, high detail')
    character = payload.get('character', 'blue-haired maid girl with whale-fin ornaments, black-and-white maid dress')
    voice = payload.get('voice', 'zh-CN-XiaoxiaoNeural')
    clone_api = payload.get('clone_api')
    clone_id = payload.get('clone_id')
    shot_duration = float(payload.get('shot_duration', 3.2))
    char_rec = characters_store.get(payload['character_id']) if payload.get('character_id') else None
    if char_rec:
        character = character or char_rec.get('description') or char_rec.get('prompt', '')
    ref_path = characters_store.resolve_reference(
        payload.get('character_ref') or (char_rec.get('reference') if char_rec else '')
    )

    try:
        _update(job_id, 'running', 5, 'connecting to ComfyUI')
        if not client.health():
            raise RuntimeError(f'ComfyUI not reachable at {COMFY_URL["value"]}')

        ref_name = client.upload_image(ref_path) if ref_path else None
        wf_t2i = client.load_workflow('sd15_anime_ref_6gb.json' if ref_name else prof['workflow_t2i'])
        wf_i2v = client.load_workflow(prof['workflow_i2v'])
        clip_paths, voice_paths, voice_offsets = [], [], []
        voice_tasks = []
        total = len(shots)

        for i, shot in enumerate(shots):
            base = 10 + int(80 * i / total)
            desc = shot.get('visual') or shot.get('text', '')
            line = shot.get('text', '')
            prompt = f'{style}, {character}, {desc}, cinematic anime film still, no text'
            if ref_name:
                prompt += ', same character as reference, consistent face and outfit'

            _update(job_id, 'running', base, f'shot {i+1}/{total}: keyframe')
            if ref_name:
                h = client.run(wf_t2i, {
                    '1:image': ref_name,
                    '2:width': prof['width'],
                    '2:height': prof['height'],
                    '3:text': prompt,
                    '7:steps': prof['steps'],
                })
            else:
                h = client.run(wf_t2i, {
                    '1:text': prompt,
                    '2:width': prof['width'],
                    '2:height': prof['height'],
                    '3:steps': prof['steps'],
                })
            files = client.outputs_of(h)
            if not files:
                raise RuntimeError(f'no keyframe output for shot {i+1}')
            keyframe = client.download(files[0], job_dir / f'key_{i:02d}.png')
            img_name = client.upload_image(keyframe)

            _update(job_id, 'running', base + int(40 / total), f'shot {i+1}/{total}: animate')
            motion = shot.get('motion', 'slow cinematic camera push-in, subtle natural motion, smooth cel animation')
            h = client.run(wf_i2v, {
                '1:image': img_name,
                '2:text': f'{motion}, {character}, consistent appearance, no text',
                '7:width': prof['width'],
                '7:height': prof['height'],
                '7:length': prof['frames'],
                '8:steps': prof['steps'],
            })
            vids = [f for f in client.outputs_of(h) if f['filename'].endswith(('.mp4', '.webm'))]
            if not vids:
                raise RuntimeError(f'no video output for shot {i+1}')
            clip_paths.append(client.download(vids[0], job_dir / f'clip_{i:02d}.mp4'))

            if line:
                suffix = '.wav' if clone_id and not clone_api else '.mp3'
                vpath = job_dir / f'voice_{i:02d}{suffix}'
                voice_tasks.append((line, vpath, i * shot_duration + 0.25))
                voice_paths.append(vpath)
                voice_offsets.append(i * shot_duration + 0.25)

        # Voice synthesis runs AFTER all ComfyUI shots, so the 6GB GPU is never shared
        if voice_tasks:
            _update(job_id, 'running', 90, 'synthesizing voice')
            local_clone = bool(clone_id and not clone_api)
            if local_clone:
                import local_ai
                local_ai.free_comfy(COMFY_URL['value'])
            try:
                for line, vpath, offset in voice_tasks:
                    tts(line, vpath, voice=voice, clone_api=clone_api,
                        clone_id=clone_id, comfy_url=COMFY_URL['value'])
            finally:
                if local_clone:
                    import local_ai
                    local_ai.stop_clone()

        _update(job_id, 'running', 92, 'compositing subtitles and crossfade')
        out = OUTPUTS / f'{job_id}.mp4'
        clip_dur = float(payload.get('actual_clip_duration', shot_duration))
        concat_shots(clip_paths, out,
                     width=prof['width'], height=prof['height'],
                     shot_duration=clip_dur,
                     voices=voice_paths, voice_offsets=voice_offsets,
                     subtitles=[s.get('text', '') for s in shots])
        _update(job_id, 'done', 100, 'finished', output=f'/outputs/{out.name}')
    except Exception as e:
        _update(job_id, 'error', 0, 'failed', error=str(e))


def create_job(payload: dict) -> dict:
    job_id = uuid.uuid4().hex[:12]
    with _lock:
        JOBS[job_id] = dict(id=job_id, status='queued', progress=0, step='queued', output=None, error=None)
    threading.Thread(target=_run_job, args=(job_id, payload), daemon=True).start()
    return JOBS[job_id]


def get_job(job_id) -> dict:
    with _lock:
        return dict(JOBS.get(job_id, {'id': job_id, 'status': 'not_found'}))


def list_jobs() -> list:
    with _lock:
        return [dict(v) for v in JOBS.values()]


def asr_file(path: Path) -> list:
    return transcribe(path)
