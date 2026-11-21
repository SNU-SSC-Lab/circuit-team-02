# NSPL 260820의 실제 연결 시 확인할 항목

검토 기준은 공식 ZIP SHA-256 `319377c5e77c568c4dd46414a51ea19746c5ec2a8112ead221d7efa76cbd2953`이다. 공개 ETRI 교육용 키트나 SKY130/Nangate 설정은 이 PDK를 대신하지 못한다.

로컬 inventory는 필요한 파일만 선별해 private 작업공간에 풀며 ZIP 원본을 변경하지 않는다. PDK 파일은 저장소 밖에 둔다. 저장소 문구에 “공개되어 있다”고 적혔다는 사실만으로 재배포 권한을 추정하지 않는다.

실제 확인된 범위:
- 디지털 Liberty와 std LEF는 38개 셀, Verilog는 34개 모듈이다. 차이 4개는 FILL 셀이다.
- 디지털 timing Liberty는 TT/5V/25°C이다. SS/FF timing이나 3.3V 동작을 임의로 보증하지 않는다.
- tech LEF는 MET1/2/3, core site, 제조 grid, via 규칙을 제공한다. wire R/C 수치는 없다.
- DFFPOSX1의 공식 Verilog는 하강 에지 저장 후 상승 에지 전달 형태이고, Liberty는 상승 에지 FF 의미다. 이전 환경 fixture를 통과시킨 사실이 이 차이의 해결 근거는 아니다.
- LATCHX1과 TBUF의 일부 핀 이름이 Liberty와 Verilog에서 다르다. 사용하지 않는 셀은 합성에 들어오지 않았는지 확인한다.
- MUX2X1은 이름만 보고 비반전 일반 mux로 바꾸지 않는다. 실제 function이 기준이다.
- MET3 track offset은 tech LEF와 ICC2 예제에 차이가 있다. 선택한 기준과 좌표를 보고한다.
- PROPERTYDEFINITIONS가 주석 처리된 tech LEF의 property, nonrouting layer를 포함한 via rule, stdcell PG rail의 box 밖 연장, VIA1 OBS를 실제 OpenDB parser/geometry와 대조한다. 이것들은 검토 항목이지 발견만으로 제조 결함이라고 판정한 것이 아니다.

## RC와 전압을 다루는 원칙

배치/CTS/배선 최적화에는 delay estimate가 필요할 수 있다. 공식 기술 스택/지원 예제에 근거한 단위 길이 R/C 또는 그 가정을 **추정**으로 사용할 수 있지만, PEX 실행/측정/코너 보증과 구분한다. ITF/TLU+의 존재를 OpenRCX 보정 완료로 바꾸어 말하지 않는다. 입력 transition·출력 load도 실제 core-pad/시험기 조건이 미확정이면 가정으로 명시한다.

공식 캘리브레이션/모델 문제는 sign-off 때 해결할 항목으로 인수인계한다. 이번 작업에서 sign-off 검사를 새로 실행해 해결하려 하지 않는다.

## 실행 경로

기본 후보는 기존 WSL Yosys+ABC와 격리 설치한 OpenROAD/OpenSTA 기반이다. 이미 팀에서 검증한 NSPL Genus/Innovus 경로가 실제 사용 가능하다면 그 경로를 활용할 수 있으나, 도구·라이선스·기술 연결을 확인하고 실제 사용 도구명을 보고한다. `mychip/README.md`의 Genus 예시를 따르려고 Yosys 결과를 Genus 결과라고 쓰면 안 된다. raw Synopsys 튜토리얼의 `check_lvs`/`write_parasitics`/`write_sdf`를 이번 범위에 그대로 실행하지 않는다.

Global-route 추정에는 MET1/2/3별 `set_layer_rc`도 필요하다. 평균 `set_wire_rc`만 지정하고 LEF에 없는 층별 RC가 채워졌다고 생각하지 않는다. via 저항 모델의 출처 또는 생략 한계를 `via_rc_note`에 남긴다. 모두 설계 중 추정이며 공식 PEX가 아니다.
