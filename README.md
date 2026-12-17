# 치이카와 우사기 Codex 펫

[macOS 펫 설치](#macos-펫-설치) · [macOS 음성 알림](#macos-음성-알림-설치) · [macOS 권한 안내](#usagi-replay-권한-안내) · [Windows 음성 알림](#windows-음성-알림)

macOS에서 작업을 맡기면 생일요정 우사기가 지팡이를 휘두릅니다. 답변이 끝나 읽지 않은 결과가 있으면 우사기가 키보드를 두드립니다. 대기, 좌우 이동, 점프를 포함해 기본 동작 9개와 포인터를 따라보는 16방향 자세가 들어 있습니다.

| 작업 중 | 읽지 않은 완료 결과 |
| --- | --- |
| ![지팡이를 휘두르는 생일요정 우사기](preview/working.gif) | ![키보드를 두드리는 우사기](preview/ready.gif) |

## macOS 펫 설치

macOS용 ChatGPT 데스크톱 앱에서 Codex를 엽니다. 터미널에서 다음 세 줄을 실행합니다. Git과 Python 3.9 이상이 필요합니다.

```sh
git clone https://github.com/geonha-gorgeous/chiikawa-usagi-codex-pet.git
cd chiikawa-usagi-codex-pet
python3 install.py
```

앱의 `Settings → Pets`에서 `Refresh`를 누르고 `Usagi`를 선택합니다. 채팅에 `/pet`을 입력하면 우사기가 화면에 나타납니다. [OpenAI 펫 사용 안내](https://learn.chatgpt.com/docs/pets)

이미 계정에 저장된 `Usagi`가 예전 동작을 보여준다면, 이 저장소를 연 Codex 채팅에 ‘현재 선택된 Usagi의 그림을 `pet/usagi/spritesheet.webp`로 업데이트해 줘’라고 요청합니다. 설치 명령은 이 Mac의 파일을 갱신하며, 계정에 저장된 펫의 그림은 별도로 갱신해야 합니다.

## macOS 음성 알림 설치

개인적으로 사용할 [MP3 12개](CREDITS.md#음성)를 한 폴더에 모읍니다. 원본 다운로드 파일명과 설치용 파일명을 모두 인식합니다. 메시지를 보낼 때 생일요정의 주문도 들으려면 [생일요정 음성 추가](#생일요정-음성-추가)를 먼저 따라 하세요. 공개 저장소에는 녹음 파일을 포함하지 않습니다.

음원 폴더가 `~/Downloads/usagi-sounds`라면 다음 명령을 실행합니다.

```sh
python3 install.py --sounds "$HOME/Downloads/usagi-sounds"
```

이 명령 하나로 펫과 알림을 함께 설치할 수 있습니다. 이미 이 설치기로 음성을 설치했다면 새 버전에서 `python3 install.py`만 실행해도 기존 음원을 유지하며 알림 설정을 갱신합니다. 설치 후 앱의 `Settings → Hooks` 또는 Codex CLI의 `/hooks`에서 추가된 `usagi.py` 명령을 검토하고 신뢰를 허용합니다. [OpenAI 훅 설정 안내](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

다른 음성 알림도 사용 중이라면 한 동작에서 두 소리가 날 수 있습니다.

스피커와 파일을 먼저 확인하려면 터미널에서 ‘킁킁’을 재생해 보세요.

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/chiikawa-usagi/usagi.py" --preview sniff.mp3
```

### 생일요정 음성 추가

[Usagi birthday spell](https://www.myinstants.com/en/instant/usagi-birthday-spell-28735/)에서 받은 원본 `usagi-birthday-spell.mp3`를 다운로드 폴더에 둡니다. FFmpeg와 NumPy 1.20 이상이 설치된 환경에서 아래 명령을 실행합니다. 보정 도구가 원본을 확인한 뒤 배경 노래와 잔향을 줄인 3.59초짜리 WAV를 만듭니다.

```sh
python3 tools/prepare_birthday.py "$HOME/Downloads/usagi-birthday-spell.mp3" "$HOME/Downloads/usagi-sounds/birthday-spell-v2.wav"
```

이미 보정한 WAV가 있으면 위 단계를 건너뜁니다. MP3 12개와 `birthday-spell-v2.wav`를 같은 폴더에 넣고 설치하거나 갱신합니다. 아래 절차로 MP3를 먼저 정리했다면 WAV 출력 폴더와 설치 경로를 모두 `usagi-clean`으로 바꿉니다.

```sh
python3 install.py --sounds "$HOME/Downloads/usagi-sounds"
```

시작음과 완료음을 차례로 미리 들으려면 아래 명령을 한 줄씩 실행합니다.

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/chiikawa-usagi/usagi.py" --preview birthday-spell-v2.wav
python3 "${CODEX_HOME:-$HOME/.codex}/chiikawa-usagi/usagi.py" --preview puriyaha.mp3
```

### 메시지를 보낼 때마다 생일요정 3회 재생

생일요정 음성은 들리는데 그림이 멈춰 있다면 macOS용 재생 도우미 `usagi-replay`를 설치할 수 있습니다. 기본 펫이나 음성 알림만 쓰려면 이 단계를 건너뜁니다. Windows에서도 이 도우미가 필요 없습니다.

#### usagi-replay 권한 안내

`--replay`로 설치한 도우미가 실행될 때 macOS에서 ‘시스템 개인정보 보호 윈도우 선택기를 우회’해 화면과 오디오에 직접 접근한다는 안내가 뜰 수 있습니다. 메시지를 보낼 때마다 사용자가 창을 고르지 않아도 도우미가 펫 창을 직접 찾기 때문입니다.

- ‘손쉬운 사용’ 권한으로 펫 창의 위치를 찾고, 재생 중에 창을 옮겼는지 확인합니다.
- ‘화면 및 시스템 오디오 녹음’ 권한으로 펫 뒤의 배경을 읽어 생일요정을 그립니다. 동작이 끝난 뒤에도 펫이 멈췄는지 확인합니다.

macOS가 허용하는 접근 범위는 펫보다 넓습니다. [도우미 코드](hooks/UsagiReplay.swift)는 펫이 차지하는 사각형 안에서만 화면을 읽습니다. 그 뒤에 다른 앱이 있으면 겹치는 부분도 포함됩니다. 화면은 메모리에서만 처리하며 저장하거나 전송하지 않습니다.

권한 창에는 오디오도 표시되지만 도우미는 시스템 소리를 녹음하지 않습니다(`capturesAudio = false`). 우사기 목소리는 Mac에 저장된 파일에서 재생합니다.

허용하지 않아도 기본 펫과 음성 알림은 작동합니다. 생일요정 3회 재생과 멈춤 복구만 건너뜁니다. 이미 허용했다면 ‘시스템 설정 → 개인정보 보호 및 보안 → 화면 및 시스템 오디오 녹음’에서 `usagi-replay`의 접근을 끌 수 있습니다. [Apple의 권한 관리 안내](https://support.apple.com/ko-kr/guide/mac-help/mchld6aa7d23/mac)

#### 재생 도우미 설치

macOS 14 이상, Swift 컴파일러(`swiftc`), 생일요정 WAV가 필요합니다.

```sh
python3 install.py --sounds "$HOME/Downloads/usagi-sounds" --replay
```

이 설치기로 생일요정 음성을 이미 설치했다면 `python3 install.py --replay`만 실행합니다.

메시지를 보내면 우사기가 지팡이를 3번 휘두릅니다. 첫 동작에 맞춰 주문이 한 번 나옵니다. 목소리의 속도와 음높이는 그대로 두고 동작 시간을 음성 길이에 맞춥니다. 메시지를 연달아 보내면 앞선 동작이 끝난 뒤 다음 주문과 동작을 함께 재생합니다.

이전 버전의 도우미를 쓰고 있다면 `python3 install.py --replay`를 다시 실행하세요. 그래야 대기 중인 메시지마다 음성과 음량을 따로 기억합니다.

도우미는 누락된 프레임을 한 번씩, 한 동작에서 최대 3번 다시 그립니다. 펫을 숨겼거나 동작 줄이기를 켰다면 음성만 재생합니다. 재생 중 펫을 옮기면 현재 재생과 대기 중인 동작이 중단됩니다.

생일요정 재생이 끝나면 도우미가 원래 펫 창의 캐릭터 영역을 초당 최대 4회 확인합니다. 대기 자세나 생일요정이 평소보다 오래 멈춰 있으면 그 자리에 대기 동작을 무음으로 재생합니다. 커서가 펫에서 멀리 떨어져 있고 우사기가 같은 방향을 1.8초 이상 바라볼 때도 대기 동작을 재생합니다. 원래 펫이 다시 움직이거나 커서를 가까이 가져가면 보완 동작이 끝납니다.

펫을 옮기거나 숨기면 확인을 중단합니다. 화면을 잠그거나 동작 줄이기를 켜도 마찬가지입니다. 다음 생일요정 재생이 끝나면 다시 확인합니다.

### MP3 12개의 배경음을 줄여서 설치하려면

위의 설치 명령은 준비한 MP3를 그대로 사용합니다. 출처 표에 적힌 원본 녹음으로 시작한다면 아래 순서로 배경음을 줄인 후 설치할 수 있습니다. ‘브르르’는 짧은 기합의 앞뒤를 다듬고, ‘킁킁’은 음악이 깔린 장면에서 숨소리를 골라냅니다. 이미 정리한 파일은 그대로 설치하면 됩니다.

이 처리 도구는 Apple Silicon Mac에서 검증했습니다. 아래 의존성 조합에는 Apple Silicon용 Python 3.11과 FFmpeg가 필요합니다. 첫 실행 때 모델 4개(약 246MB)를 내려받습니다. 처리할 음성은 Mac에 머뭅니다. 출력은 새 폴더를 지정합니다.

```sh
python3.11 -m venv .venv-audio
.venv-audio/bin/python -m pip install -r tools/audio-requirements.txt
.venv-audio/bin/python tools/prepare_audio.py "$HOME/Downloads/usagi-sounds" "$HOME/Downloads/usagi-clean"
python3 install.py --sounds "$HOME/Downloads/usagi-clean"
```

## Windows 음성 알림

Windows에서 Codex가 PowerShell로 훅을 실행할 때 쓰는 음성 알림입니다. 설치기는 펫 파일도 함께 복사합니다. WSL은 지원 범위에 포함되지 않습니다. 생일요정 3회 재생과 드래그 도우미는 macOS 전용입니다.

[Windows Server 2025](https://github.com/geonha-gorgeous/chiikawa-usagi-codex-pet/actions/runs/49474926167)와 Windows 데스크톱에서 설치, PowerShell 훅 4개, 미리 듣기, 제거를 확인했습니다. [통합 테스트](tests/test_windows_integration.py)는 무음으로 실행합니다. 기본 출력 장치를 사용한 별도 테스트에서는 재생 프로그램이 음원을 끝까지 처리했습니다. 실제 스피커에서 소리가 났는지는 확인하지 못했습니다.

### 준비

[Python 3.9 이상](https://www.python.org/downloads/windows/)과 [FFmpeg Windows 빌드](https://www.gyan.dev/ffmpeg/builds/)가 필요합니다. WinGet을 사용한다면 PowerShell에서 다음 명령으로 FFmpeg를 설치합니다.

```powershell
winget install "FFmpeg (Essentials Build)"
```

새 PowerShell을 열고 세 명령 모두 버전을 출력하는지 확인합니다. 설치할 때는 `ffmpeg.exe`로 음원을 검사하고, 알림이 울릴 때는 `ffplay.exe`로 재생합니다.

```powershell
py -3 --version
ffmpeg.exe -version
ffplay.exe -version
```

`py`를 찾지 못하면 `python --version`으로 3.9 이상인지 확인한 뒤 아래 명령의 `py -3`을 `python`으로 바꿉니다.

저장소를 클론하거나 ZIP을 풀고 `install.py`가 있는 폴더에서 PowerShell을 엽니다. 음원은 저장소에 포함되지 않습니다. [MP3 12개](CREDITS.md#음성)를 원본 파일명 그대로 `$HOME\Downloads\usagi-sounds` 폴더에 모읍니다.

### 시작음 추가 (선택)

메시지를 보낼 때 ‘우루유라 하잇 야하’를 들으려면 `birthday-spell-v2.wav`를 MP3와 같은 폴더에 둡니다. WAV가 없다면 [생일요정 원본 MP3](https://www.myinstants.com/en/instant/usagi-birthday-spell-28735/)를 다운로드 폴더에 저장하고 아래 명령으로 WAV를 만듭니다. 이 단계를 건너뛰어도 완료음과 권한·입력 요청 알림은 울립니다.

```powershell
py -3 -m pip install "numpy>=1.20"
py -3 .\tools\prepare_birthday.py "$HOME\Downloads\usagi-birthday-spell.mp3" "$HOME\Downloads\usagi-sounds\birthday-spell-v2.wav"
```

### 설치와 미리 듣기

```powershell
py -3 .\install.py --sounds "$HOME\Downloads\usagi-sounds"
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { "$HOME\.codex" }
$usagi = Join-Path $codexHome "chiikawa-usagi\usagi.py"
py -3 $usagi --list
py -3 $usagi --preview puriyaha.mp3
```

목록에 음원 12개가 보이면 설치가 끝났습니다. 시작음까지 넣었다면 13개입니다. 마지막 줄을 실행하면 ‘브리야하 이하’가 들립니다. 시작음은 `py -3 $usagi --preview birthday-spell-v2.wav`로 확인합니다.

Codex CLI에서 `/hooks`를 열고 `usagi.py`를 실행하는 네 항목(`UserPromptSubmit`, `Stop`, `PermissionRequest`, `PreToolUse`)을 검토한 뒤 신뢰를 허용합니다. [OpenAI 훅 설정 안내](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)

미리 듣기만 되고 알림이 울리지 않으면 Codex와 PowerShell의 `CODEX_HOME`이 같은지, `/hooks`에서 새 명령을 신뢰했는지 확인합니다. 기존 음원을 유지하면서 코드나 재생기 경로를 갱신하려면 `py -3 .\install.py`를 실행합니다. 펫과 알림을 제거하려면 `py -3 .\install.py --uninstall`을 실행합니다.

## 어떤 소리가 나나요?

메시지를 보낼 때마다 ‘우루유라 하잇 야하’(`birthday-spell-v2.wav`)가 한 번 나옵니다. 생일요정 WAV를 설치하지 않으면 시작음은 나오지 않습니다. [메시지 전송 이벤트](https://learn.chatgpt.com/docs/hooks#userpromptsubmit)를 기준으로 재생하므로 펫을 숨겨도 소리가 날 수 있습니다.

직접 요청한 작업이 정상적으로 끝나면 완료 신호가 여러 번 와도 ‘브리야하 이하’(`puriyaha.mp3`)가 한 번만 나옵니다. 완료음은 미리 듣기 음량의 72%로 재생합니다. 작업이 실패하거나 취소되면 완료음이 나오지 않습니다. 일반 도구 실행, 재시도, 하위 에이전트의 작업 완료는 무음입니다.

Windows에서 완료음 재생에 실패하면 같은 작업의 완료 신호가 다시 올 때만 재시도합니다. 같은 대화에서 새 메시지를 보내면 이전 작업의 완료음은 재시도하지 않습니다.

Codex가 작업 권한을 요청하거나 입력 도구로 질문을 띄우면 별도 알림이 울립니다. 같은 요청에는 한 번만 울립니다.

‘우야이하’, ‘우라’, ‘허’를 무작위 순서로 한 번씩 재생합니다. 세 소리가 다 나오면 순서를 다시 섞고, 같은 소리가 연달아 나오지 않게 합니다. ‘우라’ 차례에는 일반 버전과 고음 버전을 번갈아 씁니다. 설치한 MP3 12개는 모두 `--preview`로 개별 재생할 수 있습니다.

## macOS에서 우사기를 드래그할 수 없을 때 (실험 기능)

우사기를 잡으려는데 뒤쪽 창이 클릭된다면 macOS용 임시 드래그 도우미를 시험할 수 있습니다. 기본 설치에는 포함되지 않습니다. Swift와 macOS 손쉬운 사용 권한이 필요합니다.

우사기 전체가 한 화면 안에 보이도록 한 뒤 저장소 폴더에서 아래 명령을 실행합니다. 이 명령은 도우미가 우사기 창을 찾고 위치를 변경할 권한이 있는지 확인합니다. 창을 움직이거나 드래그 기능을 켜지는 않습니다.

```sh
swift tools/UsagiWindowDrag.swift --check
```

검사가 통과하면 다음 명령을 실행합니다. 커서를 우사기 몸통 가운데에 잠깐 올려둔 뒤 마우스 왼쪽 버튼으로 끌어 보세요.

```sh
swift tools/UsagiWindowDrag.swift --until-hidden
```

입력이 뒤쪽 창으로 통과할 때만 몸통 위에 작은 투명 창을 띄워 같은 화면 안에서 우사기를 옮깁니다. 이 영역에서는 일반 클릭이 무시될 수 있습니다. 종료하려면 터미널에서 `Control+C`를 누르세요. 펫을 숨기거나 원래 펫 창이 입력을 다시 받는 것을 감지하면 도우미도 종료됩니다.

도우미는 드래그만 보완합니다. 애니메이션이 멈추는 문제와 클릭 메뉴는 별개입니다. 모의 드래그와 실제 창 탐지까지 확인했으며, 멈춘 펫을 마우스로 옮기는 동작은 아직 검증하지 못했습니다.

## macOS 설치 위치와 제거

기본 설치 위치는 `~/.codex/pets/usagi/`와 `~/.codex/chiikawa-usagi/`입니다. `CODEX_HOME`을 설정했다면 그 폴더를 사용합니다. 음성 설치 시 `hooks.json`에 우사기 항목을 추가합니다.

저장소 폴더에서 다음 명령을 실행하면 설치기가 추가한 펫 파일과 음성 알림을 제거합니다.

```sh
python3 install.py --uninstall
```

## 원작과 저작권

이 프로젝트는 나가노(ナガノ)의 ‘치이카와’를 좋아하는 팬이 만든 비공식 창작물입니다. 원작과 우사기 캐릭터의 저작권은 나가노에게 있습니다. TV 애니메이션의 저작권 표기는 ‘©ナガノ / ちいかわ製作委員会’입니다. 펫 그림은 공식 자료를 참고해 새로 제작했습니다. [치이카와 애니메이션 공식 사이트](https://www.anime-chiikawa.jp/) · [그림과 음성 출처](CREDITS.md)
