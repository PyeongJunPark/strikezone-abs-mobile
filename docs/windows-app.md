# 스트존 Windows 앱

## 사용 순서

1. Windows x64 노트북과 안드로이드 스마트폰을 같은 Wi-Fi에 연결한다. 노트북에는 Microsoft Edge WebView2 런타임이 필요하다.
2. `StrikeZone.exe`를 한 번 실행한다. 프로그램이 시작될 때 내장된 라이브러리와 모델을 임시 폴더에 푸는 동안 창이 늦게 열릴 수 있다. Python, 모델, FFmpeg는 실행 파일에 포함돼 있다.
3. **실제 영상** 화면의 노트북 IP를 스트존 안드로이드 앱에 입력한다. 포트는 기본값인 9999를 사용한다. **스마트폰 연결됨**을 확인하고 카메라 화면을 유지한다.
4. 포구 직후 **Space** 또는 **투구 영상 가져오기**를 누른다. 스마트폰이 직전 약 4.5초 영상을 보낸다. 앱 시작과 연결만으로는 영상을 가져오지 않는다.
5. 첫 영상에서 홈플레이트와 투구 시작 프레임을 지정하고 **투구 분석하기**를 누른다. 타자가 없을 땐 수동 존 높이를 설정한다. 이어서 촬영하려면 투수 영역도 표시하고 **이 구도 저장** 후 **다음 투구 자동 분석**을 켠다. 시작점을 찾지 못하면 직접 지정한다.
6. **판정 기록**에서 이전 분석과 리플레이를 확인한다. 구도가 달라졌거나 폰이 재연결되면 구도를 다시 저장한다. 더 자세한 보정 방법은 [시연 화면 사용법](demo-site.md#시연-순서)을 참고한다.

연결할 폰이 없을 때는 **영상 분석**에서 로컬 영상을 선택할 수 있다. **예시 모드**는 합성 이미지와 가상 좌표를 사용한다. 실제 판정은 단일 카메라에서 관측하거나 추정한 위치에 근거한 참고 결과다.

## 서버와 저장 위치

- 단독 실행 시 기존 `PhoneReceiver`가 노트북의 Wi-Fi IPv4 주소에서 TCP 9999로 연결을 받는다. HTML과 API는 하나의 판정 서버가 임의의 로컬 포트에서 제공한다. HTTP 주소는 노트북 내부에서만 사용할 수 있다. 외부 웹 호스팅은 필요 없다.
- 실행 중인 기존 판정 서버가 `127.0.0.1:8785`에서 스마트폰 수신 기능을 제공하면 그 서버에 연결한다. 이 경우 기존 수신기와 모델, 기존 서버의 기록을 그대로 사용한다. 기존 서버를 사용 중이면 창을 닫아도 해당 서버를 종료하지 않는다. 도중에 기존 서버를 종료했다면 앱을 다시 열어 단독으로 실행한다.
- 단독 실행에서 영상과 기록은 `%LOCALAPPDATA%\StrikeZoneABS\judgments`에 저장된다. 에러 로그는 같은 상위 폴더의 `desktop.log`에 저장된다. 단독 실행과 기존 서버의 기록은 서로 다른 폴더에 있다. 영상은 프로그램을 닫은 뒤에도 남는다.
- 단독 실행에서 수신·분석 중이면 닫기 요청을 보류한다. 작업이 끝난 후 창을 닫으면 프로그램이 연 소켓과 서버를 정리한다.
- Wi-Fi가 없거나 포트가 사용 중이면 영상 업로드는 계속 사용할 수 있다. Wi-Fi 주소가 여러 개면 `./StrikeZone.exe --phone-host <노트북의 Wi-Fi IPv4>`로 주소를 선택할 수 있다. Wi-Fi를 바꿨을 때는 앱을 재시작한다.

## 개발 및 빌드

Windows x64의 저장소 루트에서 실행한다. [모델 준비 방법](local-judgment-web.md)에 따라 `models/pose.pt`와 `models/ball.pt`를 준비한다. 아래 명령은 Python 3.12.13과 CPU용 PyTorch를 사용한다.

```powershell
uv venv --python 3.12.13 .venv-win
uv pip install --python .venv-win/Scripts/python.exe torch==2.11.0 torchvision==0.26.0 --index https://download.pytorch.org/whl/cpu
uv pip install --python .venv-win/Scripts/python.exe -r server/requirements-desktop.txt
./.venv-win/Scripts/python.exe -B -X utf8 server/scripts/desktop.py
```

앱을 종료한 뒤 `./scripts/build-windows.ps1 -SelfTest`를 실행하면 `outputs/windows/StrikeZone.exe`를 만들고 자가 점검한다. 산출물에는 모델 가중치와 FFmpeg가 포함되므로 저장소에 커밋하지 않는다.

## 자가 점검

```powershell
$exe = (Resolve-Path -LiteralPath './outputs/windows/StrikeZone.exe').Path
$p = Start-Process -FilePath $exe -ArgumentList '--self-test', 'outputs/check.json' -PassThru -Wait -WindowStyle Hidden
Get-Content -LiteralPath outputs/check.json -Encoding UTF8
```

자가 점검은 기존 서버를 조회하지 않고 임시 디렉터리와 루프백 포트를 사용한다. 실제 스마트폰과 통신하지 않는다. WebView2 초기화, 요청 명령과 영상 바이트 수, 모델을 통한 영상 분석, FFmpeg 출력 프레임 수, 판정 기록을 확인한다. 검사 결과에서 `ok`가 `true`이고 종료 코드가 0이면 통과다. 7프레임의 합성 영상으로 한 검사이므로 실제 투구 판정 정확도나 스마트폰 실기기 성능을 나타내지는 않는다.

## CPU 버전 검증 기록

[이슈 #39](https://github.com/PyeongJunPark/strikezone-abs-mobile/issues/39)에서 실기기 연동과 성능 검증을 추적한다.

| 검증 항목 | 결과 |
| --- | --- |
| 기존 기능 및 Windows 앱 테스트 | Python 193개, JavaScript 24개 통과 |
| 단일 실행 파일 | 시스템 경로에서 Python과 FFmpeg를 제외한 상태에서 자가 점검 통과 |
| 모의 폰과 WebView2 | Space 입력으로 영상 수신 후 보정, 분석, 리플레이 로드, 기록 조회 확인 |
| 합성 영상 분석 | 입력 7프레임과 결과 7프레임 일치, 판단 불가 |

기존 CPU 판정 서버에 연결한 상태에서 1080×1920 영상 한 건을 처리했다. 자세 분석 20프레임, 공 검출 58프레임이 실행됐다. 파일 수정 시각 기준으로 `config.json`부터 `result.json`까지 약 122.3초, 이후 영상 생성과 검증을 거쳐 `validation.json`까지 약 1.8초가 걸렸다. 앱 시작, 스마트폰 전송, 사용자 보정 시간은 측정 구간에서 제외했다.

이 값은 한 건의 관측치다. 후속 GPU 비교에서는 같은 영상과 보정값, 입력 해상도를 고정하고 첫 분석과 반복 분석 시간을 따로 측정한다. 검출 프레임 수, 공 위치, 판정 결과도 함께 대조한다. 현재 빌드는 CPU 전용이다.
