# 치이카와 우사기 Codex 펫

macOS에서 작업을 맡기면 생일요정 우사기가 지팡이를 휘두릅니다. 답변이 끝나 읽지 않은 결과가 있으면 우사기가 키보드를 두드립니다. 대기, 좌우 이동, 점프를 포함해 기본 동작 9개와 포인터를 따라보는 16방향 자세가 들어 있습니다.

| 작업 중 | 읽지 않은 완료 결과 |
| --- | --- |
| ![지팡이를 휘두르는 생일요정 우사기](preview/working.gif) | ![키보드를 두드리는 우사기](preview/ready.gif) |

## 펫 설치

macOS용 ChatGPT 데스크톱 앱에서 Codex를 엽니다. 터미널에서 다음 세 줄을 실행합니다. Git과 Python 3.9 이상이 필요합니다.

```sh
git clone https://github.com/geonha-gorgeous/chiikawa-usagi-codex-pet.git
cd chiikawa-usagi-codex-pet
python3 install.py
```

앱의 `Settings → Pets`에서 `Refresh`를 누르고 `Usagi`를 선택합니다. 채팅에 `/pet`을 입력하면 우사기가 화면에 나타납니다. [OpenAI 펫 사용 안내](https://learn.chatgpt.com/docs/pets)

이미 계정에 저장된 `Usagi`가 예전 동작을 보여준다면, 이 저장소를 연 Codex 채팅에 ‘현재 선택된 Usagi의 그림을 `pet/usagi/spritesheet.webp`로 업데이트해 줘’라고 요청합니다. 설치 명령은 이 Mac의 파일을 갱신하며, 계정에 저장된 펫의 그림은 별도로 갱신해야 합니다.

## 음성 알림 설치

개인적으로 사용할 MP3 12개를 한 폴더에 모읍니다. 아래 명령은 그 폴더 이름이 `~/Downloads/usagi-sounds`일 때의 예시입니다. 원본 다운로드 파일명과 설치용 파일명을 모두 인식합니다. 공개 저장소에는 녹음의 출처와 설치 도구를 담았습니다. [음원 12개와 파일명 목록](CREDITS.md#음성)

```sh
python3 install.py --sounds "$HOME/Downloads/usagi-sounds"
```

이 명령 하나로 펫과 알림을 함께 설치할 수 있습니다. 이미 이 설치기로 음성을 설치했다면 새 버전에서 `python3 install.py`만 실행해도 기존 음원을 유지하며 알림 설정을 갱신합니다. 설치 후 앱의 `Settings → Hooks` 또는 Codex CLI의 `/hooks`에서 추가된 `usagi.py` 명령을 검토하고 신뢰를 허용합니다. [OpenAI 훅 설정 안내](https://developers.openai.com/codex/hooks#review-and-trust-hooks)

다른 음성 알림도 사용 중이라면 한 동작에서 두 소리가 날 수 있습니다.

스피커와 파일을 먼저 확인하려면 터미널에서 ‘킁킁’을 재생해 보세요.

```sh
python3 "${CODEX_HOME:-$HOME/.codex}/chiikawa-usagi/usagi.py" --preview sniff.mp3
```

### 배경음을 줄여서 설치하려면

위의 설치 명령은 준비한 MP3를 그대로 사용합니다. 출처 표에 적힌 원본 녹음으로 시작한다면 아래 순서로 배경음을 줄인 후 설치할 수 있습니다. ‘브르르’는 짧은 기합의 앞뒤를 다듬고, ‘킁킁’은 음악이 깔린 장면에서 숨소리를 골라냅니다. 이미 정리한 파일은 그대로 설치하면 됩니다.

이 처리 도구는 Apple Silicon Mac에서 검증했습니다. 아래 의존성 조합에는 Apple Silicon용 Python 3.11과 FFmpeg가 필요합니다. 첫 실행 때 모델 4개(약 246MB)를 내려받습니다. 처리할 음성은 Mac에 머뭅니다. 출력은 새 폴더를 지정합니다.

```sh
python3.11 -m venv .venv-audio
.venv-audio/bin/python -m pip install -r tools/audio-requirements.txt
.venv-audio/bin/python tools/prepare_audio.py "$HOME/Downloads/usagi-sounds" "$HOME/Downloads/usagi-clean"
python3 install.py --sounds "$HOME/Downloads/usagi-clean"
```

## 어떤 소리가 나나요?

Codex가 작업 권한을 요청하거나 입력 도구로 질문을 띄울 때 우사기가 한 번 울립니다. 세 가지 목소리를 번갈아 쓰며, 같은 요청이 중복 전달되면 한 번만 재생합니다. 채팅 시작, 일반 작업과 재시도, 답변 완료는 무음입니다. 설치한 음원 12개는 모두 `--preview`로 개별 재생할 수 있습니다.

## 설치 위치와 제거

기본 설치 위치는 `~/.codex/pets/usagi/`와 `~/.codex/chiikawa-usagi/`입니다. `CODEX_HOME`을 설정했다면 그 폴더를 사용합니다. 음성 설치 시 `hooks.json`에 우사기 항목을 추가합니다.

저장소 폴더에서 다음 명령을 실행하면 설치기가 추가한 펫 파일과 음성 알림을 제거합니다.

```sh
python3 install.py --uninstall
```

## 원작과 저작권

이 프로젝트는 나가노(ナガノ)의 ‘치이카와’를 좋아하는 팬이 만든 비공식 창작물입니다. 원작과 우사기 캐릭터의 저작권은 나가노에게 있습니다. TV 애니메이션의 저작권 표기는 ‘©ナガノ / ちいかわ製作委員会’입니다. 펫 그림은 공식 자료를 참고해 새로 제작했습니다. [치이카와 애니메이션 공식 사이트](https://www.anime-chiikawa.jp/) · [그림과 음성 출처](CREDITS.md)
