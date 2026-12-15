"""Local demo UI. Forward only API and media requests to the judgment server."""
import argparse
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import shutil
from urllib.parse import unquote

if __package__:
    from .plate_memory import DesktopAPI
else:
    from plate_memory import DesktopAPI


HOST = '127.0.0.1'
UI = Path(__file__).resolve().parents[1] / 'ui'
CHUNK = 256 * 1024
TYPES = {'.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html; charset=utf-8',
         '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.mp4': 'video/mp4', '.wav': 'audio/wav'}


def chunks(stream, length):
    while length:
        block = stream.read(min(length, CHUNK))
        if not block:
            raise ConnectionError('Incomplete request or file')
        yield block
        length -= len(block)


class DemoHandler(BaseHTTPRequestHandler):
    def log_request(self, code='-', size='-'):
        if self.path not in ('/api/phone/status', '/api/demo/status', '/api/inference/status'):
            super().log_request(code, size)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'SAMEORIGIN')
        super().end_headers()

    def reply(self, status, **data):
        self.json_reply(data, status)

    def json_reply(self, data, status):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def route(self):
        port = self.server.server_port
        host = self.headers.get('Host')
        if (len(self.headers.get_all('Host', [])) != 1
                or host not in (f'{HOST}:{port}', f'localhost:{port}')
                or self.headers.get_all('Origin', []) not in ([], [f'http://{host}'])):
            return self.reply(403, error='로컬 시연 사이트에서 요청해 주세요.')
        path = self.path.partition('?')[0]
        if path.startswith(('/api/', '/media/')):
            if self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none'):
                return self.reply(403, error='다른 사이트에서 요청할 수 없습니다.')
            desktop = self.server.desktop
            if desktop.handles(path):
                if self.command == 'POST':
                    return self.json_reply(*desktop.post(path, self.headers, self.rfile))
                return self.json_reply(*desktop.get(path))
            if path == '/api/demo/status' and self.command == 'GET':
                return self.status()
            if self.command != 'POST' or path.startswith('/api/'):
                return self.proxy(path)
        elif self.command != 'POST':
            if path == '/':
                return self.asset(self.server.ui / 'demo.html')
            if path.startswith('/demo/'):
                root = self.server.ui / 'demo'
                name = unquote(path[6:])
                if not any(c in name for c in ('\\', ':', '\0')) and not name.startswith('/'):
                    file = (root / name).resolve()
                    if file.is_relative_to(root):
                        return self.asset(file)
        self.reply(404, error='페이지를 찾을 수 없습니다.')

    def dispatch(self):
        try:
            self.route()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            # Seeking in a video cancels the previous range request.
            pass

    do_GET = do_POST = do_HEAD = dispatch

    def asset(self, file):
        if not file.is_file():
            return self.reply(404, error='파일을 찾을 수 없습니다.')
        size = file.stat().st_size
        start, end = 0, size - 1
        requested = self.headers.get('Range')
        if requested:
            match = re.fullmatch(r'bytes=(\d{0,18})-(\d{0,18})', requested)
            if match and match[1]:
                start = int(match[1])
                if match[2]:
                    end = min(end, int(match[2]))
            elif match and match[2]:
                start = max(0, size - int(match[2]))
            else:
                start = size
            if start > end:
                self.send_response(416)
                self.send_header('Content-Range', f'bytes */{size}')
                self.end_headers()
                return
        mime = TYPES.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0]
        self.send_response(206 if requested else 200)
        self.send_header('Content-Type', mime or 'application/octet-stream')
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Content-Length', str(end - start + 1))
        if requested:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        if self.command != 'HEAD':
            with file.open('rb') as stream:
                stream.seek(start)
                for block in chunks(stream, end - start + 1):
                    self.wfile.write(block)

    def status(self):
        conn = HTTPConnection(HOST, self.server.upstream_port, timeout=1)
        try:
            # Older upload-only versions return a JSON 404 for this route.
            conn.request('GET', '/api/phone/status')
            with conn.getresponse() as result:
                online = result.status in (200, 404) and result.headers.get_content_type() == 'application/json'
        except (OSError, HTTPException):
            online = False
        finally:
            conn.close()
        self.reply(200, online=online, upstream_port=self.server.upstream_port)

    def proxy(self, path):
        port = self.server.upstream_port
        headers = {name: self.headers[name] for name in ('Range', 'Content-Type') if name in self.headers}
        body = None
        if self.command == 'POST':
            length = self.headers.get('Content-Length', '0')
            if ('Transfer-Encoding' in self.headers or len(self.headers.get_all('Content-Length', [])) > 1
                    or not re.fullmatch(r'\d{1,10}', length)):
                return self.reply(400, error='요청 크기를 확인하세요.')
            limit = 1024**3 if path == '/api/upload' else 32768
            if int(length) > limit:
                return self.reply(413, error='요청 크기를 초과했습니다.')
            headers.update({'Content-Length': length, 'Origin': f'http://{HOST}:{port}'})
            body = chunks(self.rfile, int(length))
        # Use a fixed upstream and fresh headers. Never relay cookies, Host or proxy headers.
        conn = HTTPConnection(HOST, port, timeout=1)
        try:
            try:
                # A missing local server should fail quickly; a camera transfer can take longer.
                conn.connect()
                conn.sock.settimeout(120)
                conn.request('POST' if self.command == 'POST' else 'GET', self.path, body, headers)
                result = conn.getresponse()
            except (OSError, HTTPException):
                return self.reply(503, error=f'판정 서버({port})에 연결할 수 없습니다.')
            with result:
                self.send_response(result.status)
                for name in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges', 'Content-Disposition'):
                    if name in result.headers:
                        self.send_header(name, result.headers[name])
                self.end_headers()
                if self.command != 'HEAD':
                    shutil.copyfileobj(result, self.wfile, CHUNK)
        finally:
            conn.close()


def create_server(port=8786, upstream_port=8785, ui=UI, *, plate_memory=None, inference_status=None):
    if port == upstream_port:
        raise ValueError('시연 포트와 판정 서버 포트는 달라야 합니다.')
    server = ThreadingHTTPServer((HOST, port), DemoHandler)
    server.ui = ui.resolve()
    server.upstream_port = upstream_port
    server.desktop = DesktopAPI(plate_memory, inference_status)
    return server


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8786)
    parser.add_argument('--upstream-port', type=int, default=8785)
    parser.add_argument('--open', action='store_true', help='Open the demo in the default browser')
    args = parser.parse_args()
    if not (1 <= args.port <= 65535 and 1 <= args.upstream_port <= 65535) or args.port == args.upstream_port:
        parser.error('1~65535 사이의 서로 다른 포트를 지정하세요.')
    with create_server(args.port, args.upstream_port) as server:
        print(f'시연 웹 http://{HOST}:{args.port}/   판정 서버 http://{HOST}:{args.upstream_port}/', flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(f'http://{HOST}:{args.port}/')
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
