# 작은 재현 회로로 공정 규칙과 pin access를 확인한다

## 순서
1. 동일한 pinned tool, 원본 셀 LEF, 원본 GDS로 MUX2X1/DFFPOSX1/XOR2X1의 물리 pin과 OBS를 비교한다. 핀 배치 방향·각 orientation·좌표 원점을 포함한다.
2. 원래 VIA1 OBS가 CONT 위에 있는 것과 `SPACING 0.6`을 한꺼번에 본다. 보호 제약을 삭제한 비교는 baseline이 아니다.
3. 기술 LEF의 교차 cut spacing 집행을 positive/negative geometry fixture로 확인한다. `SPACING ... LAYER ...`는 tool/parser 버전마다 실제 동작을 검증한다. same-net 및 PG의 적층도 금지돼야 한다.
4. 고정 2~3셀 회로를 양방향으로 배치하고 가능한 pin approach를 기록한다. via-in-pin과 인접 내부 금속·CONT 이격을 동시에 만족하는 합법 escape를 찾는다.
5. 작은 회로를 통과한 설정으로 코어를 다시 배치/배선한다. via 규칙이나 PDN을 바꾼 상태에서 옛 guide/route 결과를 최종 결과로 재사용하지 않는다.

## 최소 음성 대조

| 사례 | 기대 |
|---|---|
| VIA1–CONT 직접 겹침, 같은 net | 검출 |
| VIA1–CONT 0.2 µm | 검출 |
| VIA1–CONT 0.6 µm | 해당 간격 규칙에는 통과 |
| VIA2–VIA1 직접 겹침, 같은 net/PG 각각 | 검출 |
| VIA2–VIA1 0.599 µm | 검출 |
| VIA2–VIA1 0.6 µm | 해당 간격 규칙에는 통과 |
| pin enclosure 밖으로 via landing 확장 | 해당 규칙 검출 |
| 다른 signal을 MUX Y 금속 위로 통과시킨 작은 회로 | short 검출 |
| 한 signal의 마지막 segment를 삭제한 private DB | 실제 pin 도달성 검사 실패 |
| 변환되지 않은 report를 새 DB에 붙임 | snapshot gate 실패 |
| via cut layer가 빈 GDS | 불완전으로 거절, 0건 PASS 금지 |

`-via_access_layer CONT`는 MET1 planar 접근을 가능하게 하는 선택이지 manufacturability 증명이 아니다. 반대로 무조건 MET1 via-only로 하면 CONT가 빽빽한 셀에서 합법 접근점이 없어질 수 있다. 결과를 보고 pin escape·배치 여유·허용 금속 경로를 선택한다. 물리 master를 멋대로 편집하지 않는다.

고정 장애물/PG와 routing marker를 나누고, 부족한 global capacity와 local pin 접근 문제를 구분한다. 글로벌 overflow 0이어도 local short가 남을 수 있다. 동일한 무효 가설을 반복하지 말고 원시 marker 좌표와 작은 재현을 다음 선택의 근거로 쓴다.
