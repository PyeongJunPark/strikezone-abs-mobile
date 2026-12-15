# 스트존 시연 웹

## 공개 시연

[스트존 ABS 투구 시연](https://pyeongjunpark.github.io/strikezone-abs-mobile/)은 로그인이나 서버 실행 없이 사용할 수 있다. **다음 투구 시연**을 누르거나 스페이스바를 누르면 가상의 투구와 판정이 표시된다. **판정 기록**에서 투구 분포와 결과를 확인하고 원하는 공을 선택해 다시 볼 수 있다. 새로고침하면 처음 여덟 개의 예시로 돌아간다.

공개 페이지는 합성 이미지와 가상 좌표로 동작한다. 실제 영상, 모델, 스마트폰 연결, 분석 기록은 노트북에만 남는다. 보고서에 이 주소를 넣을 때는 **가상 투구를 이용한 웹 시연**으로 표기하고 실제 촬영 영상은 따로 구분한다.

### 공개 파일 만들기

저장소 루트에서 아래 명령을 실행한 다음 [미리보기](http://127.0.0.1:18786/strikezone-abs-mobile/)를 연다.

```powershell
python -B server/scripts/build_demo_pages.py
python -B -m http.server 18786 --bind 127.0.0.1 --directory outputs/pages
```

빌드 결과는 `outputs/pages/strikezone-abs-mobile/`에 생성된다. GitHub Pages는 `gh-pages` 브랜치 루트에서 배포한다. 업데이트할 때는 해당 브랜치의 새 작업 폴더에 빌드 결과인 `index.html`, `demo/`, `.nojekyll`만 복사하고 변경 목록을 검토한 뒤 커밋하고 푸시한다. 배포 브랜치는 소스 브랜치와 이력이 분리돼 있다.

## 시작하기

Windows에서는 저장소의 [start-demo.cmd](../scripts/start-demo.cmd)를 더블 클릭한다. 시연 서버가 이미 실행 중이면 브라우저만 연다. Python 3.10 이상이 필요하다. 다음 명령으로도 실행할 수 있다.

```powershell
python -B -X utf8 server/scripts/serve_demo.py --open
```

시연 주소는 [http://127.0.0.1:8786/](http://127.0.0.1:8786/)이다. 같은 노트북에서만 열 수 있다. 콘솔을 열어 두고 종료할 때 Ctrl+C를 누른다. 포트가 다르면 `--port 8786 --upstream-port 8785`의 값을 바꾼다.

## 시연 순서

1. **예시 모드**에서 Space 또는 **다음 투구 시연**을 눌러 가상의 투구 궤적과 판정 표시를 확인한다. 예시 화면은 정지 사진 위에 시뮬레이션 궤적을 그린다. 예시 자료는 브라우저 탭에만 남으며 실제 분석 기록, 정확도 평가와 분리된다.
2. **실제 영상**을 쓰려면 별도 콘솔에서 [기존 판정 서버](local-judgment-web.md)를 시작한다. 8785에서 이미 실행 중이면 그대로 사용한다. 폰 수신 기능이 포함된 버전에서는 해당 저장소 루트에서 `./scripts/start-phone-judgment.ps1`을 사용할 수 있다. 기존 업로드 서버만 실행한 경우에도 **영상 분석**과 **판정 기록**은 사용할 수 있다.
3. 폰과 노트북을 같은 Wi-Fi에 연결한다. **설정**에 표시된 노트북 IP만 앱에 입력한다. **스마트폰 연결됨**을 확인하고 앱을 전면에 둔다. 별도의 TCP 테스트 서버가 같은 포트를 점유하면 기존 판정 서버와 충돌한다.
4. 포구 후 **실제 영상 → 투구 영상 가져오기** 또는 Space를 누른다. 사용자가 요청할 때만 직전 약 4.5초를 가져온다. 파일 업로드는 **영상 분석** 탭에서 파일을 선택하거나 드래그한다.
5. 홈플레이트 앞변 2점 또는 꼭짓점 5개를 표시한다. 슬라이더로 투구 시작 프레임을 찾아 **현재로 지정**을 누른다. 투수 영역을 지정했다면 **시작점 찾기**로 움직임 시작 후보를 확인할 수 있다. 포구 후 Space를 누른 시점과 영상 속 투구 시작 프레임은 다르다.
6. 필요하면 준비 자세 기준, 타자 영역, 존 높이를 보정한다. 타자가 없으면 **수동 존 높이 사용**을 선택하고 두 점을 찍는다. 보정 후 **투구 분석하기**를 누른다. 진행 화면의 분수는 현재 분석 단계의 프레임 수다. **기다리며 기록 보기**로 이전 판정을 확인할 수 있다.
7. 판정이 끝나면 **실시간 판정**에서 분석 영상, 사용한 위치와 판정 근거를 확인한다. 상단 스피커를 켜면 새 판정이 완료됐을 때 브라우저가 한국어로 안내한다. 음성 지원은 브라우저와 설치된 음성에 따라 다르다.
8. **판정 기록**은 서버에서 제공하는 최근 분석 최대 30건을 보여 준다. 번호는 현재 목록 내 순번이다. 재분석도 별도 결과로 남는다. 스트라이크율은 스트라이크 수를 스트라이크와 볼의 합으로 나눈 값이다. 누적 위치는 각 존에 대한 상대 좌표이고 표시 범위를 벗어난 점은 별도로 집계한다.

### 카메라를 고정한 채 연속으로 촬영할 때

첫 클립에서 홈플레이트와 투수 영역을 표시하고 **이 구도 저장**을 누른다. **설정 → 다음 투구 자동 분석**을 켜면 이후 폰에서 받은 영상마다 새 시작 후보를 찾는다. 후보가 없으면 수동 확인 화면에 머문다. 연결 ID 또는 해상도가 달라지면 보정값을 자동 적용하지 않는다. 앱을 다시 연결하거나 카메라를 옮기면 구도를 다시 설정한다. 같은 연결에서 카메라만 움직이는 경우는 직접 **보정 초기화**를 해야 한다. 수동 높이와 타자 영역이 달라질 때도 새 구도를 저장한다.

### 화면 해석

- 실제 판정은 서버의 `preview` 값을 그대로 표시한다. 단일 카메라의 화면 좌표에 기반한 참고 판정이며 물리적인 홈플레이트 통과를 확정하지 않는다.
- 판정 근거는 관측, 보간, 단기 예측, 예측을 구분한다. 판정 불가나 위치 누락에는 임의의 공 위치를 그리지 않는다.
- 서버 설정, 모델 로드, 추론 환경에 따라 분석 시간이 길어질 수 있다. 촬영 전 시연할 클립을 미리 분석해 두면 **판정 기록**에서 바로 다시 볼 수 있다.

## 구현과 검증

시연 서버는 자체 UI와 정적 파일을 제공하고, 같은 노트북의 판정 서버에만 `/api/*`와 `/media/*`를 전달한다. 모델과 영상은 원 서버가 관리한다. 브라우저에서 직접 TCP 소켓을 열지 않는다. 예시 화면, 서체, 아이콘은 외부 CDN을 사용하지 않는다.

```powershell
python -B -m unittest discover -s server/tests -p "test_demo*.py"
node --test server/tests/test_demo_api.mjs server/tests/test_demo_plot.mjs
```

- 통합 검증은 별도 루프백 포트에서 스마트폰 연결 서버와 브라우저를 실행해 수행했다. 모의 TCP 클라이언트가 보낸 640×360, 12fps, 24프레임 합성 영상에서 투수 영역의 움직임이 시작되는 F7을 찾았다. 홈플레이트 2점과 수동 높이를 지정하고 공 검출을 실행했다. 공이 없는 영상이라 두 번 모두 판단 불가로 처리했고, 각각 24프레임의 분석 영상을 생성했다. 같은 연결의 다음 클립에서 구도 재사용과 자동 분석을 확인했다. 이 검증은 실기기 촬영이나 실제 투구의 정확도 측정을 포함하지 않는다.
- 모델은 로컬의 YOLO11s Pose와 BaseballCV ball_tracking_v4-YOLOv11을 사용한다. 음성 확인에는 한국어 음성을 지원하는 브라우저가 필요하다.

## 화면 자산

- [Pretendard Variable](../server/ui/demo/fonts/pretendard-license.txt) 및 [Barlow Condensed ExtraBold Italic](../server/ui/demo/fonts/barlow-license.txt)은 SIL OFL 1.1에 따라 원본과 사용권을 함께 포함했다.
- [예시 야구장 사진](../server/ui/demo/field.png)은 내장 이미지 생성 도구로 만들었다. 생성 프롬프트는 다음과 같다.

> Photorealistic premium baseball telecast still, 16:9 landscape. A straight-on telephoto view from the pitcher's mound toward home plate at a Korean baseball stadium during a night game under bright stadium lighting. Catcher crouched facing the lens in dark navy protective gear with his tan leather mitt raised in the center of frame, umpire in black directly behind. An adult Korean right handed batter in a crisp white uniform with navy batting helmet on the LEFT third of frame, full body in a ready stance, looking toward the pitcher, wooden bat held high. Home plate clearly visible near lower center above bottom edge, catcher exactly centered horizontally. All three full figures fill most of the frame vertically but leave some breathing room. Rich reddish-brown clay with crisp white chalk lines and a strip of green grass in the foreground. Deep dark blue green padded wall and softly defocused spectators in the background. Beautiful contrast, crisp professional sports photography, believable anatomy. No text, no logos, no graphics, no visible baseball, no overlays, no broadcast scorebug, no pitcher in foreground.
