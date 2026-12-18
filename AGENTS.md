# 저장소 작업 원칙

- Python 3.12를 사용한다. 프로젝트 환경은 루트 `.venv`, 앱 기본 엔진(ACE Music V1 Flash) 환경은
  `.runtime/ace-music-flash/.venv`, 구간 수정 엔진(ACE-Step XL turbo) 환경은 `.runtime/ace-step-1.5/.venv`로 분리한다. Music 3 코드와 그 음원·요청은 보존한다
  (모델·실행 환경은 사용자 요청으로 삭제, `scripts/bootstrap_music3.sh`로 다시 준비).
- 모델, 생성 음원, 개인 입력, 작업 프로젝트, 로그는 Git에 넣지 않는다.
- `project.json`이 프로젝트·작업·artifact·선택 이력의 정본이다. 저장은 같은 디렉터리의
  임시 파일을 `fsync`한 뒤 원자적으로 교체한다.
- 완료 artifact를 재사용하려면 파일 존재, 크기, SHA-256이 모두 일치해야 한다.
  새 생성은 과거 결과를 묵시적으로 재사용하지 않는다.
- 원본 후보와 과거 revision은 덮어쓰지 않는다. repaint와 export는 새 artifact다.
- 자동 QC와 사람 청취 상태를 합치지 않는다. 자동 검사가 성공해도 `unreviewed`가 기본이다.
- renderer 또는 향후 앱에는 임의 파일 접근·명령 실행 권한을 노출하지 않는다.
- 기존 `local-tts-engine`은 설계 참고 대상일 뿐, 환경·모델·개인 데이터의 런타임 의존성이 아니다.

검사 명령:

```bash
uv sync --python 3.12.12 --group dev
uv run python -m compileall -q src tests
uv run pytest
npm run check:app
npm run test:app
```

작업 서비스의 계약은 `uv run music-engine serve`를 띄운 뒤
`uv run --project ../arkAgent ark-engine-check http://127.0.0.1:47833`로 확인한다(모델을 올리지 않는다).

실제 추론 검사는 CLI 생성으로 한다. CLI는 새 곡에는 Flash를, 구간 수정에는 ACE(XL turbo)를 켜서 쓰고, 끝나면 엔진이
스스로 꺼진다. 엔진을 직접 부르는 실측 스크립트는 `scripts/start_flash_api.sh`·`scripts/start_ace_api.sh`로 손으로 켠
서버를 쓰고, 끝나면 그 서버를 끈다. 앱·README·CLI 도움말의 "ACE Music"(acemusic.ai 링크) 표기는 Flash 가중치
라이선스의 조건이라 지우지 않는다.
일이 없을 때 모델 메모리를 쥐지 않는다(arkAgent 엔진 계약). Music 3 검사는 Music 3를 다시 준비한 뒤 `--engine minimax-music3`를
명시해서만 한다.
실제 추론을 mock 검사로 대체했다고 기록하지 않는다.
