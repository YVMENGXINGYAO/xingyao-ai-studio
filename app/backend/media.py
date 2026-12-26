"""Subtitles, TTS, ASR and seamless multi-shot concatenation via FFmpeg."""
import asyncio
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from config import FFMPEG, FONT


def run_ff(args: list, check=True):
    r = subprocess.run([FFMPEG, '-y', '-loglevel', 'error'] + args,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if check and r.returncode:
        raise RuntimeError(r.stderr.decode('utf-8', 'ignore')[-1200:])
    return r


def make_subtitle(text: str, dest: Path, width: int, height: int, size: int = 26):
    im = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    font = ImageFont.truetype(FONT, size)
    box = d.textbbox((0, 0), text, font=font, stroke_width=2)
    tw = box[2] - box[0]
    x = (width - tw) // 2
    y = height - int(height * 0.095)
    d.text((x, y), text, font=font, fill=(255, 255, 255, 255),
           stroke_width=2, stroke_fill=(0, 0, 0, 235))
    im.save(dest)


def tts(text: str, dest: Path, voice: str = 'zh-CN-XiaoxiaoNeural',
        rate: str = '-5%', clone_api: str = None, clone_id: str = None,
        comfy_url: str = None):
    """Local CosyVoice2 clone when clone_id is set; optional external clone_api; else edge-tts."""
    if clone_id and not clone_api:
        import local_ai
        return local_ai.clone_synth(text, dest, speaker_id=clone_id, comfy_url=comfy_url)
    if clone_api and clone_id:
        import httpx
        r = httpx.post(f'{clone_api.rstrip("/")}/tts', json={
            'text': text, 'speaker_id': clone_id, 'language': 'zh'}, timeout=120)
        r.raise_for_status()
        dest.write_bytes(r.content)
        return dest
    import edge_tts
    last_err = None
    for attempt in range(3):
        try:
            if dest.exists():
                dest.unlink()
            asyncio.run(edge_tts.Communicate(text, voice, rate=rate).save(str(dest)))
            return dest
        except Exception as e:
            last_err = e
    # Offline fallback: silent 0.1s clip so the video pipeline never breaks
    print('TTS unavailable, using silence:', last_err, flush=True)
    run_ff(['-f', 'lavfi', '-i', 'anullsrc=r=24000:cl=mono', '-t', '0.1', str(dest)])
    return dest


def transcribe(path: Path) -> list:
    """Return [{start, end, text}] using the local whisper-small model."""
    import local_ai
    return local_ai.asr_transcribe(Path(path)).get('segments', [])


def _standardize(src: Path, dest: Path, duration: float, width: int, height: int,
                 fps: int, subtitle: str = None):
    args = ['-t', f'{duration:.3f}', '-i', str(src)]
    if subtitle:
        png = dest.with_suffix('.sub.png')
        make_subtitle(subtitle, png, width, height)
        args += ['-i', str(png)]
        filters = [
            f'[0:v]scale={width}:{height}:flags=lanczos,fps={fps},setsar=1,format=yuv420p[base]',
            f"[base][1:v]overlay=0:0:enable='between(t,0.15,{max(0.2, duration - 0.15):.2f})'[v]",
        ]
        map_v = '[v]'
    else:
        filters = [f'scale={width}:{height}:flags=lanczos,fps={fps},setsar=1,format=yuv420p']
        map_v = '0:v'
    args += ['-filter_complex', ';'.join(filters), '-map', map_v,
             '-an', '-c:v', 'libx264', '-crf', '18', '-preset', 'fast', str(dest)]
    run_ff(args)


def concat_shots(shots: list, out_path: Path, width: int = 640, height: int = 360,
                 fps: int = 24, shot_duration: float = 3.2, crossfade: float = 0.12,
                 voices: list = None, voice_offsets: list = None, ambient: bool = True,
                 subtitles: list = None):
    """ shots: list of video Path. Smooth crossfade + per-shot subtitles + voice mix. """
    temp = out_path.parent / 'concat_work'
    temp.mkdir(parents=True, exist_ok=True)
    std = []
    for i, src in enumerate(shots):
        dst = temp / f'std_{i:02d}.mp4'
        sub = subtitles[i] if subtitles and i < len(subtitles) else None
        _standardize(Path(src), dst, shot_duration, width, height, fps, subtitle=sub)
        std.append(dst)

    # Crossfade chain
    if len(std) == 1:
        video_out = std[0]
    else:
        cmd = ['-i', str(std[0])]
        for p in std[1:]:
            cmd += ['-i', str(p)]
        offset = shot_duration - crossfade
        chain = f'[0:v]setpts=PTS-STARTPTS[v0]'
        for i in range(1, len(std)):
            prev = f'v{i-1}' if i == 1 else f'x{i-1}'
            label = f'v{i}'
            chain += f';[{prev}][{i}:v]xfade=transition=fade:duration={crossfade}:offset={offset * i:.3f}[{label}]'
        chain += f';[v{len(std)-1}]format=yuv420p[vout]'
        video_out = temp / 'video_only.mp4'
        run_ff(cmd + ['-filter_complex', chain, '-map', '[vout]',
                      '-c:v', 'libx264', '-crf', '18', '-preset', 'fast', str(video_out)])

    # Audio: voice lines over a silent bed (ComfyUI clips carry no audio by default)
    total = shot_duration * len(std) - crossfade * (len(std) - 1)
    voice_inputs = []
    mix_labels = []
    count = 0
    for v, off in zip(voices or [], voice_offsets or []):
        if v and Path(v).exists() and Path(v).stat().st_size > 1000:
            count += 1
            voice_inputs += ['-i', str(v)]  # input 0 is the silent bed
            mix_labels.append(f'[{count}:a]adelay={int(off * 1000)}|{int(off * 1000)},volume=1.5[vo{count}]')
    audio_inputs = ['-f', 'lavfi', '-i', f'anullsrc=r=44100:cl=stereo'] + voice_inputs
    if mix_labels:
        chain = ';'.join(mix_labels) + ';'
        chain += '[0:a]' + ''.join(f'[vo{j}]' for j in range(1, count + 1))
        chain += f'amix=inputs={1 + count}:duration=first:normalize=0,alimiter=limit=0.95[aout]'
    else:
        chain = '[0:a]anull[aout]'
    mix_path = temp / 'audio.m4a'
    run_ff(audio_inputs + ['-filter_complex', chain, '-map', '[aout]',
                           '-t', f'{total:.3f}', '-c:a', 'aac', '-b:a', '192k', str(mix_path)])
    run_ff(['-i', str(video_out), '-i', str(mix_path), '-map', '0:v', '-map', '1:a',
            '-c:v', 'copy', '-c:a', 'copy', '-shortest', '-movflags', '+faststart', str(out_path)])
    return out_path
