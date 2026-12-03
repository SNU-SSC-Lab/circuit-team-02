# 기술 근거 (2026-11-22 조회)

공정별 수치와 승인 범위는 사용자에게 제공된 원본 PDK가 우선한다. 이 문서는 PDK 배포본/전체 rule deck을 포함하지 않는다.

- NSPL 공식 260820 번들: Design Rule / Electrical Target v1.1, p24 9.VIA1.S, p26 11.VIA2.S; 표준셀 LEF의 VIA1 OBS/SPACING; GPIO 안내서 2~4쪽; 원본 CDL/Liberty/Verilog. ZIP SHA-256은 개인 검토 자료에 결속.
- LEF/DEF 5.8 Language Reference, Cadence: https://coriolis.lip6.fr/doc/lefdef/lefdefref/LEFSyntax.html — CUT SPACING/LAYER/STACK 및 Macro Obstruction. 이 공개 문서의 STACK는 같은 net 정렬 적층 예외이며 이번 NSPL 금지와 다르다.
- 실제 사용 build의 OpenROAD DRT 문서: https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD/7304ba78ad/src/drt/README.md — pin_access, via_access_layer, via-in-pin, targeted debugging. 최신 웹 기본값을 기존 build에 추정 적용하지 않는다.
- 같은 build의 배치 검사: https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD/7304ba78ad/src/dpl/src/CheckPlacement.cpp — blocked-layer 검사와 DPL-0033. 요약 metric만으로 모든 검사 통과를 판단하지 않는다.
- OpenROAD 배치 obstruction 검사: https://raw.githubusercontent.com/The-OpenROAD-Project/OpenROAD/7304ba78ad/src/dpl/src/PlacementDRC.cpp
- KLayout layout API: https://www.klayout.org/downloads/master/doc-qt5/code/class_Layout.html — 실제 설치 0.28.16에서 사용 API를 조회·시험하고 version을 기록한다.
- KLayout LEF/DEF import: https://www.klayout.org/downloads/master/doc-qt4/about/lef_def_import.html — 추상 OBS/핀 layer를 제조 금속으로 잘못 합치지 않는다.

원시 PDK, 생성한 기술 뷰, 물리 DB, node별 CDL, 내부 경로는 공개 웹/이슈로 보내지 않는다. upstream 문의에는 비밀정보 없는 최소 재현기를 별도로 만든다.
