"""Offline Space-key rehearsal. All paths come from the chosen local manifest."""
import json
import math
from pathlib import Path
import re
import subprocess
from threading import Lock
from time import perf_counter
import uuid

from strikezone.judgment.video_pipeline import VideoPipeline, metadata, validate_config


SECONDS = 4.5


def interval(info, seconds):
    """Return a half-open range ending at the last frame visible at the keypress."""
    fps, count = info['fps'], info['frames']
    if (type(seconds) not in (int, float) or not math.isfinite(seconds)
            or seconds < 0 or seconds > count / fps + .05):
        raise ValueError('영상 안에서 시점을 선택하세요.')
    stop = min(count, math.floor(seconds * fps + 1e-7) + 1)
    if stop < 3:
        raise ValueError('영상이 조금 더 진행된 뒤 Space를 누르세요.')
    return max(0, stop - round(SECONDS * fps)), stop


def extract(ffmpeg, video, info, first, stop, output):
    # Practice inputs are CFR. Seek before the input with accurate transcoding,
    # so the cut isn't rounded back to a key frame. Preserve decoded pixels.
    command = [
        str(ffmpeg), '-nostdin', '-loglevel', 'error', '-ss', f"{first/info['fps']:.9f}",
        '-i', str(video), '-map', '0:v:0', '-an', '-frames:v', str(stop-first),
        '-c:v', 'libx264', '-preset', 'ultrafast', '-qp', '0', '-threads', '4',
        '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(output),
    ]
    subprocess.run(command, check=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    clip = metadata(output)
    if clip['frames'] != stop-first or any(clip[k] != info[k] for k in ('width', 'height')):
        raise ValueError('선택한 구간의 프레임 수 또는 해상도가 맞지 않습니다.')


class Practice:
    def __init__(self, manifest, args):
        manifest = Path(manifest).resolve()
        self.paths, self.sources = [], []
        self.ffmpeg = args.ffmpeg
        self.pipeline = VideoPipeline.for_desktop(args.inference, args.ffmpeg)
        self.busy = Lock()
        for item in json.loads(manifest.read_text(encoding='utf-8-sig'))['sources']:
            filename = item['file']
            if not re.fullmatch(r'[\w-]+\.mp4', filename, re.I):
                raise ValueError('테스트 영상은 설정 파일과 같은 폴더의 MP4만 사용할 수 있습니다.')
            path = (manifest.parent / filename).resolve(strict=True)
            if path.parent != manifest.parent:
                raise ValueError('테스트 영상 경로를 확인하세요.')
            info = metadata(path)
            points = item['plate_points']
            validate_config(dict(plate_points=points, trigger_frame=0, trigger_source='first_frame'), info)
            cues = item['cues']
            if not cues or any(not 0 <= cue['start'] < info['frames']/info['fps'] for cue in cues):
                raise ValueError('투구 시작 위치가 영상 범위를 벗어났습니다.')
            self.paths.append(path)
            self.sources.append(dict(**info, label=item['label'], plate_points=points, cues=cues))
        if not self.sources:
            raise ValueError('테스트 영상이 없습니다.')

    def get(self, handler, path):
        if path == '/api/practice':
            return handler.reply(dict(sources=self.sources, seconds=SECONDS))
        match = re.fullmatch(r'/practice/([0-9]{1,4})\.mp4', path)
        if match and int(match[1]) < len(self.paths):
            return handler.file(self.paths[int(match[1])], 'video/mp4')
        return handler.reply({'error': '영상 없음'}, 404)

    def submit(self, data, jobs, root, pool, register):
        index = data.get('source') if isinstance(data, dict) else None
        if type(index) is not int or not 0 <= index < len(self.sources):
            raise ValueError('테스트 영상을 다시 선택하세요.')
        info = self.sources[index]
        first, stop = interval(info, data.get('time'))
        if not self.busy.acquire(blocking=False):
            return {'error': '이미 투구를 분석하고 있어요.'}, 409
        job = uuid.uuid4().hex
        stamp = dict(job=job, start=first/info['fps'], end=stop/info['fps'],
                     first_frame=first, last_frame=stop-1, source=index)
        jobs[job] = dict(status='queued', message='투구 구간 준비 중')
        try:
            future = pool.submit(self.run, jobs, root/job, stamp)
        except Exception:
            self.busy.release()
            raise
        register(future)
        return stamp, 202

    def run(self, jobs, folder, stamp):
        began = perf_counter()
        index, job = stamp['source'], stamp['job']
        info = self.sources[index]
        def progress(message):
            if jobs[job]['status'] != 'done':
                jobs[job] = dict(status='running', message=message)

        def decision(result):
            # Publish the judgment as soon as inference finishes, before the
            # much slower annotated replay has been encoded and verified.
            jobs[job] = dict(status='done', **stamp, replay_ready=False,
                             elapsed=round(perf_counter()-began, 3),
                             **{k: result.get(k) for k in ('preview', 'reason', 'confidence',
                                 'zone', 'position', 'inference', 'zone_session', 'ball_search')})
            self.busy.release()

        try:
            folder.mkdir()
            clip = folder/'upload.mp4'
            progress('직전 투구 구간 추출 중')
            extract(self.ffmpeg, self.paths[index], info, stamp['first_frame'], stamp['last_frame']+1, clip)
            stamp['extract_seconds'] = round(perf_counter()-began, 3)
            config = dict(trigger_source='first_frame', trigger_frame=0, reference_frame=None,
                          plate_points=info['plate_points'], practice=stamp)
            progress('공 검출 준비 중')
            self.pipeline.run(clip, config, folder, progress, on_decision=decision)
            jobs[job] = dict(jobs[job], replay_ready=True)
        except Exception as exc:
            if jobs[job]['status'] == 'done':
                jobs[job] = dict(jobs[job], replay_error='리플레이 생성 실패')
            else:
                jobs[job] = dict(status='error', message=f'분석 실패 · {exc}')
                self.busy.release()
            import traceback
            traceback.print_exc()
