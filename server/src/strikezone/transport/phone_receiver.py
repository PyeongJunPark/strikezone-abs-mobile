"""노트북 웹에서 사용하는 단일 스마트폰 연결과 DUMP 요청 관리."""
from contextlib import suppress
import math
from pathlib import Path
import select
import socket
import threading
import time
from uuid import uuid4

from .dump_receiver import DumpReceiver


class PhoneReceiver:
    # 12 Mbps, 6초 분량은 약 9 MB. 잘못된 길이 헤더로 디스크를 채우지 않도록 제한한다.
    MAX_CLIP_BYTES = 64 * 1024 * 1024

    def __init__(self, host: str, port: int = 9999, timeout: float = 10.0):
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("수신 제한 시간은 양수여야 합니다.")
        self.host, self.port, self.timeout = host, port, timeout
        self._transport = DumpReceiver(host, port)
        self._state = threading.Condition()
        self._listener = None
        self._thread = None
        self._connection_id = None
        self._busy = False
        self._error = None

    def start(self) -> None:
        """웹 서버 시작 시 바인딩 오류를 즉시 알리고, 접속 대기만 백그라운드에서 한다."""
        with self._state:
            if self._listener is not None:
                return
            listener = socket.create_server((self.host, self.port), backlog=1)
            listener.settimeout(0.1)
            self.port = listener.getsockname()[1]
            self._listener = listener
            self._error = None
            self._thread = threading.Thread(
                target=self._listen, args=(listener,), daemon=True, name="phone-receiver"
            )
            self._thread.start()

    def _check_idle(self) -> None:
        # 프로토콜상 DUMP 요청 전에는 폰에서 데이터가 오지 않는다. EOF나 늦은
        # 응답은 새 투구로 오인하지 않도록 폐기한다. 수신 중에는 소켓을 건드리지 않는다.
        client = self._transport.client_socket
        if client is None or self._busy:
            return
        try:
            readable, _, failed = select.select([client], [], [client], 0)
            if not readable and not failed:
                return
        except OSError:
            pass
        self._disconnect()
        self._error = "스마트폰 연결이 끊어졌습니다. 앱에서 다시 연결하세요."

    def _disconnect(self) -> None:
        self._transport.close_client()
        self._connection_id = None

    def _listen(self, listener: socket.socket) -> None:
        while True:
            with self._state:
                if self._listener is not listener:
                    return
                self._check_idle()
            try:
                client, address = listener.accept()
            except (TimeoutError, ConnectionAbortedError, ConnectionResetError):
                continue
            except OSError as exc:
                with self._state:
                    if self._listener is listener:
                        self._error = str(exc)
                        self._listener = None
                        listener.close()
                return

            with self._state:
                self._check_idle()
                if self._listener is not listener or self._transport.client_socket is not None:
                    client.close()
                    continue
                self._transport.client_socket = client
                self._transport.client_address = address
                self._connection_id = uuid4().hex
                self._error = None

    def status(self) -> dict:
        with self._state:
            self._check_idle()
            peer = self._transport.client_address
            return dict(
                enabled=True, connected=peer is not None, busy=self._busy,
                host=self.host, port=self.port, peer=peer[0] if peer else None,
                connection_id=self._connection_id, error=self._error,
            )

    def capture(self, path: Path) -> dict:
        """한 번에 한 요청만 허용하며, 실패한 소켓은 다음 투구에 재사용하지 않는다."""
        with self._state:
            self._check_idle()
            if self._busy:
                raise RuntimeError("이미 스마트폰 영상을 수신 중입니다.")
            client = self._transport.client_socket
            if self._listener is None or client is None:
                raise RuntimeError("스마트폰 앱에서 먼저 노트북에 연결하세요.")
            self._busy = True
            connection_id = self._connection_id

        error = None
        try:
            deadline = time.monotonic() + self.timeout
            client.settimeout(self.timeout)
            self._transport.send_dump_command(4.5)
            stats = self._transport.receive_mp4_payload(
                path, timeout=self.timeout, deadline=deadline, max_payload_bytes=self.MAX_CLIP_BYTES
            )
            return dict(stats, connection_id=connection_id)
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            raise
        finally:
            with self._state:
                if error:
                    self._disconnect()
                    self._error = error
                self._busy = False
                self._state.notify_all()

    def close(self) -> None:
        with self._state:
            if self._listener is not None:
                self._listener.close()
                self._listener = None
            thread, self._thread = self._thread, None
            if self._busy:
                # recv()를 깨운 다음 수신 스레드가 임시 파일을 정리할 때까지 기다린다.
                with suppress(OSError):
                    self._transport.client_socket.shutdown(socket.SHUT_RDWR)
                self._state.wait_for(lambda: not self._busy)
            self._disconnect()
        if thread is not None:
            thread.join()
