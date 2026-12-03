# 동일한 전체 칩 입력을 재검사하는 순서

전체 칩 기하 판정은 패키지 전용과 코어를 합친 두 연결 그래프를 모두 확인한다. `geometry_contract.py`는 배치·pad 구성과 원본 입력에서 필요한 master, 위치, 단자 계약을 만든다. `compare_masks_native.py`는 원본과 결과에 있는 레이어의 합집합 및 인스턴스 변환을 비교한다. `chip_geometry_evidence.py`는 각 단자의 이름·위치·금속·구성요소와 실제 고의오류 GDS까지 다시 대조한다. 명령행 인수는 각 프로그램의 도움말과 비공개 실행 기록을 참조한다.

```sh
python3 -B -m unittest discover -s src/backend/closure/readiness/tests -v
python3 -O -B -m unittest discover -s src/backend/closure/readiness/tests -v
```

기준 회로는 공식 CDL의 단자 순서와 실제 gate netlist를 대조한다. 원본 GPIO의 단자와 CDF가 래퍼와 다를 수 있어 native source와 모든 하위 include를 확인해야 한다. TEXT를 추가한 후보는 원 GDS 보존, 전체 비문자 요소 비교, 실제 패드의 금속 도달성을 확인한 뒤 고유한 해시로 인계한다. 입력 상태는 형상 점검, source/include 완전성, 공급자·본딩 승인으로 나누어 기록한다. 각 결과의 원문과 실제 DB 및 포트표는 해당 팀의 비공개 인수 자료에서 관리한다.
