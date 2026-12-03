# Team 2 — 공정 검증 입력 준비 보조도구

이 디렉터리는 기존 코어/전체칩 구현을 다시 만드는 흐름이 아니다. 반환된 선택 후보의 검증 판정 누락을 보완하고, 후속 DRC/LVS/PEX 담당자가 읽을 **기준 회로·포트 계약·입력 파일**을 준비하기 위한 추가 도구다. 원본 RTL·TB·Makefile·기존 backend는 수정하지 않는다. Python 3.12, 표준 라이브러리를 사용한다.

## 완료의 세 가지 의미를 분리한다

1. `IMPLEMENTATION_CANDIDATE`: 배치·배선·패드 포함 실제 설계가 존재한다.
2. `INPUT_PACKAGE_READY` 또는 `INPUT_PACKAGE_BLOCKED`: 동일 버전의 GDS, 올바른 기준 source, include/model/port 대응, 인수 설명서가 준비되었는가. 담당자가 원래 수행해야 할 DRC/LVS/PEX의 PASS는 이 단계에 요구하지 않는다.
3. `MANUFACTURING_APPROVED`: 이번 범위가 아니다. 지금 생성하거나 선언하지 않는다.

원래의 `NEEDS_REPAIR_OR_REVIEW` 이력은 지우지 않는다. 수정해야 하는 실제 결함, 자료/도구 부족, 공정 소유자·본딩 담당자의 승인 대기를 별도 항목으로 보고한다. 외부 승인이 기다려져도 독립 작업은 끝낸다.

## 실행 도구

**WSL Ubuntu Bash — 자체시험**

```bash
python3 -B -m unittest discover -s src/backend/closure/readiness/tests -v
```

### chip_report_gate.py

기존 `check_chip.py`의 JSON을 **패키지 단독과 assembled 전체칩 양쪽**에서 읽는다. 단선/단락/단자 모호성/비아 landing, 격자, 두 교차층 간격, 원본 형상 대조의 master 목록, negative control, interface ownership을 빠짐없이 반영한다. GDS 해시가 다르면 거부한다.

필수 인수: `--report --interface --gds --contract --out`. contract schema는 `t2-chip-report-contract-1`, `top`, `expected_masters`다. master 목록은 보고서 자체의 keys를 복사해서 만들어내지 말고, 실제 구성·원본 목록에서 독립적으로 정한다. 입력 contract와 결과는 비공개 실행 폴더에 둔다.

반환 0=`REPORTED_GEOMETRY_CLEAR`, 1=보고된 구현 결함, 2=입력/보고서 불완전. 0은 기록된 일부 기하 검사를 통과했다는 뜻이며 공식 DRC/LVS, label의 실제 연결, 모델·보드·제작 승인이 아니다. 이 gate로 원래 checker의 검출 범위 자체가 넓어지는 것은 아니다. 실제 재검사와 같은 GDS의 hash binding을 함께 유지한다.

### gds_port_inventory.py

`--gds --top --out [--net-contract]`. GDS의 실제 TEXT와 참조 계층을 읽어 **최상위 직접 label과 leaf cell label을 분리**한다. net contract는 `schema=t2-electrical-port-contract-1`, `electrical_nets=[...]`이다. 요구 이름이 있으면 이름 존재만 판단한다. 해당 label이 올바른 금속에 붙었는지, tool이 accepted port map을 사용하는지는 별도 확인한다. label 부재만으로 모든 LVS 도구에서 무조건 FAIL이라고 선언하지 않는다.

입력 buffer 바깥의 `BOND_CLK`와 안쪽 `CLK`는 서로 다른 물리 net이다. 같은 논리 의미라는 이유로 같은 net으로 단락하거나 global alias로 합치지 않는다. 28개 물리 pad site와 고유 전기 net 수는 같지 않을 수 있다. 다이 좌표 기반 ID를 불변 기준으로 두고 SOP 번호는 본딩 승인 전까지 잠정 값으로 관리한다.

### source_preflight.py

`--root --entry --contract --out`. GDS가 아니라 **설계 의도에서 만든 CDL/SPICE 기준 회로**만 읽는다. 지원 구문은 코드 docstring에 한정한다. 전체 native netlister나 simulator parser의 대체품이 아니다. GPIO에서 지원하지 않는 primitive가 나오면 원문과 정확한 문법을 검토해 테스트와 함께 확장하거나 해당 native 도구로 확인하고 한계를 기록한다. 지워서 통과시키지 않는다.

contract schema `t2-source-contract-1`, `top`, **순서 있는** `ports`, `device_models`, `physical_only_empty_cells`가 필요하다. empty cell 허용은 공정에서 확인된 물리전용 셀의 명시적인 사유가 있을 때만 쓴다. GPIO/ESD를 빈 subckt나 이상 buffer로 허용하지 않는다.

반환 0=`STRUCTURAL_REFERENCE_CLEAR`는 문법·hierarchy·핀 수·모델 이름 참조를 검사했다는 뜻이다. 모델 수치, 회로 기능, mask 연결, LVS를 증명하지 않는다. 소스 이름의 대소문자는 SPICE 기준으로 취급하지만 원래 표기를 결과에 보존한다. include는 소스 root 안의 상대 경로만 허용하며 symlink·누락·중복·재귀·알 수 없는 구문을 거부한다.

## 실행/저장 안전

모든 출력은 새 파일로만 쓴다. 기존 원본, 실패 로그, 공급자 모델은 덮어쓰지 않는다. `python -O`에서도 핵심 검사를 건너뛰는 assert 기반 실행이 없다. 이 도구는 서버 접속·설치·Git push·공식 검사 프로그램 실행을 하지 않는다.

PDK·GDS·CDL·OA·생성 모델·좌표 기반 실제 보고서는 Git 밖에 보관한다. 공유 가능한 것은 이 일반 도구와 synthetic tests, PDK를 포함하지 않는 설명뿐이다.
