"""Desktop-only local state shared by the judgment server and the legacy-server proxy."""
import json
import math
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from threading import Lock


LIMIT = 4096
PLATE = '/api/plate-memory'
INFERENCE = '/api/inference/status'


def parse_plate(raw):
    if len(raw) > LIMIT:
        raise ValueError('홈플레이트 설정 크기를 초과했습니다.')
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, RecursionError) as exc:
        raise ValueError('홈플레이트 설정 JSON을 읽을 수 없습니다.') from exc
    if data is None:
        return None
    if not isinstance(data, dict) or set(data) != {'width', 'height', 'plate_points', 'plate_corners'}:
        raise ValueError('홈플레이트 정보와 영상 크기만 저장할 수 있습니다.')
    size = (data['width'], data['height'])
    if any(type(n) is not int or n <= 0 for n in size):
        raise ValueError('영상 크기는 양의 정수여야 합니다.')
    edge, corners = data['plate_points'], data['plate_corners']
    points = corners if edge is None else edge
    if ((edge is None) == (corners is None) or not isinstance(points, list)
            or len(points) != (5 if edge is None else 2)):
        raise ValueError('홈플레이트 앞변 두 점 또는 꼭짓점 다섯 개 중 하나만 지정하세요.')
    for point in points:
        if (not isinstance(point, list) or len(point) != 2
                or any(type(v) not in (int, float) or not 0 <= v < bound or not math.isfinite(v)
                       for v, bound in zip(point, size))):
            raise ValueError('홈플레이트 좌표가 영상 범위를 벗어났습니다.')
    if abs(points[1][0] - points[0][0]) < 5:
        raise ValueError('홈플레이트 폭이 너무 작습니다.')
    if corners is not None:
        # The standalone preview server should not import OpenCV on startup.
        src = str(Path(__file__).resolve().parents[1] / 'src')
        if src not in sys.path:
            sys.path.insert(0, src)
        from strikezone.judgment.video_pipeline import resolve_plate
        resolve_plate(data.copy(), data)  # The pipeline adds a derived edge; do not persist it.
    return data


class DesktopAPI:
    """Optional local routes. A missing option leaves the existing route untouched."""
    def __init__(self, plate_memory, inference_status):
        self.path = Path(plate_memory) if plate_memory is not None else None
        self.inference_status = inference_status
        self.lock = Lock()

    def handles(self, path):
        return ((path == PLATE and self.path is not None)
                or (path == INFERENCE and self.inference_status is not None))

    def get(self, path):
        if path == INFERENCE:
            try:
                return self.inference_status(), 200
            except Exception:
                return {'error': '추론 장치 상태를 확인하지 못했습니다.'}, 503
        try:
            with self.lock, self.path.open('rb') as stream:
                return parse_plate(stream.read(LIMIT + 1)), 200
        except FileNotFoundError:
            return None, 200
        except (OSError, ValueError, OverflowError):
            return {'error': '저장된 홈플레이트를 읽지 못했습니다. 다시 저장하거나 초기화하세요.'}, 500

    def post(self, path, headers, stream):
        if path != PLATE:
            return {'error': '조회만 가능합니다.'}, 405
        if headers.get_content_type() != 'application/json':
            return {'error': 'JSON 형식으로 보내세요.'}, 415
        length = headers.get('Content-Length', '')
        if ('Transfer-Encoding' in headers or len(headers.get_all('Content-Length', [])) != 1
                or not re.fullmatch('[0-9]{1,10}', length) or int(length) == 0):
            return {'error': '요청 크기를 확인하세요.'}, 400
        if int(length) > LIMIT:
            return {'error': '홈플레이트 설정 크기를 초과했습니다.'}, 413
        try:
            raw = stream.read(int(length))
            if len(raw) != int(length):
                raise ValueError('홈플레이트 설정 수신이 중단되었습니다.')
            data = parse_plate(raw)
            with self.lock:
                self.save(data)
            return {'ok': True}, 200
        except ValueError as exc:
            return {'error': str(exc)}, 400
        except OverflowError:
            return {'error': '영상 크기와 좌표를 확인하세요.'}, 400
        except OSError:
            return {'error': '홈플레이트 설정을 저장하지 못했습니다.'}, 500

    def save(self, data):
        if data is None:
            self.path.unlink(missing_ok=True)
            return
        encoded = json.dumps(data, allow_nan=False, separators=(',', ':')).encode()
        if len(encoded) > LIMIT:
            raise ValueError('홈플레이트 설정 크기를 초과했습니다.')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = NamedTemporaryFile(dir=self.path.parent, delete=False)
        temp_path = Path(tmp.name)
        try:
            with tmp:
                tmp.write(encoded)
            temp_path.replace(self.path)
        finally:
            temp_path.unlink(missing_ok=True)
