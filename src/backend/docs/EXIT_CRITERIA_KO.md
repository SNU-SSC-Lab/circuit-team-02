# 검토용 종료 조건 — 공식 DRC/LVS/PEX 직전

## 1. 기준선
현재 GitHub main, 사용자가 완료했다고 한 검증의 커밋, 실제 실행한 소스 해시를 연결한다. ZIP의 커밋 힌트와 현재 main은 다른 개념이다. 이전 계약과 같은 RTL이라면 새 reset 계약 승인 또는 수정 커밋/실행 증거를 확인한다. 승인 근거가 없으면 RTL은 임의 수정하지 않고 `FRONTEND_ACCEPTANCE_UNRESOLVED`로 남긴다. **PDK 준비와 탐색적 합성/배치배선은 병행 가능**하지만 결과를 검증된 제조 기준선이라고 내보내지 않는다.

## 2. 합성
- 공식 260820 ZIP 해시와 사용 Liberty/LEF/셀 이름을 기록한다.
- `t2_top`의 13개 논리 신호와 100ns 클록을 보존한다.
- unknown/blackbox/unmapped `$...` 셀, 예상하지 않은 latch/tristate를 없앤다.
- mux 이름이 아니라 Liberty function을 기준으로 연결한다. 표준셀 FILL의 기능모델 부재와 논리 블랙박스를 혼동하지 않는다.
- `read_liberty`로 만든 기능 모델을 사용할 경우 `LIBERTY_SEMANTICS_ONLY`라고 표시한다. 공식 .v의 FF 샘플링 차이와 핀 불일치는 별도 항목이다.
- 합성 전/후에 같은 정답·외부 핀 검증을 수행한다. 기존 TB 재실행만으로 과거 reset 미검사 구간까지 통과했다고 하지 않는다.
- generic 240셀 등 예전 수치는 NSPL mapped area가 아니다. 실제 셀 수·FF 수·Liberty area를 기록한다.

## 3. Floorplan / 전원 / 배치
- 실제 mapped area와 약 50% 초기 밀도, CTS·hold 수정 여유, 공식 패드 안쪽 영역을 기준으로 코어 크기를 정한다.
- core site 배수, 0.01um grid, 허용 metal stack을 지킨다. 예제 사각형을 곧바로 최종 다이로 쓰지 않는다.
- MET1 VDD/VSS rail, 상위 금속 stripe/via, well/substrate contact, filler·tap/endcap 필요 여부를 확인한다. 없는 셀을 다른 PDK에서 가져오지 않는다.
- LEF import 경고를 실제 원인별로 분류한다. 문법 어댑터가 필요하면 원본 보존, 원본/파생본 해시, 최소 diff, 물리 의미가 바뀌지 않았다는 검토를 남긴다. 제조 규칙을 지워 route를 성공시키지 않는다.
- placement legality, PG 미연결, 패드/코어 boundary pin의 방향·버스 순서를 확인한다.

## 4. CTS / 배선
- 공식 clock buffer로 clock tree를 만든다. clock root와 모든 FF sink 연결, skew·latency, 실제 FF 수를 기록한다.
- setup/hold 및 slew/cap/fanout는 **지원된 조건 + 엔지니어링 배선 추정**으로 평가한다. 누락된 RC를 0이나 다른 공정 값으로 대체하지 않는다.
- global route에 이어 detailed route까지 실행한다. congestion과 router 내부 위반/미배선을 보고한다. 공식 DRC=0으로 이름을 바꿔 쓰지 않는다.
- tie/filler/PG 연결과 detailed routing 후 netlist의 기능 일치를 재확인한다.
- `db_inventory.rpt`는 구조 근거일 뿐 실제 short/open을 모두 증명하지 못한다. 사용한 도구의 라우팅 완결 검사 및 실제 로그와 함께 판단한다.

## 5. CORE와 CHIP_TOP
`CORE_ROUTED_PRE_SIGNOFF_CANDIDATE`: 내부 연산 회로의 셀·전원망·클록·상세배선 DB와 대응 논리 netlist가 존재하고 재읽기/회귀가 확인된 범위.

`CHIP_TOP_PRE_SIGNOFF_CANDIDATE`: 위에 더해 공식 GPIO/MPW_PAD_28pin, 전원/접지/ESD/미사용 핀, 실제 패드-코어 배선과 패키지 핀표가 포함된 범위.

CORE만 완성하고 “이제 DRC/LVS만 하면 된다”고 쓰지 않는다. GPIO 라이브러리나 chip-top 연결 경로가 미완성이면 그 작업이 남았다고 기록한다. 파일 병합이나 외곽 박스만으로 전기적 연결을 주장하지 않는다. 공식 지원하는 연결·GDS merge 절차가 확보되면 이번 범위 안에서 chip-top까지 진행한다.

## 6. 내보내기
정확히 같은 실행의 netlist/SDC/ODB/DEF 및 필요 시 검토용 GDS를 private 위치에 보존한다. 새 OpenROAD 세션 또는 검증된 reader로 다시 열고 top/단위/계층/인스턴스 수/레이어를 대조한다. 이 재읽기는 DRC/LVS가 아니다.

GitHub에는 기존 mychip 위치에 `.v`, `.sdc`, 작은 `.rpt/.md/.txt/.sha256`만 보낸다. 보고서에는 core/chip 범위, source SHA, PDK/tool SHA, 실행 명령, 제약, 모델·RC 가정, 알려진 미해결 항목, 수행하지 않은 검사를 명시한다.

최종 별도 검토자의 확인 전 상태는 `REVIEW_READY` 또는 해당 프로토콜의 대응 상태다. 이번 사용자 범위가 공식 DRC/LVS/PEX 전이므로 `3-signoff` 파일, PEX SPEF/SDF, 제조 제출 완료 표시를 만들지 않는다.
