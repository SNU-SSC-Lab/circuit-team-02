# circuit-team-02 · 해밍 거리 · 4후보 WTA

MyChip 2026 4차(0.5 µm CMOS) 회로팀. 안내서 팀 2: 해밍 거리와 4후보 승자 선택 (5바이트 → 1바이트). top `t2_top`.

## 폴더 구조

| 경로 | 내용 |
| --- | --- |
| `src/` | 설계 원본 전부: RTL(`rtl/`), testbench(`tb/`), `Makefile`, RTL 설명서(`README_RTL.md`) |
| `mychip/` | 합성·배치배선·사인오프 결과 ([안내](mychip/README.md)) |
| `.github/` | CI: `MyChip team check`(공통 계약으로 이 칩 검사, [검사기 안내](.github/mychip/README.md)) |
| `README.md` · `.gitignore` 등 | 저장소 안내와 Git 설정 |

다섯 팀 저장소의 맨 위는 같은 모양입니다. 이 표에 없는 것이 맨 위에 생기면 `MyChip team check`가 ⚠️로 보고합니다 (규칙: [.github/mychip/contract/flow.toml](.github/mychip/contract/flow.toml)). 새 폴더·파일은 `src/` 아래에 둡니다. 다른 팀 칩과의 교차 검사는 비공개 `circuit-integration`의 nightly가 합니다.

## 자세한 설명

[src/README.md](src/README.md) (구조 통일 전 저장소 안내)
