"""Local judgment UI with optional Android TCP clip capture."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from threading import Condition, Lock
import uuid
from urllib.parse import urlparse, parse_qs, unquote

import cv2

if __package__:
    from .plate_memory import DesktopAPI
else:
    from plate_memory import DesktopAPI

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from strikezone.judgment.video_pipeline import VideoPipeline, metadata, resolve_plate, validate_config, read_video_frames
from strikezone.pose.clip_start import select_pitch_start
from strikezone.transport.phone_receiver import PhoneReceiver


def register_clip(folder, **extra):
    info = dict(id=folder.name, **metadata(folder/'upload.mp4'), **extra)
    (folder/'metadata.json').write_text(json.dumps(info), encoding='utf8')
    return info


def clip_source(folder):
    """Missing or damaged capture metadata cannot establish the timing of a catch."""
    try:
        info = json.loads((folder / 'metadata.json').read_text(encoding='utf8'))
    except (OSError, ValueError, RecursionError):
        return 'upload'
    return 'phone' if isinstance(info, dict) and info.get('source') == 'phone' else 'upload'


class VideoPhone:
    """One local file selected at startup, with the playhead supplied only on capture."""
    def __init__(self, path, ffmpeg):
        self.path = Path(path).resolve(strict=True)
        if not self.path.is_file() or self.path.suffix.lower() != '.mp4':
            raise ValueError('폰 대신 사용할 MP4 파일을 선택하세요.')
        self.ffmpeg = ffmpeg
        self.connection_id = uuid.uuid4().hex
        self.busy = Lock()

    def status(self):
        return dict(enabled=True, connected=True, busy=self.busy.locked(), video_phone=True,
                    connection_id=self.connection_id, host=None, port=None, peer=None)

    def close(self):
        pass  # No listener, camera, or persistent file handle.

    def capture(self, output, data):
        if not isinstance(data, dict):
            raise ValueError('영상 재생 위치를 확인하세요.')
        seconds, plate_only = data.get('time'), data.get('plate_only', False)
        if (type(seconds) not in (float, int) or not 0 <= seconds < 1e9 or type(plate_only) is not bool):
            raise ValueError('영상 재생 위치를 확인하세요.')
        if seconds < .1 and not plate_only:
            raise ValueError('영상을 재생한 뒤 포구 직후에 Space를 누르세요.')
        if not self.busy.acquire(blocking=False):
            raise RuntimeError('이미 영상을 가져오고 있어요.')
        try:
            # VFR sources must be sampled by presentation time, never frame-count / mean FPS.
            # Include a short preroll for the frame held on screen at a seek boundary.
            fps = 30
            end = math.floor(seconds * fps + 1e-7) + 1
            first = max(0, end - (1 if plate_only else round(4.5 * fps)))
            seek = max(0, first - 15)
            vf = f'fps={fps}:start_time=0:round=up,trim=start_frame={first-seek},setpts=PTS-STARTPTS'
            command = [
                str(self.ffmpeg), '-nostdin', '-loglevel', 'error', '-ss', f'{seek/fps:.9f}',
                '-i', str(self.path), '-map', '0:v:0', '-an', '-vf', vf,
                '-frames:v', str(end-first), '-c:v', 'libx264', '-preset', 'ultrafast',
                '-qp', '0', '-threads', '4', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(output),
            ]
            # Like the Android receiver, create the per-capture directory before writing.
            output.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(command, check=True, timeout=25, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return dict(connection_id=self.connection_id, payload_length=output.stat().st_size)
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError('영상 추출 시간 초과') from exc
        except subprocess.CalledProcessError as exc:
            if sys.stderr is not None:
                detail = (exc.stderr or b'').decode('utf-8', errors='replace').strip()
                print(f'VideoPhone FFmpeg ({exc.returncode}): {detail[-1500:]}', file=sys.stderr)
            raise ValueError('선택한 시점의 영상을 가져오지 못했어요.') from exc
        finally:
            self.busy.release()


def capture_phone_clip(root, phone, *capture_args):
    # A successful DUMP enters the same clip layout as a browser upload.
    folder = root/uuid.uuid4().hex
    path = folder/'upload.mp4'
    try:
        transfer = phone.capture(path, *capture_args)
        read_video_frames(path, 0, 1)
        return register_clip(folder, source='phone', connection_id=transfer['connection_id'],
                             bytes=transfer['payload_length'])
    except Exception:
        # Remove only this failed request's files, never a previous capture.
        path.unlink(missing_ok=True)
        (folder/'metadata.json').unlink(missing_ok=True)
        if folder.exists() and not any(folder.iterdir()):
            folder.rmdir()
        raise


DEMO_MIME = {
    '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
    '.png': 'image/png', '.svg': 'image/svg+xml', '.woff2': 'font/woff2',
    '.jpg': 'image/jpeg', '.webp': 'image/webp', '.txt': 'text/plain; charset=utf-8',
    '.wav': 'audio/wav',
}


def create_server(args, phone=None, *, demo_ui=None, phone_error=None,
                  plate_memory=None, inference_status=None):
    desktop = DesktopAPI(plate_memory, inference_status)
    practice = getattr(args, 'practice', None)
    video_phone = isinstance(phone, VideoPhone)
    root=args.output.resolve();root.mkdir(parents=True,exist_ok=True)
    jobs={};pool=ThreadPoolExecutor(max_workers=1);pipeline=None
    if demo_ui is not None:
        demo_ui = Path(demo_ui).resolve()
    lock = Lock()
    pending = set()
    changes = Condition()

    def publish(job, **updates):
        # Replace snapshots atomically. Encoding progress must not erase a call.
        with changes:
            previous = jobs.get(job, {})
            jobs[job] = dict(previous, revision=previous.get('revision', 0) + 1, **updates)
            changes.notify_all()

    def snapshot(job, query):
        # A waiting UI wakes up on the very next change, including on_decision.
        # Clients without a revision (legacy UI and practice) still poll normally.
        after = parse_qs(query).get('after', [None])[0]
        with changes:
            state = jobs.get(job, {'status': 'unknown'})
            if (state['status'] in ('queued', 'running') and 'revision' in state
                    and str(state['revision']) == after):
                changes.wait_for(lambda: jobs[job] is not state, timeout=1)
                state = jobs[job]
            return state

    def finished(item):
        with lock:
            pending.discard(item)

    def register(future):
        with lock:
            pending.add(future)
        future.add_done_callback(finished)

    def run_job(job,source,config,folder):
        nonlocal pipeline
        try:
            publish(job, status='running', message='모델 준비 중')
            if pipeline is None:
                if getattr(args, 'inference', None) is not None:
                    pipeline = VideoPipeline.for_desktop(args.inference, args.ffmpeg)
                else:
                    pipeline = VideoPipeline(args.pose_model,args.ball_model,args.ffmpeg,args.device)
            def progress(message):
                publish(job, message=message)

            def decision(result):
                # The video is not playable yet. Only publish the call here.
                publish(job, preview=result['preview'], zone_session=result.get('zone_session'),
                        message='결과 영상 생성 중')

            r = pipeline.run(source, config, folder, progress, on_decision=decision)
            publish(job, status='done', message='분석 완료', preview=r['preview'], reason=r['reason'],
                    zone=r['zone'], position=r['position'], zone_session=r['zone_session'])
        except Exception as exc:
            message = '판정은 완료했지만 결과 영상을 만들지 못했어요.' if 'preview' in jobs[job] else str(exc)
            publish(job, status='error', message=message)

    class Handler(BaseHTTPRequestHandler):
        def local_request(self):
            port = self.server.server_port
            host = self.headers.get('Host')
            return (host in (f'127.0.0.1:{port}', f'localhost:{port}')
                    and len(self.headers.get_all('Host', [])) == 1
                    and self.headers.get_all('Origin', []) in ([], [f'http://{host}'])
                    and self.headers.get('Sec-Fetch-Site') not in ('cross-site', 'same-site'))

        def demo_asset(self, name):
            # Only the UI's asset tree, including on Windows (no drives, ADS or UNC paths).
            name = unquote(name)
            if all(re.fullmatch(r'[a-zA-Z0-9_-][a-zA-Z0-9_.-]*', part) for part in name.split('/')):
                assets = demo_ui / 'demo'
                file = (assets / name).resolve()
                mime = DEMO_MIME.get(file.suffix.lower())
                if mime and file.is_relative_to(assets):
                    return self.file(file, mime)
            return self.reply({'error': '파일 없음'}, 404)

        def log_request(self, code='-', size='-'):
            if self.path not in ('/api/phone/status', '/api/inference/status') and sys.stderr is not None:
                super().log_request(code, size)

        def reply(self,value,status=200):
            body=json.dumps(value,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

        def file(self,path,mime):
            if not path.is_file():return self.reply({'error':'파일 없음'},404)
            size=path.stat().st_size;start=0;end=size-1;status=200
            requested=self.headers.get('Range')
            if requested:
                match=re.fullmatch(r'bytes=(\d+)-(\d*)',requested)
                if not match:return self.reply({'error':'지원하지 않는 범위'},416)
                start=int(match[1]);end=min(size-1,int(match[2])) if match[2] else size-1
                if start>end or start>=size:return self.reply({'error':'범위 초과'},416)
                status=206
            self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Accept-Ranges','bytes');self.send_header('Content-Length',str(end-start+1))
            if status==206:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
            self.end_headers()
            with path.open('rb') as f:
                f.seek(start);remaining=end-start+1
                try:
                    while remaining:
                        chunk=f.read(min(1024*1024,remaining))
                        if not chunk:break
                        self.wfile.write(chunk);remaining-=len(chunk)
                except ConnectionError:pass  # A player can abandon its range request when seeking.

        def do_GET(self):
            parsed=urlparse(self.path);path=parsed.path
            if (demo_ui is not None or video_phone or desktop.handles(path)) and not self.local_request():
                return self.reply({'error':'다른 사이트의 요청은 허용하지 않습니다.'},403)
            if video_phone and path == '/video-phone.mp4':
                return self.file(phone.path, 'video/mp4')
            if desktop.handles(path):
                return self.reply(*desktop.get(path))
            if practice and (path == '/api/practice' or path.startswith('/practice/')):
                return practice.get(self, path)
            if demo_ui is not None:
                if path == '/':
                    return self.file(demo_ui / ('practice.html' if practice else 'demo.html'), 'text/html; charset=utf-8')
                if path.startswith('/demo/'):
                    return self.demo_asset(path[6:])
            ui=Path(__file__).resolve().parents[1]/'ui'
            if path=='/':return self.file(ui/'judgment.html','text/html; charset=utf-8')
            if path=='/judgment.js':return self.file(ui/'judgment.js','text/javascript; charset=utf-8')
            if path=='/api/phone/status':
                if phone:
                    return self.reply(phone.status())
                status = dict(enabled=False, connected=False, busy=False)
                if phone_error:
                    status['error'] = str(phone_error)
                return self.reply(status)
            if path=='/api/history':
                items=[]
                for p in sorted(root.glob('*/result.json'),key=lambda p:p.stat().st_mtime,reverse=True)[:30]:
                    if not (p.parent/'analysis.mp4').is_file() or not (p.parent/'validation.json').is_file():continue
                    r=json.loads(p.read_text(encoding='utf8'))
                    items.append(dict(id=p.parent.name,preview=r['preview'],reason=r['reason'],position=r['position'],zone_session=r['zone_session']))
                return self.reply(items)
            if path=='/api/frame':
                try:
                    q=parse_qs(parsed.query);uid=q['id'][0];frame=int(q['frame'][0])
                    if not re.fullmatch('[0-9a-f]{32}',uid):raise ValueError('잘못된 영상 ID')
                    src=root/uid/'upload.mp4';m=metadata(src)
                    if not 0<=frame<m['frames']:raise ValueError('프레임 범위 오류')
                    im=read_video_frames(src,frame,frame+1)[frame]
                    body=cv2.imencode('.jpg',im)[1].tobytes();self.send_response(200);self.send_header('Content-Type','image/jpeg');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
                except (ValueError,KeyError) as exc:return self.reply({'error':str(exc)},400)
            match=re.fullmatch('/api/jobs/([0-9a-f]{32})',path)
            if match:return self.reply(snapshot(match[1], parsed.query))
            match=re.fullmatch(r'/media/([0-9a-f]{32})/(upload\.mp4|analysis\.mp4|poster\.jpg|result\.json|config\.json)',path)
            if match:
                uid,name=match.groups();mime='video/mp4' if name.endswith('mp4') else ('image/jpeg' if name.endswith('jpg') else 'application/json');return self.file(root/uid/name,mime)
            return self.reply({'error':'찾을 수 없음'},404)

        def do_POST(self):
            path = self.path.partition('?')[0]
            if (demo_ui is not None or video_phone or desktop.handles(path)) and not self.local_request():
                return self.reply({'error':'다른 사이트의 요청은 허용하지 않습니다.'},403)
            with lock:
                pending.add(self)
            try:
                if desktop.handles(path):
                    return self.reply(*desktop.post(path, self.headers, self.rfile))
                return self.handle_post()
            finally:
                finished(self)

        def handle_post(self):
            origin=self.headers.get('Origin')
            hosts=(f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}')
            if self.headers.get('Host') not in hosts or (origin and origin not in tuple('http://'+host for host in hosts)):
                return self.reply({'error':'다른 사이트의 요청은 허용하지 않습니다.'},403)
            try:
                length=int(self.headers.get('Content-Length','0'))
                if practice:
                    if self.path != '/api/practice':
                        return self.reply({'error':'테스트 모드에서 지원하지 않는 요청입니다.'},404)
                    if self.headers.get_content_type() != 'application/json' or not 0 < length <= 1024:
                        raise ValueError('영상 구간 요청을 확인하세요.')
                    return self.reply(*practice.submit(json.loads(self.rfile.read(length)), jobs, root, pool, register))
                if self.path=='/api/phone/capture':
                    if not phone:return self.reply({'error':'스마트폰 수신 모드가 꺼져 있습니다.'},409)
                    if self.headers.get_content_type()!='application/json' or not (
                            0 < length <= 1024 if video_phone else length == 0):
                        return self.reply({'error':'잘못된 영상 요청입니다.'},400)
                    params = (json.loads(self.rfile.read(length)),) if video_phone else ()
                    try:
                        return self.reply(capture_phone_clip(root, phone, *params))
                    except RuntimeError as exc:
                        return self.reply({'error':str(exc)},409)
                    except TimeoutError:
                        return self.reply({'error':'영상 수신 시간이 초과됐습니다. 앱에서 다시 연결하세요.'},504)
                    except (OSError,ValueError,cv2.error) as exc:
                        return self.reply({'error':f'영상 수신 실패. {exc}'},502)
                if self.path=='/api/upload':
                    if self.headers.get('Content-Type')!='application/octet-stream' or not 0<length<=1024**3:raise ValueError('1GB 이하 영상 파일을 선택하세요.')
                    uid=uuid.uuid4().hex;folder=root/uid;folder.mkdir();src=folder/'upload.mp4'
                    with src.open('wb') as f:
                        remaining=length
                        while remaining:
                            chunk=self.rfile.read(min(1024*1024,remaining))
                            if not chunk:raise ValueError('업로드가 중단되었습니다.')
                            f.write(chunk);remaining-=len(chunk)
                    return self.reply(register_clip(folder,source='upload'))
                if self.path in ('/api/analyze','/api/pitch-start'):
                    if not 0<length<=32768:raise ValueError('요청 크기 오류')
                    data=json.loads(self.rfile.read(length));uid=data['id']
                    if not re.fullmatch('[0-9a-f]{32}',uid):raise ValueError('잘못된 영상 ID')
                    source=root/uid/'upload.mp4'
                    if not source.is_file():return self.reply({'error':'영상을 찾을 수 없습니다.'},404)
                    if self.path=='/api/pitch-start':
                        return self.reply(select_pitch_start(source,data.get('pitcher_roi'),data.get('batter_roi')))
                    # Only a receiver capture has a known end-of-pitch timing.
                    # Ignore source claims from the browser, including for older uploads.
                    if data.get('trigger_source') == 'first_frame' and getattr(args, 'inference', None) is not None:
                        data.pop('practice', None)
                        data['source'] = clip_source(source.parent)
                    m=metadata(source);resolve_plate(data,m);validate_config(data,m)
                    # Each run has its own directory; recalibration never overwrites a running job.
                    job=uuid.uuid4().hex;folder=root/job;folder.mkdir()
                    publish(job, status='queued', message='분석 대기')
                    future = pool.submit(run_job, job, source, data, folder)
                    register(future)
                    return self.reply({'job':job},202)
                return self.reply({'error':'찾을 수 없음'},404)
            except (ValueError,KeyError,TypeError,OSError) as exc:return self.reply({'error':str(exc)},400)

    class JudgmentServer(ThreadingHTTPServer):
        def is_busy(self):
            # POST spans receiving and validation; submitted analysis outlives its HTTP request.
            with lock:
                if pending:
                    return True
            return bool(phone and phone.status().get('busy'))

        def server_close(self):
            super().server_close()
            if phone:phone.close()
            pool.shutdown(wait=True, cancel_futures=True)

    server = JudgmentServer(('127.0.0.1',args.port),Handler)
    if getattr(args, 'warmup', None):
        pool.submit(args.warmup)
    return server


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--pose-model',type=Path,required=True)
    parser.add_argument('--ball-model',type=Path,required=True)
    parser.add_argument('--ffmpeg',type=Path,required=True)
    parser.add_argument('--output',type=Path,default=Path('outputs/local-judgment'))
    parser.add_argument('--device',default='cpu');parser.add_argument('--port',type=int,default=8785)
    parser.add_argument('--phone-host',type=IPv4Address,help='Enable DUMP on this laptop Wi-Fi IPv4 address')
    parser.add_argument('--phone-port',type=int,default=9999)
    args=parser.parse_args()
    for p in (args.pose_model,args.ball_model,args.ffmpeg):
        if not p.is_file():parser.error(f'Missing file: {p}')
    if args.phone_host and (args.phone_host.is_unspecified or args.phone_host.is_multicast):
        parser.error('노트북에서 사용 중인 Wi-Fi IPv4 주소를 지정하세요.')
    phone=PhoneReceiver(str(args.phone_host),args.phone_port) if args.phone_host else None
    with create_server(args,phone) as server:
        if phone:
            try:
                phone.start()
            except OSError as exc:
                parser.error(f'스마트폰 수신기를 열 수 없습니다. IP를 확인하고 기존 수신기를 종료하세요. {exc}')
            print(f'스트존 앱 연결 주소  {phone.host}  (TCP {phone.port})')
        print(f'http://127.0.0.1:{server.server_port}',flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__=='__main__':main()
