# 2팀 — 공식 sign-off 직전의 구현을 닫기 위한 보강 도구

이 디렉터리는 기존 RTL/TB/Makefile을 바꾸지 않는다. 기존 후단 도구 위에 **원인 분석, 제한된 기하 검사, 근거 결속, 보수적인 기술 뷰 비교**를 추가한다. 여기서 PASS는 제조 승인이나 공식 DRC/LVS/PEX 통과가 아니다.

## 이번에 바로잡는 판단

2026-11-21 반환 DB는 배치·CTS·상세배선을 실행한 **수정 대상 코어**다. 184개 라우터 marker와 패드 통합 누락이 있어 전체 chip-top을 공식 검증에 넘길 완료 상태가 아니다.

**VIA1 OBS가 CONT 도형과 같은 좌표라는 관측만으로 OBS를 CONT로 옮기면 안 된다.** 공식 NSPL Design Rule v1.1 p24 9.VIA1.S는 VIA1–CONT 간격을 요구하며 적층을 금지한다. p26 11.VIA2.S도 VIA2–VIA1 적층을 금지한다. LEF의 OBS는 제조 도형과 동일해야 하는 레이어 표시가 아니라 라우터의 금지 영역이다. 원래 `LAYER VIA1 SPACING 0.6`은 CONT 위의 via를 피하게 하는 추상화일 수 있다. 이 의미가 확인되기 전에는 보호를 삭제하지 않는다.

반환 GDS를 두 가지 독립 구현(Shapely polygon distance / 정수 직사각형 거리)으로 읽었다. VIA1–CONT 3쌍이 0.2 µm까지 접근하고, VIA2–VIA1 284쌍이 0.6 µm 미만이며 이 중 281쌍은 직접 겹친다. pair 수는 라우터 marker 수와 다른 단위이므로 184에 더하지 않는다. 이는 해당 두 규칙의 제한된 기하 대조 결과일 뿐 공식 DRC가 아니다.

## 도구 구성

| 파일 | 역할 | 제한 |
|---|---|---|
| `audit_return.py` | 반환된 코어 DB의 marker/두 cut 규칙을 한 번에 대조 | 새 P&R를 실행하지 않음 |
| `triage.py` | 모든 marker를 계층·종류·넷·cell master로 집계 | raw 중복 보존, final router 수치와 일치해야 함 |
| `gds_cuts.py` | 외부 의존성 없는 엄격한 GDS cut exporter | 직사각형·직교 SREF만. AREF 등은 실패로 중지 |
| `export_cuts_klayout.py` | 복잡한 계층을 위한 KLayout 대안 | GPT 환경에서 EDA 실행 미검증. 로컬 교차 검증 필수 |
| `cutcheck.py` | 모든 hierarchy의 CONT/VIA1/VIA2 간격·겹침 | same-net/PG도 검사. 다른 제조 규칙을 검사하지 않음 |
| `lef_overlay.py` | 기존 규칙을 줄이지 않고 두 cross-cut spacing을 추가하는 비공개 실험 뷰 | 셀 OBS/GDS는 변경하지 않음. 파서·라우터 canary 검증 전 사용 승인 아님 |
| `gate.py` | 선택된 같은 DB·GDS·소스·도구 해시에 검증을 결속 | 자체 신고만으로 물리를 증명하는 도구 아님. 원시 근거를 별도 검토 |
| `tests/test_closure.py` | helper 양성·음성·경계 시험 | 실칩/RTL/배치배선 검증을 대체하지 않음 |

## 실행 예: WSL Ubuntu Bash

기존 저장소에서 아래 명령으로 helper 자체를 먼저 검사한다. 새 패키지 설치는 필요 없다.

```bash
python3 -m unittest discover -s src/backend/closure/tests -v
python3 src/backend/closure/audit_return.py \
  --physical /PRIVATE/UNPACKED_CORE \
  --expected-marker-count 184 --top t2_top \
  --out /PRIVATE/NEW_AUDIT_DIR
```

두 번째 명령의 2026-11-21 기준 기대 결과는 `PHYSICAL_REPAIR_REQUIRED`, **종료값 1**이다. 이를 설치 오류나 통과로 오해하지 않는다. `PRIVATE` 경로는 Codex가 실제 로컬 위치로 채운다. 새 코어에 184를 그대로 적용하지 말고 그 실행의 최종 router count를 사용한다.

## 허용되는 conservative overlay

먼저 이전 `router_lef.py`의 POLY 순서 호환성 변환을 검토한다. 그 변환은 원본 byte와 다른 기술 뷰다. 이후 `lef_overlay.py`는 technology LEF 사본에 필요한 spacing 두 줄만 추가한다. 입력 해시와 cell LEF 불변 해시를 모두 요구하고, 이미 cross-cut 규칙이 있으면 조용히 중복·override하지 않는다. Git worktree 안의 출력도 거부한다.

`read_lef` 성공과 규칙 집행은 별개다. 위반/합법 via fixture, same-net/PG fixture로 pinned OpenROAD에서 실제 집행을 검증한다. 그 뒤에도 최종 GDS의 `cutcheck.py`를 계속 실행한다. `STACK` 키워드는 같은 net의 정렬된 적층을 허용하므로 이번 금지 규칙에 넣지 않는다.

## 최종 판정과 의미

`gate.py`의 candidate 구조는 `docs/CANDIDATE_SCHEMA_KO.md`를 따른다. core와 chip-top을 따로 평가한다. 부족한 근거는 `INCOMPLETE_EVIDENCE`, 위반·미결은 `NEEDS_REPAIR_OR_REVIEW`다. 빈 보고서만으로 0건을 선언하지 않는다. `dbWire` 존재를 all-signal 물리 연결의 증명으로 쓰지 않는다. 실제 최종 shape graph의 도달성 검사와 고의 단선 검출 대조가 필요하다.

공식 DRC/LVS/PEX·추출 후 STA·제작 제출은 계속 제외한다. 공식 검사 없는 **engineering precheck**를 독립 sign-off로 바꾸지 않는다. 생성된 PDK 사본·실제 GDS/DEF/ODB·원문 로그는 private 경로에 둔다.
