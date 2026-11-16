# MyChip 2팀 — 직렬 해밍 거리 4후보 최소비용 선택 코어 (RTL)

## 파일
| 파일 | 내용 |
|---|---|
| `rtl/t2_hamming_core.v` | 계산 회로: L XOR R → 직렬 popcount(8클록) → 최솟값·tie 갱신 |
| `rtl/t2_top.v` | 최상위: 외부 핀 13개, nibble 입출력, READY/VALID, reset 동기화 |
| `tb/tb_t2_top.v` | 자동 채점 testbench (가짜 호스트 + 정답 모델 + 프로토콜 모니터) |
| `Makefile` | 실행 명령 모음 |

## 실행 (WSL2 Ubuntu 24.04)
```
make lint    # Verilator 정적 검사, 경고 0이어야 함
make quick   # 빠른 시뮬레이션 (약 3초)
make sim     # 전체 시뮬레이션, L/R 65,536쌍 포함 (약 30초)
make wave    # 파형 저장 후 GTKWave
make synth   # Yosys 일반 게이트 합성 / make synth LIB=<NSPL liberty> 로 실제 셀 매핑
make clean   # build/ 삭제
```

## 기준 결과 (Icarus 12.0 / Verilator 5.020 / Yosys 0.33)
- 작업 시작 간격 53클록, 마지막 입력 → 첫 출력 11클록 (계약 ≤32)
- 경계 12종(학습 가이드 12쪽 예제 포함) · 비용 조합 6,561 · L/R 65,536쌍 · 무작위 10,000(입력 공백 30%) · reset 56지점
  → `make sim` 82,167개 결과 PASS / `make quick` 16,631개 PASS
- lint 경고 0, 일반 게이트 합성 약 240셀 (플립플롭 67개)

## 팀 확인 필요
- 지연: 계획서 4장의 DISPATCH 안(53클록)으로 구현. 교수님 원안은 48클록
- reset 2단 동기화기 추가: RST_N=0 직후 2클록 동안의 출력은 호스트가 무시
