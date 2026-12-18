# 모델·라이선스 결정

최신 확인일: 2026-12-19. 코드 저장소의 라이선스와 가중치·데이터·생성 결과물의 조건은 같은 것으로 취급하지
않는다. 가중치와 생성 음원은 Git이나 코드 배포물에 넣지 않는다. 사용자가 넣는 가사와 참조 오디오의 권리는
사용자가 확인한다.

## 엔진

| 결정 | 근거 |
| --- | --- |
| 새 곡·새 버전·BGM은 ACE Music V1 Flash(16-bit, ab3 15 step, cfg 1, native MLX)로 만든다. 앱과 CLI의 기본 엔진이다 | 같은 요청·seed의 노래 4곡과 BGM 요청 3개(강의 배경음·조용한 게임 BGM·숏츠, seed 3개씩)를 A/B로 들려주자, 사용자는 모두 Flash를 골랐다. 결정적인 차이는 XL의 지직거리는 잡음이었고("B 듣고 와서 A를 들으니 체감된다"), 곡의 완성도는 우열을 못 가렸다. 그 잡음은 XL turbo DiT가 만든다. 마스터링 전후 같고, ACE VAE로 다시 인코딩·디코딩해도 Flash 곡은 깨끗하게 남으며, turbo는 step을 8로 묶어 16을 보내도 같은 파일이 나온다. 120초 곡 생성은 Flash 약 16초, XL 약 80초(적재 포함)이고, 최대 메모리는 Flash 16GB(150초 곡), XL 49–65GB다 |
| 구간 다시 만들기와 커버는 ACE-Step 1.5 XL turbo + 4B 5Hz LM으로 한다. Flash로 만든 버전도 같다 | Flash에는 곡 중간을 다시 만드는 기능이 없다(끝 이어 만들기와 커버만 있다). XL은 사용자 블라인드 청취에서 turbo보다 끊김이 적고 완성도가 높았다. 고친 구간 안에는 XL의 지직거림이 들어갈 수 있다 |
| 부르지 않은 줄 자동 수리(`--repair-attempts`)는 ACE로 만든 곡에서만 켤 수 있다 | 그 수리는 곡을 만든 엔진으로 구간을 다시 만든다 |
| 연주곡의 Flash 계획 언어는 `zxx`로 고정한다 | 열어 두면 계획에 `language: unknown`을 적기도 했다 |
| Flash에 보내는 설명과 가사는 합쳐 4096자 안이어야 하고, 넘으면 보내기 전에 거절한다 | Flash는 넘는 부분을 알리지 않고 잘라 가사 끝이 사라진다. `[Outro]` 태그도 이 안에 들어갈 때만 붙인다 |
| Flash 버전 음원은 원시 PCM을 피크 −1 dBFS의 16-bit WAV로 저장한다 | Flash의 자체 `music.wav`는 −16 LUFS 마스터라 앱의 −9 LUFS 듣기용 사본을 따로 만든다. 원시 피크는 1을 넘고(저장된 31곡 1.04–2.21), 템포 측정은 16-bit만 읽는다. 100 ms 이하로 깨진 샘플은 Flash 재생기처럼 이어 붙이고 그보다 길면 그 생성을 실패로 둔다(Flash 이슈 #177: 86 ms의 1e34 값이 곡 전체를 무음으로 만들었다) |
| Flash가 다시 쓰는 계획의 설명(caption)은 고정하지 않는다 | 조용한 게임 BGM에서 Flash는 "no build-up"이라고 써도 계획에 "dramatic, builds"를 적었다. 계획의 설명을 우리 문장으로 고정한 시험(LM worker 패치)은 고정은 됐지만 음량이 더 출렁였고(변동 중앙값 7.8 LU) 강의 배경음의 반복용이 0/3이 됐다. 앱의 태그 문구를 그대로 넣은 것이 강의 배경음에서 가장 좋았다 |
| `acestep-v15-xl-sft`는 쓰지 않는다 | 보컬은 나오지만 청취에서 음질이 깨졌다 |
| XL DiT는 메모리 64GB 이상인 Mac에서 FP32로 돌리고, 그보다 작으면 행렬 가중치만 BF16으로 둔다 | 체크포인트와 ACE의 macOS 경로가 FP32다. 96GB M5 Ultra에서 같은 요청·seed로 BF16과 같은 곡이 나왔고(저장된 곡 넷: 파형 상관 0.998–1.000, 차이는 신호보다 24–41 dB 작고 대부분 4 kHz 위), 켜져 있는 동안 7GB를 더 쓰지만(25→32GB) diffusion step이 더 빨랐다(150초 곡 0.33초 대 0.45초). 사용자는 이름을 붙인 A/B 청취에서 FP32가 잡음이 덜하게 들렸다고 했다. 고역(4–16 kHz) 에너지·평탄도·바닥 잡음은 두 정밀도가 같았다 |
| MLX VAE 디코딩 조각은 512 latent frame | ACE는 메모리가 64GB를 넘으면 2048로 키운다. 96GB에서 150–180초 곡 디코딩이 12–16초 걸리고 서버가 79–82GB까지 올라 swap이 생겼다. 512는 같은 곡을 2.6초에 디코딩했고 소리 차이는 신호보다 80 dB 작았다 |
| LM 온도 0.6, LM은 4B | 같은 6 seed에서 0.85 → 0.6이 한국어 CER 0.35 → 0.19, 영어 WER 0.45 → 0.32. 1.7B는 4B보다 나빴다 |
| MiniMax Music 3는 기본에서 제외, 모델 삭제 | 사용자가 들은 결과가 모두 반주가 비거나 90·00년대처럼 들렸다. 코드는 남기고 `--engine minimax-music3`로만 고른다 |
| BGM은 이 앱에서 만들고, 효과음은 넣지 않는다 | BGM은 같은 ACE 경로의 연주곡이다. 효과음은 모델·작업 형태·검사·화면이 모두 달라, 만든다면 에셋 엔진 쪽이 맞다 |
| BGM 반복용은 듣기용 사본에서, 마디 첫 박 킥에 맞춰 자른다 | 앱이 재생하고 내보내는 파일이다. 템포 추정(90.11)이 아니라 킥(90.0002)으로 재야 들어 본 24마디 구간이 나온다 |
| 킥이 없는 BGM은 박에 맞춰 자르고, 마디 첫 박은 정하지 않는다 | 조용한 게임 BGM은 첼로 드론이 저역을 채워 킥으로 마디를 찾지 못했다(Flash 9곡 모두 `no_kick`). 모든 악기의 시작음으로 따라간 박은 템포가 곡 안에서 1%까지 휘어도 2–5 ms 안에 맞았다. 킥으로 첫 박을 아는 강의 배경음 8곡에서 첫 박 추정은 시작음 세기 2곡, 저역 타격 2곡, 화음 바뀜 0곡만 맞았다(우연이면 2곡). 온마디 반복은 어느 박에서 시작해도 이음새가 같다 |
| 박으로 자를 때는 이음새 검사를 통과하는 구간을 먼저 고른다. 킥으로 자르는 길은 그대로 둔다 | 조용한 곡은 듣기용 사본의 이득이 2초 사이에도 4–16 dB 오가(압축기·limiter가 시작음마다 다르게 걸림) 가장 잘 맞는 구간이 이득 검사에 자주 걸렸다. 킥으로 자른 반복용은 들어서 확인했고 저장된 14개가 같은 자리로 잘린다 |
| 이음새는 닮은 소리일 때 20 ms를 같은 비율로 섞는다 | 소리 크기를 지키는 섞기가 limiter 천장 위로 피크를 냈다(1.0 > 0.881) |
| 길이가 모자라 잘린 끝은 듣기용 사본에서 4초 페이드아웃한다 | 기본값이 자리 잡은 뒤 저장된 버전 33개 중 3개(추천 버전 둘 포함)가 음악이 제 크기인 채로 파일 끝에서 사라졌다. 버전은 구간 수정의 재료라 바꾸지 않는다 |
| 파일 끝보다 앞에서 갑자기 멈추는 끝은 고치지 않는다 | 쉬고 마지막 한 번을 치는 끝과 측정으로 구분되지 않아, 페이드가 마지막 타격을 묻을 수 있다 |
| 반복용 마디 격자의 통과 여부로 테이크를 거르지 않는다 | 3 ms 기준과 첫 박 킥 유무에 걸려, 박이 일정한 곡과 킥이 없는 연주곡이 떨어진다 |
| BGM 문구는 "no drum fills or stops"를 담는다 | 고른 킥 연타·끊김이 있는 마디가 반복용 안에서 망가진 음악처럼 들렸다. 같은 설정의 새 두 곡에는 없었고 사용자도 그렇게 들었다 |

## 고정 판본

| 대상 | 판본 | 라이선스·출처 |
| --- | --- | --- |
| ACE-Step 코드 | `v0.1.8`, commit `dce621408bee8c31b4fcf4811682eb9359e1bc94` (`bootstrap_ace.sh`가 확인) | MIT, <https://github.com/ACE-Step/ACE-Step-1.5> |
| XL turbo DiT | `ACE-Step/acestep-v15-xl-turbo`, HF revision `d4a0b288b83ebb7e25a8c0b32c573c22e134e8ee`, 4 shard 약 20GB | 모델 카드 MIT, <https://huggingface.co/ACE-Step/acestep-v15-xl-turbo> |
| 기본 묶음(turbo DiT·VAE·Qwen embedding·1.7B LM) | HF revision `19671f406d603126926c1b7e2adc169acbcade22` | 모델 카드 MIT, <https://huggingface.co/ACE-Step/Ace-Step1.5> |
| 4B 5Hz LM | `ACE-Step/acestep-5Hz-lm-4B`, HF revision `0a3ec94b557aea7d508da38b31cfe7341f6ff737`, 2 shard 약 8.4GB | 모델 카드 MIT, <https://huggingface.co/ACE-Step/acestep-5Hz-lm-4B> |
| ACE Music V1 Flash 코드 | `v0.3.2`, commit `9ceb015365da1b90dbeaab9e64f8e75ca6db1e83` (`bootstrap_flash.sh`가 확인), `.runtime/ace-music-flash`, 자체 `.venv`(`uv sync --locked --extra mlx`). Rust 서비스·웹 화면은 쓰지 않고 Python API만 부른다 | Apache-2.0, <https://github.com/ACE-Music/ACE-Music-V1-Flash> |
| ACE Music V1 Flash 가중치 | `ACE-Music/ACE-Music-V1-Flash`, HF revision `24af681c6be59f85cca8213a898de2e0b854ea04`, `lm`(16-bit)·`drafter`·`dit`·`decoder` 21개 파일 약 13.7GB, `.runtime/models/ace-music-v1-flash` | ACE Music v1 Flash Community License. 생성물에 권리를 주장하지 않고 상업 사용 가능. 다른 사람이 쓰는 앱·제품에는 acemusic.ai로 가는 "ACE Music" 표기가 필요해, 앱 위쪽 막대(모든 화면)·설정의 정보·README·CLI 도움말에 넣었다. 라이선스 문구는 [THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES.md)에 있다. 연 매출 50만 달러 통지 조항, 음악 생성 서비스는 별도 라이선스(게임·영상 편집기는 예외), 생성물로 다른 모델을 학습시키지 않는다 |
| Python | CPython `3.12.12`, 프로젝트·ACE·검사 환경을 각각의 venv로 분리 | PSF |
| Electron / TypeScript / esbuild | `44.4.3` / `7.0.2` / `0.28.2` | MIT / Apache-2.0 / MIT |
| 로컬 LLM 도우미(선택) | Ollama 기본 API 또는 OpenAI 호환 loopback 서버 | 사용자가 설치한 런타임·모델의 조건 |

세 모델 저장소의 파일별 크기와 SHA-256은 `scripts/ace-weights.json`에 있다(가중치·설정·토크나이저 41개, 약 38.5GB;
모델 코드 `*.py`는 ACE가 시작할 때 자기 checkout에서 복사하므로 제외). `bootstrap_ace.sh`는 빠진 파일만 위 revision으로
받고 모든 파일의 SHA-256을 확인한다(`scripts/ace_weights.py verify`, 약 20초). `start_ace_api.sh`는 시작마다 고정 파일의
존재·크기와 띄울 DiT·LM이 고정 목록에 있는지 확인한 뒤 `HF_HUB_OFFLINE=1`로 ACE를 켠다. ACE는 시작할 때 모델이 없으면
최신 revision을 받고 Hugging Face가 실패하면 ModelScope에서 받으므로, 파일이 빠지면 새 가중치를 받지 않고 여기서 멈춘다.
기본 묶음은 하나라도 없으면 ACE가 묶음 전체를 다시 받으려 하므로 쓰지 않는 turbo DiT와 1.7B LM도 지우지 않는다.

Flash 가중치 21개 파일의 크기와 SHA-256은 `scripts/flash-weights.json`에 있다(Hugging Face의 파일 목록·LFS 해시와 대조함).
`bootstrap_flash.sh`는 위 commit을 받아 확인하고 빠진 가중치만 받은 뒤 모든 파일의 SHA-256을 확인한다
(`scripts/ace_weights.py verify --pins scripts/flash-weights.json`). `start_flash_api.sh`는 시작마다 고정 파일의 존재·크기를
확인하고 `HF_HUB_OFFLINE=1`로 켠다. Flash가 저장해 두는 사용자 설정(`~/.config/acemusic`)은 읽지 않도록
`.runtime/flash-server/`로 돌린다.

가중치 SHA-256:

- Turbo DiT: `3f6e0797fad420a39bd33979eb6e840e30989e34a3794e843d23b60ec6e422d7`
- VAE: `da17edb604c40deaf09e9b24974e590d1ca83a374070e5d0884cfa4bed9a99b0`
- Qwen embedding: `0437e45c94563b09e13cb7a64478fc406947a93cb34a7e05870fc8dcd48e23fd`
- 1.7B LM: `f161689da73e5ecefa28ff780d51c2d92a00f056d021d7933c779ed5c6cd7db8`
- XL turbo DiT: `e54a8413c981797312f53d512dec9944023d03f42f0740cbe86f62582cc27bdc`,
  `b45f788b6dc9f15957cfa3d9b403f25f3f64c5211ecaf18dda45b67ea6470664`,
  `a4f6bd572eab79cf5f3e4678796f904c6d6c33680a3e6ed09034d6de7cabea4d`,
  `a868b05493c73808408f58b33a903371bb2846b53c8b19bd7476991bc8837259`
- 4B LM: `ada9d0d4ff48f112de3f7b82cd4e7d57b4245932657e8b8edc9a5ded6a23b77f`,
  `6302100c3577e2f1dbf32573e9b5e6e6b1bea7af101b433c2d3d6280faa8ab68`

## 검사 도구

| 구성 | 라이선스·출처 |
| --- | --- |
| MLX Whisper 구현 | Apple MIT: [구현](https://github.com/ml-explore/mlx-examples/tree/main/whisper), [라이선스](https://github.com/ml-explore/mlx-examples/blob/main/LICENSE) |
| Whisper 원 코드·가중치 | MIT: [OpenAI Whisper](https://github.com/openai/whisper) |
| MLX 변환 large-v3-turbo | [게시 모델](https://huggingface.co/mlx-community/whisper-large-v3-turbo), revision `a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb` |
| UMXHQ 보컬·드럼 코드와 가중치 | MIT: [Open-Unmix](https://github.com/sigsep/open-unmix-pytorch), [저자 게시 가중치](https://zenodo.org/records/3370489) |
| FFmpeg | 빌드 옵션에 따라 LGPL/GPL: [라이선스](https://ffmpeg.org/legal.html) |

채택하지 않은 것: Open-Unmix의 기본 `umxl`(가중치가 CC BY-NC-SA), Demucs(코드는 MIT지만
[pretrained 가중치의 허용 범위](https://github.com/facebookresearch/demucs/issues/327#issuecomment-1134828611)가
다름), Spleeter(Python `<3.12` 조건), SongEval(README와 LICENSE의 표기 범위가 불명확).

## Music 3 (이름으로 고를 때만)

`scripts/bootstrap_music3.sh`가 다시 받는 판본은 `mlx-community/MiniMax-Music3-bf16` revision
`83a5f2d365673689df5c8f36e21e108751fd92ea`(6 shard SHA-256 고정)와 `mlx-audio` commit
`784b29e2691a93ca7483147d86f61859dfaa6296`이다. 가중치는 MiniMax-Music3 Community License를 따른다:
[원 라이선스](https://huggingface.co/MiniMaxAI/MiniMax-Music3/blob/main/LICENSE)의 상업 제품·서비스 UI 표기,
일정 매출 이상의 별도 허가, 공개 콘텐츠의 AI 생성 고지 조건이 있다. 옮겨 쓴 코드의 고지는
[THIRD-PARTY-NOTICES](../THIRD-PARTY-NOTICES.md)에 있다.

## 보류

- FastAPI 서버: 앱은 CLI를 자식 프로세스로 실행하고 `project.json`으로 진행을 읽는다. 여러 클라이언트가 동시에
  붙어야 할 때 loopback 인증과 함께 추가한다.
