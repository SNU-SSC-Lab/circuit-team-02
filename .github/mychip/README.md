# .github/mychip — MyChip 팀 검사기 사본

`.github/workflows/mychip.yml`(MyChip team check)이 쓰는 검사기입니다. 이 저장소가 Public이어도 CI가 돌도록
비공개 `circuit-integration`의 reusable workflow를 호출하지 않고, 필요한 파일을 여기에 복사해 둡니다.

| 경로 | 내용 |
| --- | --- |
| `harness/` | `run.py`(RTL 탐색·포트 계약·Verilator lint·cocotb 핀 수준 시뮬레이션), `flow.py`(최상위 구조), `pdk.py`(공통 표준셀 합성·gate-level·보드 타이밍), `analog.py`(아날로그 선언), `mutants.py`(검사기 자체 시험), `report.py`(❌/⚠️ 판정) |
| `contract/` | 공통 핀·프로토콜 계약(`interface.toml`), 최상위 구조(`flow.toml`), PDK 이름·해시(`pdk.toml`), 팀별 칩·top·RTL 경로(`teams.toml`), 보드 결정(`system.toml`) |
| `golden/` | 안내서 기준 정답 모델과 시험 벡터 |

- 출처: `SNU-SSC-Lab/circuit-integration` 커밋 `884e74d`. 내용은 바꾸지 않았습니다.
- PDK 파일은 들어 있지 않습니다. CI가 실행할 때 공개 사본을 고정 커밋과 SHA-256으로 내려받습니다(`harness/fetch_pdk.sh`).
- 이 사본이 하는 일: **이 팀 칩 하나**의 검사. 다른 팀 칩과의 교차 검사, 제출 후보 커밋 고정(pin bump)은
  `circuit-integration`의 nightly가 합니다.
- 갱신: `circuit-integration`의 `harness/`·`contract/`·`golden/`이 바뀌면 같은 커밋의 파일로 덮어쓰고, 이 README의 커밋을 고칩니다.
  RTL 위치나 top 이름은 여기를 고치지 말고 저장소 루트의 `mychip.toml`로 바꿉니다.
