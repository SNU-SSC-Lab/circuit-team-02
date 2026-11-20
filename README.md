# circuit-team-02 · 해밍 거리 · 4후보 WTA

MyChip 2026 4차(0.5 µm CMOS) 회로팀. 안내서 팀 2: 해밍 거리와 4후보 승자 선택 (5바이트 → 1바이트). top `t2_top`.

## 폴더 구조

| 경로 | 내용 |
| --- | --- |
| `src/` | 설계 원본 전부: RTL(`rtl/`), testbench(`tb/`), `Makefile`, RTL 설명서(`README_RTL.md`) |
| `mychip/` | 합성·배치배선·사인오프 결과 ([안내](mychip/README.md)) |
| `.github/` | CI: `MyChip integration`(칩 간 연결 계약) |
| `README.md` · `.gitignore` 등 | 저장소 안내와 Git 설정 |

다섯 팀 저장소의 맨 위는 같은 모양입니다. 이 표에 없는 것이 맨 위에 생기면 `MyChip integration` 체크가 실패합니다 (규칙: [contract/flow.toml](https://github.com/SNU-SSC-Lab/circuit-integration/blob/main/contract/flow.toml)). 새 폴더·파일은 `src/` 아래에 둡니다.

## 자세한 설명

[src/README.md](src/README.md) (구조 통일 전 저장소 안내)
