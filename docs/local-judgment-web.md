# 스마트폰 연결 · 영상 업로드 · 투구 참고 판정

노트북 웹에서 안드로이드 앱의 직전 투구를 가져오거나 동영상 파일을 선택한다. 홈플레이트와 투구 시작 시점을 지정하면 타자 자세, 공 추적, 화면상 참고 판정과 표시 영상을 생성한다.

## 처음 준비하기 (Windows PowerShell)

명령은 클론한 저장소 루트에서 실행한다.

1. [uv 설치 안내](https://docs.astral.sh/uv/getting-started/installation/)에 따라 uv를 설치하고 새 PowerShell을 연다. 아래 명령은 Python 3.12 가상환경과 의존성을 준비한다. NVIDIA GPU를 사용하려면 `cpu` 대신 `cu128`을 선택한다. 자세한 환경 조건은 [개발 환경](development.md)을 참고한다.

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/setup-python.ps1 -Backend cpu
   ```

2. 아래 두 공개 가중치를 내려받는다. 공 모델은 **BaseballCV ball_tracking_v4-YOLOv11**이며 클래스 `2`가 `baseball`인 모델을 사용해야 한다. 다른 YOLO 모델을 이름만 바꿔 넣으면 동일하게 동작하지 않는다.

   ```powershell
   New-Item -ItemType Directory -Force models | Out-Null
   Invoke-WebRequest 'https://github.com/ultralytics/assets/releases/download/v8.3.0/yolo11s-pose.pt' -OutFile models/pose.pt
   Invoke-WebRequest 'https://data.balldatalab.com/index.php/s/YkGBwbFtsf34ky3/download/ball_tracking_v4-YOLOv11.pt' -OutFile models/ball.pt
   ```

   공 모델 출처: [BaseballCV 다운로드 매니페스트](https://github.com/BaseballCV/BaseballCV/blob/main/models/od/YOLO/ball_tracking/model_weights/ball_trackingv4.txt). 링크가 변경되면 이 파일에서 새 주소를 확인한다. 모델 이용 조건은 각 배포처를 따른다.

3. [FFmpeg 공식 다운로드 페이지](https://ffmpeg.org/download.html)의 Windows builds 링크에서 실행 파일이 포함된 빌드를 내려받아 압축을 푼다. 압축 안의 `bin/ffmpeg.exe` 실제 경로를 아래 `--ffmpeg`에 넣는다. 예시 경로는 `C:/tools/ffmpeg/bin/ffmpeg.exe`다. 소스 코드 압축파일은 실행 파일이 아니다.

   ```powershell
   & 'C:/tools/ffmpeg/bin/ffmpeg.exe' -version
   .venv/Scripts/python.exe -c "from ultralytics import YOLO; p=YOLO('models/pose.pt'); b=YOLO('models/ball.pt'); assert p.task == 'pose'; assert b.names[2] == 'baseball', b.names; print('models OK')"
   ```

모델과 영상은 Git에 포함되지 않는다. 위 명령에서 오류가 나면 다운로드/설치와 경로를 확인한 후 실행한다.

## 스마트폰과 함께 실행

앱과 노트북을 같은 신뢰할 수 있는 네트워크에 연결한다. TCP 영상 전송은 인증이나 암호화를 제공하지 않으므로 다른 기기의 접속을 제한할 수 있는 개인 핫스팟을 권장한다. 기존 `test_dump_receiver.py`가 실행 중이면 먼저 종료한다.

```powershell
./scripts/start-phone-judgment.ps1
```

스크립트는 현재 Wi-Fi IPv4 주소를 찾는다. 가상환경이 있으면 그 안의 Python을 사용하며 없으면 PATH의 Python을 사용한다. FFmpeg는 PATH 또는 `outputs/phone-runtime/imageio_ffmpeg/binaries`에서 찾는다. 주소나 실행 파일을 직접 지정하려면 다음과 같이 실행한다. 주소와 경로는 실제 환경에 맞게 바꾼다.

```powershell
./scripts/start-phone-judgment.ps1 -PhoneHost 192.168.1.23 -FFmpegPath C:/tools/ffmpeg/bin/ffmpeg.exe
```

1. 노트북에서 [판정 웹](http://127.0.0.1:8785/)을 연다. 앱의 **노트북 IP 주소**에 웹에 표시된 숫자 주소만 입력하고 **연결**을 누른다. 폰은 TCP 9999에 접속하고 웹은 노트북에서만 열린다.
2. **연결됨**과 폰 IP를 확인한다. 앱을 화면에 띄워 두고 카메라를 고정한다. 약 5초 이상 촬영한 뒤 포구 직후 노트북에서 **최근 4.5초 가져오기**를 누른다. 웹의 입력칸, 버튼, 재생기에 초점이 없으면 스페이스바로도 요청할 수 있다. 앱의 로컬 테스트 버튼은 영상을 전송하지 않는다.
3. 새 영상에서 홈플레이트 앞변 두 점 또는 표시 순서에 맞는 꼭짓점 다섯 개를 찍는다. 프레임을 이동해 **현재 프레임을 투구 시작으로**를 누른다. 또는 **투수 위치**에서 투수가 공을 놓는 위치를 포함하도록 대각선 두 점을 찍고 **투수 움직임으로 시작 찾기**를 누른다. 후보를 확인한 뒤 **이 투구 분석하기**를 누른다.
4. 삼각대와 선수가 같은 위치에 있다면 **다음 투구에 같은 구도 사용**을 체크한다. 같은 탭, 같은 폰 연결, 같은 해상도에서만 표시한 영역과 수동 높이 설정이 유지된다. 이전 투구의 시작 프레임과 준비 자세 기준은 항상 초기화된다. 카메라 위치나 타자가 바뀌면 체크를 풀고 다시 설정한다.
5. 구도를 고정하고 투수 영역까지 표시하면 **수신 후 자동 분석**을 켤 수 있다. 다음 수신부터 클립마다 투수 움직임을 찾아 분석을 요청한다. 움직임이 불확실하거나 배경 변화가 크면 수동 지정으로 돌아간다. 실제 릴리스 시각을 확정하는 기능은 없다.

포구 후의 영상 요청 시각과 영상 속 투구 시작 시각은 다르다. 클립은 키프레임부터 시작해 길이가 달라질 수 있다. 서버는 한 번에 폰 한 대의 영상 한 개를 요청한다. 전송 제한은 10초, 64 MiB다. 앱을 닫거나 시간 초과로 연결이 끊어지면 앱에서 다시 연결한다. Wi-Fi 주소가 바뀌면 서버를 종료한 뒤 스크립트를 다시 실행하고 새 주소로 연결한다.

수신 원본은 `outputs/local-judgment/<영상 ID>/upload.mp4`에 저장된다. 결과는 별도 분석 ID 폴더에 저장된다. 모델 크기와 장치에 따라 분석 시간이 달라진다. 테스트 영상이나 모델은 커밋하지 않는다.

## 파일 업로드만 사용

저장소 루트에서 개발 환경 Python 및 로컬 모델을 사용한다. 모델 다운로드·재학습은 서버가 자동 수행하지 않는다.

```powershell
.venv/Scripts/python.exe server/scripts/serve_judgment.py --pose-model models/pose.pt --ball-model models/ball.pt --ffmpeg C:/tools/ffmpeg/bin/ffmpeg.exe --device cpu --port 8785
```

CPU는 `--device cpu`, CUDA 환경을 준비한 NVIDIA GPU는 `--device 0`. 브라우저에서 `http://127.0.0.1:8785/`를 연다. 종료는 서버 터미널에서 Ctrl+C.
저장 위치 기본값은 `outputs/local-judgment`, `--output`으로 변경 가능하다. 서버는 127.0.0.1에만 바인딩하며 모델 작업은 한 번에 하나씩 실행한다.

## 사용 흐름

1. 최대 1GB의 영상을 업로드한다. 고정 카메라, 짧은 투구 클립을 권장한다. 자동 존 높이를 얻으려면 투구 시작 직전 약 2초의 타격 준비 자세도 남겨 자른다. 준비 자세가 없으면 수동·대체 높이를 지정한다.
2. 타자가 준비한 프레임에서 홈플레이트 좌우 끝 두 점을 클릭한다. 픽셀 좌표로 저장된다.
3. 프레임 슬라이더로 투구 시작을 선택한다. 이 순간 이전 최대 2초에서 자동 높이를 계산하고 이때 고정한다.
4. 타자 선택이 모호하면 선택 보조 사각형을 그린다. 높이를 직접 그리는 것이 아니라 해당 사람의 관절로 계산한다.
5. 타자가 없을 때만 수동 높이 모드를 켜고 위/아래를 지정한다. 미검출을 임의 높이로 대체하지 않는다.
6. 분석 버튼을 누른다. 시작 후 최대 4초를 공 검출하고 판정 영상·근거 JSON을 저장한다. 같은 영상에서 다른 시작 시점으로 재실행 가능하다.

## 높이와 투구 연결

- 기존 PoseDetector/BatterSelector를 사용한다. 플레이트 주변 사람 중 타격 자세 후보를 선택한다.
- 어깨와 골반의 중간을 존 상단, 양 무릎 평균을 하단으로 쓴다. 관절 신뢰도 최소 0.4, 약 0.2초 이상, 최소 3개 표본에서 관절 높이 범위가 몸통 길이의 25% 이내일 때 안정 자세로 확보한다. 해당 구간 중앙값을 사용한다.
- 타자 식별자가 바뀌면 이전 높이를 버린다. 유효 자세는 최대 3초 유지하고, 안정 구간이 없으면 같은 타자 관절의 중앙값을 사용한다. 그것도 없으면 명시적으로 저장한 대체 높이를 사용한다. 사용자가 준비 자세 기준 프레임을 선택하면 관절로 높이를 계산해 최대 5초 이전까지 명시적으로 사용한다.
- 안정 자세만 높이를 갱신한다. 기준 대비 관절 높이 변화가 몸통 길이의 30%를 넘으면 갱신을 보류하고, 연속 2표본에서 확인되면 직전 안정 존을 고정한다. 무릎의 골반 대비 높이와 신뢰할 수 있는 손목·발목도 참고한다. 투구 시작 후에도 고정한다. 스윙 자세가 판정 존을 바꾸지 않는다.
- 존을 못 만들면 `missing_stable_stance`, 공을 못 찾으면 `no_ball_observations`로 판단 불가다. 투수/포수의 매 프레임 검출은 요구하지 않는다.
- 공 검출에는 기존 ball.pt의 클래스2를 사용한다. 세로 영상은 빈 하늘을 줄인 입력으로 검출하고 좌표를 원본 픽셀로 복원한다.
- 판정은 `receiver_reference.py`를 연결한다. 경계 포함, 첫 도달 구간 제한과 조기 소실 보완 정책은 [참고 판정 문서](reference-judgment.md)를 따른다.

## 영상과 저장

노랑은 존, 보라는 관측한 타자 관절/상자, 초록은 공 궤적, 회색은 사건 이후 제외한 궤적이다.
준비 구간의 과거 관절을 투구 후 현재 관절처럼 그리지 않는다. 선택 위치 원은 해당 프레임 근처에서만 표시한다.
결과 디렉터리에 `config.json`, `result.json`, `detections.json`, `analysis.mp4`, `poster.jpg`, `validation.json`을 보존한다.
웹의 저장된 분석 목록에서 재시작 후에도 영상을 열 수 있다. 업로드 원본은 별도 ID 폴더에 유지된다.

## 검증 범위

- 새 경기09 및 직접 촬영 V06-R01/V07-R05/V08-R01/V09-R14는 공 모델을 새로 실행해 통합 검증했다.
- V07-R05/V09-R14는 실제 타자가 있으므로 자동 높이를 사용한다. 오래된 catalog의 absent 분류는 영상 확인 결과와 달라 사용하지 않았다.
- V06/V08은 타자 없어 수동 높이. 기타 6구간은 기존 공 궤적 재사용과 새 자세 추정 연결을 확인했다. V05 자동 선택 실패와 V10 공 관측 없음도 결과에 남겼다.
- 기존 단위 테스트와 세션 높이/고정/신선도/타자 변경 테스트를 실행했다. 웹에서 업로드→좌우 클릭→시작 선택→분석→결과 영상 생성까지 확인했다.
- 투수 영역의 움직임에서 한 번의 시작 후보만 찾는다. 긴 영상의 자동 투구 분할, 카메라 이동 보정, 규정상 3D ABS 판정, 타격/헛스윙/바운드의 확정 구분은 제공하지 않는다.

안정 자세 상태는 영상에 searching_stance → stable_ready → motion_pending → locked로 표시한다. 시간·몸통 대비 임계값은 경험적 초기 설정이며 야구 규정값이 아니다. 천천히 지속되는 자세 변화나 긴 가림은 추가 검증이 필요하다.

### 조건 완화와 역할 구분

기본 파이프라인은 0.2초/3표본의 안정 자세를 우선한다. 안정 자세가 없으면 같은 타자에게서 최근 3초 이내 확보한 관절 2표본 이상의 중앙값을 사용하며, 큰 높이 이상치를 제외한다. 그래도 없으면 사용자가 그린 `fallback_height`를 사용한다. 명시적으로 선택한 준비 프레임 자체가 불량한 경우에는 다른 높이로 조용히 대체하지 않는다.

웹에서 수동·대체 높이 두 점을 그려두면 자동 높이 실패 시 대체한다. '타자 없음 / 수동 존 높이 사용'을 체크하면 기존처럼 수동 높이를 우선한다. 결과의 `height_source`는 `batter_pose`, `pose_median`, `manual_fallback`, `manual`을 구분한다.

자동 타자 선택은 플레이트 중앙의 포수/심판 후보, 전경의 큰 투수 후보, 다른 발 높이의 사람을 위치·크기로 제외한다. 투수 영역을 지정하면 해당 영역과 겹치는 후보도 제외한다. 타자 수동 영역은 이 자동 역할 제한을 우회하는 명시적 선택이다. 화면 각도나 보정 오차에 따른 오인식/과제외는 여전히 가능하며 `rejected_candidates`에 제외 이유를 남긴다.
