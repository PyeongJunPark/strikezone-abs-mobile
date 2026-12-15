"""Explicit --self-test only: exercise a private loopback server with a synthetic clip."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from io import BytesIO
import json
import socket
import struct
import time
import wave

import cv2
import numpy as np


HOST = '127.0.0.1'
STATUS = '/api/phone/status'


def _clip(path):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*'mp4v'), 30, (320, 180))
    try:
        if not writer.isOpened():
            raise RuntimeError('테스트 영상 인코더를 열 수 없습니다.')
        for frame in range(7):
            image = np.full((180, 320, 3), 32, dtype=np.uint8)
            cv2.circle(image, (40 + frame * 20, 80), 4, (230, 230, 230), -1)
            writer.write(image)
    finally:
        writer.release()
    return path.read_bytes()


def _send(sock, data):
    with sock.makefile('rb') as stream:
        if stream.readline(32) != b'DUMP 4.5\n':
            raise RuntimeError('DUMP 명령 불일치')
    sock.sendall(struct.pack('!I', len(data)) + data)


def _check_calls(port):
    """Read the bundled clips from the same origin as WebView2 without playing them."""
    durations = {}
    for kind in ('strike', 'ball', 'unknown'):
        conn = HTTPConnection(HOST, port, timeout=5)
        try:
            conn.request('GET', f'/demo/umpire/{kind}.wav')
            with conn.getresponse() as response:
                if response.status != 200 or response.headers.get_content_type() != 'audio/wav':
                    raise RuntimeError(f'판정음 응답 오류 ({kind})')
                with wave.open(BytesIO(response.read()), 'rb') as wav:
                    frames = wav.getnframes()
                    if not frames or not any(wav.readframes(frames)):
                        raise RuntimeError(f'빈 판정음 ({kind})')
                    durations[kind] = round(frames / wav.getframerate(), 3)
        finally:
            conn.close()
    return durations


def run_check(port, phone_port, output):
    """Check transport, inference, encoding and history on an isolated temporary instance."""
    def api(path, body=None):
        conn = HTTPConnection(HOST, port, timeout=15)
        try:
            conn.request('GET' if body is None else 'POST', path, body,
                         {'Content-Type': 'application/json', 'Origin': f'http://{HOST}:{port}'})
            with conn.getresponse() as response:
                data = json.loads(response.read())
                if response.status not in (200, 202):
                    raise RuntimeError(f'{path} HTTP {response.status}: {data}')
                return data
        finally:
            conn.close()

    status = api(STATUS)
    if (not status['enabled'] or status['connected'] or status['busy']
            or status['host'] != HOST or status['port'] != phone_port):
        raise RuntimeError('자가 점검에는 연결된 폰이 없는 전용 루프백 서버가 필요합니다.')

    data = _clip(output / 'self-test.mp4')
    with socket.create_connection((HOST, phone_port), timeout=10) as sock:
        deadline = time.monotonic() + 5
        while not (status := api(STATUS))['connected']:
            if time.monotonic() >= deadline:
                raise TimeoutError('모의 폰 연결 시간 초과')
            time.sleep(.05)
        if status['peer'] != HOST or status['busy']:
            raise RuntimeError('모의 폰 연결 정보를 확인할 수 없습니다.')
        with ThreadPoolExecutor(max_workers=1) as pool:
            sender = pool.submit(_send, sock, data)
            clip = api('/api/phone/capture', b'')
            sender.result()
    if (clip['connection_id'] != status['connection_id'] or clip['frames'] != 7
            or clip['bytes'] != len(data) or clip['source'] != 'phone'):
        raise RuntimeError('수신 영상 불일치')

    plate = dict(width=clip['width'], height=clip['height'], plate_points=[[140, 145], [180, 145]], plate_corners=None)
    api('/api/plate-memory', json.dumps(plate).encode())
    if api('/api/plate-memory') != plate:
        raise RuntimeError('홈플레이트 저장 정보 불일치')
    # A synthetic clip without a batter must work with just the saved plate.
    config = dict(id=clip['id'], trigger_frame=0, trigger_source='first_frame', plate_points=plate['plate_points'])
    job = api('/api/analyze', json.dumps(config).encode())['job']
    deadline = time.monotonic() + 180
    while True:
        state = api('/api/jobs/' + job)
        if state['status'] == 'done':
            break
        if state['status'] not in ('queued', 'running'):
            raise RuntimeError(state.get('message') or '분석 작업을 찾을 수 없습니다.')
        if time.monotonic() >= deadline:
            raise TimeoutError('테스트 영상 분석 시간 초과')
        time.sleep(.25)

    # The pipeline counts decoded frames after FFmpeg finishes, before publishing the job.
    result = api(f'/media/{job}/result.json')
    validation = json.loads((output / job / 'validation.json').read_text(encoding='utf-8'))
    if (validation['decoded_frames'] != 7 or validation['expected_frames'] != 7
            or result['track_source'] != 'fresh_model_detection' or result['zone'] != [140, 45, 180, 105]
            or result['zone_session']['height_source'] != 'plate_estimate'
            or result['zone_frames']['0']['zone'] != result['zone']
            or result['trigger_frame'] != 0 or result['manual_pitch_start']
            or not any(item['id'] == job and item['preview'] == result['preview']
                       for item in api('/api/history'))):
        raise RuntimeError('분석 결과 영상 또는 판정 기록 불일치')
    inference = api('/api/inference/status')
    if inference.get('warmup') != 'ready':
        raise RuntimeError('시작 시 모델 준비 실패')
    if not all(inference['executed'].get(task) for task in ('pose', 'ball')):
        raise RuntimeError('두 모델의 실제 실행 장치를 확인하지 못했습니다.')
    return dict(capture_bytes=clip['bytes'], decoded_frames=7, preview=result['preview'], history=True,
                plate_memory=True, zone_source=result['zone_session']['height_source'], zone=result['zone'],
                trigger_frame=result['trigger_frame'], voice_seconds=_check_calls(port),
                inference=inference)
