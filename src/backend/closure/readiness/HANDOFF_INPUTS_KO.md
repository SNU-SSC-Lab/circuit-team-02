# 후속 검사 담당자에게 넘길 입력 계약

원본 RTL부터 재작성하지 않는다. 검증된 코어 배선은 보존하고, 아래 입력 연결을 완성한다. 실제 LVS/DRC/PEX를 실행하는 것은 별도 업무다.

| 입력 | 확인할 연결 |
|---|---|
| layout | 선택된 전체칩 GDS, top 이름, layer map, DBU/grid, 전체 hierarchy, pad 좌표/stack 설명 |
| reference source | 실제 GPIO/ESD/전원·well/bulk를 포함한 기준 CDL/SPICE 또는 담당 tool의 승인 형식. GDS에서 추출한 source를 골든으로 재사용하지 않는다. |
| cell library | 표준셀 CDL + 공식 GPIO native schematic에서 정당하게 export한 source. 모든 X instance의 이름·ordered pin·include를 대조한다. |
| electrical ports | 다이 pad site → 외부 전기 net → GPIO PAD/A/Y → 코어 포트 → source 노드 → GDS label/승인 mapping |
| shared supplies | 두 VDD pad, 두 VSS pad, VSS에 연결한 passive land 11개의 실제 동일 net 관계. 외부 NC는 칩 내부 floating을 의미하지 않는다. |
| model issues | 공식 Verilog/Liberty 불일치의 시험 자료, 원본 소자모델 지원 범위, 책임자에게 요청할 정확한 확인 |
| timing | 코어 RC 추정과 GPIO/board 입력 가정을 분리. clock와 data pad 지연, load/slew/cap/fanout의 적용 범위를 명시. 미제공 corner를 만들어내지 않는다. |
| reproducibility | 최종 파일 hash, source commit, tool/PDK 버전, 실제 command/stdout/stderr/rc/timeout, 재복원 검사 |

## 이름과 계층의 함정

- HDL의 이름 붙인 port 연결은 CDL의 순서 있는 X 호출과 다르다. 공급자의 `.SUBCKT` 서명을 기준으로 변환한다.
- 이상 GPIO/`tran`을 포함한 패키지 기능 wrapper는 기능 시험용이다. 이것만으로 transistor-level LVS reference가 완성되지 않는다.
- `PAD`, `VDD`, `VSS`라는 leaf label이 있다는 사실과 최상위 source 포트가 대응한다는 사실은 다르다.
- label을 새로 넣을 때는 **TEXT만 변경한 후보**로 만들고 모든 비문자 마스크를 원본과 대조한다. 같은 이름을 여러 net에 잘못 붙이는 방식으로 미연결을 숨기지 않는다.
- 본딩 승인 전에는 물리 위치를 고정 ID로 쓰고 `provisional_sop_pin`은 잠정 열로 남긴다. 기존 GPIO 보호·전원·substrate 설계를 줄이거나 제거하지 않는다.

## 종료 시점

기준 source/포트 대응이 완결됐으면 같은 input set을 sealed candidate로 넘긴다. native export·공급자 답변이 없으면 정확히 어느 cell/port/model가 부족한지 하나의 request로 묶고, 나머지 source·mapping·보드 가정·재현 bundle은 완성한다. 승인을 기다린다는 이유로 코드를 수리한 것처럼 기록하거나 프로젝트를 영구 대기 상태로 끝내지 않는다.
