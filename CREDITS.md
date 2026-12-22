# 제작 및 출처

## 원작과 펫 그림

우사기는 나가노(ナガノ)의 만화 ‘치이카와’에 등장하는 캐릭터입니다. 원작과 캐릭터의 저작권은 나가노에게 있습니다. TV 애니메이션의 저작권 표기는 ‘©ナガノ / ちいかわ製作委員会’입니다. [TV 애니메이션 공식 사이트](https://www.anime-chiikawa.jp/) · [애니메이션 배급사 작품 정보](https://happinet-phantom.com/lineup/1646/)

이 Codex 펫은 비공식 팬 창작물입니다. 공식 캐릭터 그림과 에피소드 스틸을 참고해 ImageGen으로 새 그림을 만들었습니다. 달릴 때의 얼굴 각도는 55화, 귀가 얼굴 양옆으로 처지는 자세는 281화를 참고했습니다. 이 그림으로 기본 동작 9개와 포인터를 따라보는 16방향 자세를 구성했습니다. [캐릭터 소개](https://www.anime-chiikawa.jp/chara.html) · [55화 스틸](https://www.anime-chiikawa.jp/images/episodes/055.jpg) · [281화 스틸](https://www.anime-chiikawa.jp/images/episodes/281.jpg)

생일요정이 지팡이를 세웠다가 내미는 동작은 영상 속 우사기의 자세를 참고해 새로 그렸습니다. [생일요정 우사기 참고 영상](https://www.youtube.com/shorts/fngkB2GbLrQ)

## 음성

저장소의 [보정 음원 14개](sounds/) 중 MP3 12개는 아래 Myinstants 게시물에서 받았습니다. 생일요정과 빨간 우사기의 WAV 출처는 표 아래에 있습니다. 원본 파일명과 링크 제목은 각 게시물의 표기를 따랐습니다. 각 녹음의 방송 회차와 더빙 판본은 확인하지 못했습니다.

| 알림 파일명 | 게시물의 원본 파일명 | 출처 |
| --- | --- | --- |
| `bryy.mp3` | `bryy.mp3` | [Bryy](https://www.myinstants.com/en/instant/bryy-79320/) |
| `fight.mp3` | `usagi-fight.mp3` | [Usagi fight](https://www.myinstants.com/en/instant/usagi-fight-51772/) |
| `haiyaha.mp3` | `haiyaha.mp3` | [Haiyaha!](https://www.myinstants.com/en/instant/haiyaha-15850/) |
| `huh.mp3` | `chiikawa-usagi-huh.mp3` | [Chiikawa usagi huh](https://www.myinstants.com/en/instant/chiikawa-usagi-huh-99423/) |
| `puriyaha.mp3` | `puriyaha-yiha.mp3` | [Puriyaha Yiha](https://www.myinstants.com/en/instant/puriyaha-yiha-67834/) |
| `sniff.mp3` | `usagi-sniffing-melon.mp3` | [Usagi sniffing melon](https://www.myinstants.com/en/instant/usagi-sniffing-melon-69778/) |
| `unayaha.mp3` | `unayaha_jQIyUnN.mp3` | [Unayaha](https://www.myinstants.com/en/instant/unayaha-28720/) |
| `ura.mp3` | `wula.mp3` | [Wula!](https://www.myinstants.com/en/instant/wula-70712/) |
| `wula-high.mp3` | `wula-high-note.mp3` | [Wula high note](https://www.myinstants.com/en/instant/wula-high-note-51138/) |
| `wulala.mp3` | `wulalawulala.mp3` | [Wulalawulala](https://www.myinstants.com/en/instant/wulalawulala-98035/) |
| `wuyayiha.mp3` | `wuyayiha.mp3` | [Wuyayiha](https://www.myinstants.com/en/instant/wuyayiha-31265/) |
| `yaha-long.mp3` | `usagi-yahaaaaaa.mp3` | [usagi yahaaaaaa](https://www.myinstants.com/en/instant/usagi-yahaaaaaa-49847/) |

클립마다 발성을 골라 배경음을 줄였습니다. ‘브르르’는 앞뒤 잡음을 잘라 기합 원음을 살렸고, ‘킁킁’은 숨소리가 들리는 구간을 남겼습니다. 음성 분리에는 Demucs와 MVSEP의 영화 음향 분리 모델을 사용했습니다. [Demucs](https://github.com/facebookresearch/demucs) · [MVSEP CDX23](https://github.com/ZFTurbo/MVSEP-CDX23-Cinematic-Sound-Demixing)

생일요정 주문은 기본 시작음입니다. [Usagi birthday spell](https://www.myinstants.com/en/instant/usagi-birthday-spell-28735/)의 `usagi-birthday-spell.mp3`를 [보정 도구](tools/prepare_birthday.py)로 처리하면 `birthday-spell-v2.wav`가 만들어집니다. 이 도구는 해당 녹음의 음높이와 발음 시점에 맞춰 배경 노래와 잔향을 줄입니다. [보정 방법](README.md#생일요정-음성-추가)

질문음 `red-yaha.wav`는 @ChiikawaSoundboard가 올린 [Red Usagi](https://www.online-soundboard.com/sound/red-usagi/102182)에서 낮은 ‘야하’가 들리는 0.198초부터 0.911초까지를 잘라 만들었습니다. 원래 음높이를 유지하고 양끝을 부드럽게 다듬은 뒤 음량을 조정했습니다. [37화 〈ふしぎな杖②〉 장면 설명](https://anigala-rew.jp/chiikawa-review20221210/2/)

Myinstants의 이용약관은 사이트 이용 범위를 개인적·비상업적 용도로 명시합니다. 이 프로젝트는 해당 음원을 다시 배포할 허락을 별도로 확인하지 못했습니다. [Myinstants 이용약관](https://www.myinstants.com/en/terms_of_use.html)
