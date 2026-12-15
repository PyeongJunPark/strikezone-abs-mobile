"""기존 로컬 수신기에서 원본 영상만 가져와 데스크톱 앱에서 분석한다."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
import json
import math
from pathlib import Path
import re
import tempfile
import threading
from time import monotonic


class LegacyPhone:
    MAX_CLIP_BYTES = 64 * 1024 * 1024

    def __init__(self, port=8785, timeout=15.0):
        if not 1 <= port <= 65535 or not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("기존 수신기의 포트나 제한 시간이 올바르지 않습니다.")
        self.port = port
        self.timeout = timeout
        self._capture = threading.Lock()
        self._closed = threading.Event()

    def start(self):
        self._closed.clear()

    def close(self):
        # HTTP 연결은 요청마다 닫는다. 폰과 TCP 수신기는 기존 서버가 소유한다.
        self._closed.set()

    @staticmethod
    def _remaining(deadline):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutError("기존 수신기의 응답 시간이 초과됐습니다.")
        return remaining

    @contextmanager
    def _request(self, method, route, deadline):
        if self._closed.is_set():
            raise RuntimeError("기존 수신기 연동이 종료됐습니다.")
        # 고정된 루프백 주소에서 한 번만 요청한다. DUMP 재시도나 리디렉션은 금지한다.
        conn = HTTPConnection("127.0.0.1", self.port, timeout=self._remaining(deadline))
        try:
            if method == "POST":
                conn.request(method, route, b"", {"Content-Type": "application/json"})
            else:
                conn.request(method, route)
            with conn.getresponse() as response:
                if response.status in (408, 504):
                    raise TimeoutError("기존 수신기에서 영상 수신 시간이 초과됐습니다.")
                if response.status != 200:
                    message = f"기존 수신기 요청 실패 (HTTP {response.status})"
                    if response.headers.get_content_type() == "application/json":
                        detail = self._json(response, deadline).get("error")
                        if isinstance(detail, str) and detail:
                            message = detail
                    if response.status == 409:
                        raise RuntimeError(message)
                    raise ConnectionError(message)
                yield response
        except HTTPException as exc:
            raise ConnectionError("기존 수신기에서 응답을 읽지 못했습니다.") from exc
        finally:
            conn.close()

    def _chunks(self, response, deadline, limit):
        length = response.length
        if length is None or not 0 < length <= limit or response.getheader("Transfer-Encoding"):
            raise ValueError("기존 수신기의 응답 크기가 올바르지 않습니다.")
        while length:
            self._remaining(deadline)
            block = response.read1(min(64 * 1024, length))
            if not block:
                raise ConnectionError("기존 수신기에서 응답 전송이 중단됐습니다.")
            length -= len(block)
            yield block
        self._remaining(deadline)

    def _json(self, response, deadline):
        data = json.loads(b"".join(self._chunks(response, deadline, 64 * 1024)))
        if not isinstance(data, dict):
            raise ValueError("기존 수신기 응답 형식이 올바르지 않습니다.")
        return data

    def status(self):
        deadline = monotonic() + min(self.timeout, 2.0)
        try:
            with self._request("GET", "/api/phone/status", deadline) as response:
                state = self._json(response, deadline)
            if not all(isinstance(state.get(k), bool) for k in ("enabled", "connected", "busy")):
                raise ValueError("스마트폰 상태를 확인할 수 없습니다.")
            message = "기존 수신기로 영상을 받아 이 앱에서 분석합니다."
        except (OSError, ValueError, RuntimeError) as exc:
            message = f"기존 수신기({self.port})를 확인하세요. {exc}"
            state = dict(enabled=False, connected=False, host=None, port=None, peer=None,
                         connection_id=None, error=message)
        return dict(state, busy=bool(state.get("busy") or self._capture.locked()),
                    legacy=True, message=message, epoch=state.get("connection_id"))

    def capture(self, path: Path):
        if not self._capture.acquire(blocking=False):
            raise RuntimeError("이미 스마트폰 영상을 수신 중입니다.")
        started = monotonic()
        deadline = started + self.timeout
        temp = None
        try:
            with self._request("POST", "/api/phone/capture", deadline) as response:
                clip = self._json(response, deadline)
            uid, session = clip.get("id"), clip.get("connection_id")
            if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{32}", uid):
                raise ValueError("기존 수신기의 영상 ID가 올바르지 않습니다.")
            if not isinstance(session, str) or not session or clip.get("source", "phone") != "phone":
                raise ValueError("스마트폰 수신 세션을 확인할 수 없습니다.")
            with self._request("GET", f"/media/{uid}/upload.mp4", deadline) as response:
                size = response.length
                if response.headers.get_content_type() != "video/mp4" or clip.get("bytes", size) != size:
                    raise ValueError("원본 영상 정보가 수신 결과와 일치하지 않습니다.")
                path.parent.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".part", delete=False) as output:
                    temp = Path(output.name)
                    for block in self._chunks(response, deadline, self.MAX_CLIP_BYTES):
                        output.write(block)
            temp.replace(path)
            elapsed = monotonic() - started
            return dict(output_path=str(path), payload_length=size, connection_id=session,
                        elapsed_seconds=round(elapsed, 4),
                        transfer_speed_mb_s=round(size / (1024 * 1024) / elapsed, 2) if elapsed else 0.0)
        finally:
            self._capture.release()
            if temp is not None:
                temp.unlink(missing_ok=True)
