"""Windows entry point for the existing phone receiver, judgment server, and local UI."""

import argparse
from contextlib import contextmanager
import ctypes
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import threading
import traceback


ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))
UI = ROOT / 'server' / 'ui'
TITLE = 'STRIKEZONE ABS'
LOCAL = '127.0.0.1'


def resources(output):
    ffmpeg = ROOT / 'tools' / 'ffmpeg.exe'
    if not getattr(sys, 'frozen', False):
        from imageio_ffmpeg import get_ffmpeg_exe
        ffmpeg = Path(get_ffmpeg_exe())
    args = argparse.Namespace(
        output=output, port=0, ffmpeg=ffmpeg,
        pose_model=ROOT / 'models' / 'pose_openvino_model' / 'pose.xml',
        ball_model=ROOT / 'models' / 'ball_openvino_model' / 'ball.xml')
    for file in (UI / 'demo.html', ffmpeg, args.pose_model, args.ball_model,
                 args.pose_model.with_suffix('.bin'), args.ball_model.with_suffix('.bin')):
        if not file.is_file():
            raise FileNotFoundError(f'필요한 파일을 찾지 못했습니다. {file}')
    return args


def compatible_server(port=8785):
    """Only attach to a receiver already listening on the legacy judgment endpoint."""
    conn = HTTPConnection(LOCAL, port, timeout=1)
    try:
        conn.request('GET', '/api/phone/status')
        with conn.getresponse() as res:
            if res.status != 200 or res.headers.get_content_type() != 'application/json':
                return False
            data = json.loads(res.read(8192))
            if not isinstance(data, dict) or data.get('enabled') is not True:
                return False
            IPv4Address(data.get('host'))
            return (data.get('port') == 9999
                    and isinstance(data.get('connected'), bool)
                    and isinstance(data.get('busy'), bool)
                    and 'connection_id' in data and 'peer' in data)
    except (OSError, ValueError, HTTPException, TypeError):
        return False
    finally:
        conn.close()


def wifi_addresses():
    # pythonnet is also used by the Windows WebView2 renderer.
    import clr
    clr.AddReference('System')
    from System.Net.NetworkInformation import NetworkInterface, NetworkInterfaceType, OperationalStatus
    from System.Net.Sockets import AddressFamily

    found = []
    for net in NetworkInterface.GetAllNetworkInterfaces():
        if net.OperationalStatus != OperationalStatus.Up or net.NetworkInterfaceType != NetworkInterfaceType.Wireless80211:
            continue
        for addr in net.GetIPProperties().UnicastAddresses:
            if addr.Address.AddressFamily == AddressFamily.InterNetwork:
                ip = IPv4Address(str(addr.Address))
                if not (ip.is_link_local or ip.is_loopback or ip.is_unspecified):
                    found.append(str(ip))
    return list(dict.fromkeys(found))


def select_host(addresses, requested=None):
    if requested:
        if requested not in addresses:
            return None, '선택한 IP를 사용할 수 없어요. 노트북의 Wi-Fi 주소를 확인하세요.'
        return requested, None
    if not addresses:
        return None, '노트북과 스마트폰을 같은 Wi-Fi에 연결하고 프로그램을 다시 실행하세요.'
    if len(addresses) != 1:
        return None, 'Wi-Fi 주소가 여러 개예요. 사용할 주소를 --phone-host 옵션으로 지정하세요.'
    return addresses[0], None


def warmup_geometry(plate_path, *, check=False, practice=None):
    """Choose the expected model input sizes without requesting a phone clip."""
    if practice is not None:
        source = practice.sources[0]
        return source['width'], source['height'], source['plate_points']
    if check:
        return 320, 180, [[140, 145], [180, 145]]  # desktop_check._clip

    from plate_memory import DesktopAPI, PLATE
    from strikezone.judgment.video_pipeline import resolve_plate
    saved, status = DesktopAPI(plate_path, None).get(PLATE)
    if status == 200 and saved:
        resolve_plate(saved, saved)
        return saved['width'], saved['height'], saved['plate_points']
    # Android encoder default. This placeholder never enters the calibration or a judgment.
    return 1920, 1080, [[930, 850], [990, 850]]


def local_server(output, requested_host=None, check=False, *, legacy=False, cpu_only=False,
                 practice=None, video_phone=None):
    """In standalone mode the UI and the API share one private HTTP port."""
    from serve_judgment import create_server, PhoneReceiver
    from strikezone.judgment.openvino_backend import DesktopInference
    args = resources(output)
    args.inference = DesktopInference(args.pose_model, args.ball_model, cpu_only=cpu_only)
    args.inference.validate_models()
    plate_path = output.parent / 'plate.json'

    def warmup():
        try:
            shape = warmup_geometry(plate_path, check=check, practice=getattr(args, 'practice', None))
            args.inference.warmup(*shape)
        except Exception:
            # Keep the normal on-demand inference path available if initialization failed.
            traceback.print_exc()

    args.warmup = warmup
    if practice is not None:
        from practice import Practice
        args.practice = Practice(practice, args)
        return create_server(args, demo_ui=UI, inference_status=args.inference.status), None
    if video_phone is not None:
        # Only substitute the receiver. Calibration, analysis and replay use the normal UI.
        from serve_judgment import VideoPhone
        source = VideoPhone(video_phone, args.ffmpeg)
        return create_server(args, source, demo_ui=UI, plate_memory=plate_path,
                             inference_status=args.inference.status), source
    phone, error = None, None
    if legacy:
        from legacy_phone import LegacyPhone
        phone = LegacyPhone()
    else:
        host, error = (LOCAL, None) if check else select_host(wifi_addresses(), requested_host)
        if host:
            phone = PhoneReceiver(host, 0 if check else 9999)
    if phone:
        try:
            phone.start()
        except OSError as exc:
            phone.close()
            if check or legacy:
                raise
            phone = None
            error = f'{host}:9999에서 연결을 열 수 없어요. 다른 수신기가 실행 중인지 확인하세요.'
            print(exc, file=sys.stderr)
    try:
        return create_server(args, phone, demo_ui=UI, phone_error=error,
                             plate_memory=plate_path,
                             inference_status=args.inference.status), phone
    except BaseException:
        if phone:
            phone.close()
        raise


@contextmanager
def running_server(output, requested_host=None, check=False, *, cpu_only=False, practice=None, video_phone=None):
    # Reuse an existing Android socket, but never send inference to its CPU-only server.
    legacy = video_phone is None and practice is None and not check and not requested_host and compatible_server()
    server, phone = local_server(output, requested_host, check, legacy=legacy, cpu_only=cpu_only,
                                 practice=practice, video_phone=video_phone)
    source = 'video' if video_phone else 'practice' if practice else 'legacy' if legacy else 'local'
    print('Desktop inference, phone source:', source)
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.1,), daemon=True)
        thread.start()
        try:
            yield server, phone
        finally:
            server.shutdown()
            thread.join()


def show_error(message):
    ctypes.windll.user32.MessageBoxW(None, str(message), TITLE, 0x10)


@contextmanager
def single_instance():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = kernel.CreateMutexW(None, False, r'Local\StrikeZoneABS.Desktop')
    already_open = ctypes.get_last_error() == 183
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield not already_open
    finally:
        kernel.CloseHandle(handle)


def run_app(folder, options):
    import webview
    check = bool(options.self_test)
    test = options.practice is not None
    video_phone = options.video_phone
    with running_server(folder / 'judgments', options.phone_host, check, cpu_only=options.cpu,
                        practice=options.practice, video_phone=video_phone) as (server, phone):
        url = f'http://{LOCAL}:{server.server_port}/?desktop=1'
        if video_phone:
            url += '&videoPhone=1'
        webview.settings['ALLOW_DOWNLOADS'] = True
        title = TITLE + (' · 영상으로 폰 연결 테스트' if video_phone else ' · Space 테스트' if test else '')
        window = webview.create_window(title, url,
                                       width=1280 if test else 1366, height=825 if test else 860,
                                       min_size=(1000, 700) if test else (850, 600),
                                       background_color='#0a1018', hidden=check)
        report = {}

        def closing():
            if not check and getattr(server, 'is_busy', lambda: False)():
                ctypes.windll.user32.MessageBoxW(
                    None, '영상 수신 또는 분석이 진행 중입니다. 완료 후 다시 닫아 주세요.', TITLE, 0x40)
                return False

        def diagnose():
            try:
                from desktop_check import run_check
                if not window.events.loaded.wait(40):
                    raise RuntimeError('WebView2 startup timeout')
                ready = window.evaluate_js(
                    "document.querySelector('#live [data-mode=real]').getAttribute('aria-pressed') === 'true' && "
                    "!!document.getElementById('cal-zoom') && document.getElementById('cal-start').closest('.cal-section').hidden && "
                    "document.getElementById('voice').checked && document.querySelectorAll('[data-call-preview]').length === 2 && "
                    "document.getElementById('desktopAuto').classList.contains('enabled')")
                if not ready:
                    raise RuntimeError('Desktop UI did not initialize')
                report['webview'] = True
                report.update(run_check(server.server_port, phone.port, folder / 'judgments'))
                report['ok'] = True
            except Exception:
                report['error'] = traceback.format_exc()
            finally:
                window.destroy()

        window.events.closing += closing
        webview.start(diagnose if check else None, gui='edgechromium', private_mode=True,
                      storage_path=str(folder / 'webview'), debug=False)
        if check:
            options.self_test.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            return 0 if report.get('ok') else 1
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--phone-host', help='Local Wi-Fi IPv4 address on a multi-adapter laptop')
    parser.add_argument('--cpu', action='store_true', help='Use the OpenVINO CPU device even if a GPU is available')
    parser.add_argument('--self-test', type=Path, metavar='REPORT', help='Run an isolated offline Windows test')
    parser.add_argument('--practice', type=Path, metavar='MANIFEST', help='Test the 4.5 s buffer using local practice videos')
    parser.add_argument('--video-phone', type=Path, metavar='MP4', help='Use a full local video as the phone source')
    options = parser.parse_args()
    home = Path(os.environ['LOCALAPPDATA']) / 'StrikeZoneABS'
    if options.practice is not None or options.video_phone is not None:
        if options.self_test or options.phone_host or (options.practice and options.video_phone):
            parser.error('Choose one isolated recording mode without --phone-host or --self-test')
        home = home / ('video-phone' if options.video_phone else 'practice')
    home.mkdir(parents=True, exist_ok=True)
    log = home / ('check.log' if options.self_test else 'desktop.log')
    if sys.stdout is None or sys.stderr is None:
        sys.stdout = sys.stderr = log.open('w', encoding='utf-8', buffering=1)
    try:
        if options.self_test:
            options.self_test = options.self_test.resolve()
            with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                return run_app(Path(tmp), options)
        if options.practice is not None or options.video_phone is not None:
            # Recorded videos never share the real receiver, saved plate or pitch history.
            with tempfile.TemporaryDirectory(dir=home, ignore_cleanup_errors=True) as tmp:
                return run_app(Path(tmp), options)
        with single_instance() as first:
            if not first:
                ctypes.windll.user32.MessageBoxW(None, '스트존이 이미 실행 중입니다.', TITLE, 0x40)
                return 0
            return run_app(home, options)
    except Exception as exc:
        traceback.print_exc()
        if options.self_test:
            options.self_test.write_text(json.dumps({'error': traceback.format_exc()}, ensure_ascii=False), encoding='utf-8')
        else:
            show_error(f'스트존을 실행할 수 없습니다.\n{exc}\n\nMicrosoft Edge WebView2 런타임을 확인하세요.\n{log}')
        return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    sys.exit(main())
