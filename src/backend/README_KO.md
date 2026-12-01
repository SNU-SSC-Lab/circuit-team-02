# 2팀 코어 합성 및 배치·배선 재현

**최신 전체 칩 RC1h 검토는 [RC1H_REVIEW_KO.md](docs/RC1H_REVIEW_KO.md)에서 시작해 주세요.** 아래 절차와 수치는 초기 후단 실행 기록입니다. 최신 후보의 수리 근거, 비공개 자료 식별, 엄격 LVS 미결 항목은 새 검토 문서에 있습니다.

이 브랜치의 실험 대상은 PR #3의 `03f74256e895feb84f38b55d699bbfbaa0aced3b`다. PR의 기준 브랜치에는 2단 reset RTL이 남아 있어 재현할 때 수정 RTL 체크아웃을 별도로 지정한다. 실행 수치와 적용 한계는 `docs/RUN_20261121_KO.md`에서 확인할 수 있다.

## 재현

WSL에서 팀 저장소의 이 브랜치와 PR #3의 고정 커밋을 각각 준비한다. `DUT`는 PR #3 체크아웃, `PDK_ZIP`은 공식 NSPL 배포본, `WORK`는 저장소 밖의 새 ASCII 경로다. 핀 검사에는 PR #2의 독립 검증 디렉터리를 사용한다.

```bash
B=src/backend
OID=03f74256e895feb84f38b55d699bbfbaa0aced3b
python3 -B -m unittest discover -s "$B/tests" -v
python3 -B "$B/tools/backend.py" prepare --repo "$DUT" --expected-oid "$OID" --pdk-zip "$PDK_ZIP" --work "$WORK"
python3 -B "$B/tools/backend.py" synth --work "$WORK"
```

`SYNTH`에 방금 출력된 합성 디렉터리를 지정한다. 다음 두 검사는 다른 셀 모델을 사용하며 판정과 로그를 각각 남긴다.

```bash
python3 -B "$B/tools/backend.py" regress --work "$WORK" --netlist "$SYNTH/t2_top.v" --model liberty --quick --expected 16631
python3 -B "$B/tools/backend.py" regress --work "$WORK" --netlist "$SYNTH/t2_top.v" --model official --quick --expected 16631
python3 -B "$B/tools/pin_regression.py" --suite "$PIN_SUITE" --model "$CELL_MODEL" --netlist "$SYNTH/t2_top.v" --profile full --out "$NEW_PIN_RESULTS"
```

`OPENROAD`와 `ROUTER`는 실행 보고서의 두 빌드에 해당한다. 배치·배선은 팀이 합의한 100 ns 클록을 사용한다. 입력 50 ns와 출력 20 ns, 출력 부하 0.5 pF는 중앙 통합 저장소의 코어 가정이다. 배선층 RC는 공식 ITF의 도체·절연체 수치에서 계산한 설계 중 추정이다.

```bash
python3 -B "$B/tools/backend.py" pnr --work "$WORK" --netlist "$SYNTH/t2_top.v" --profile "$B/config/core_probe.json" --openroad "$OPENROAD" --router "$ROUTER" --router-iterations 24 --stop route
```

PDK, 파생 셀 모델, ODB, DEF, 넷리스트, 상세 로그는 팀이 권한을 가진 비공개 작업공간에 보관한다. 이 브랜치에서는 `src/backend/`의 코드·문서와 작은 실행 요약만 공유한다. 독립 검토는 사용한 RTL 커밋, 셀 모델, 라우터 보고서와 패드 연결을 각각 확인한다.

재읽기에는 절대 경로를 사용한다. `BACKEND`는 이 디렉터리, `ATTEMPT`는 선택한 배선 시도, `REOPEN`은 새 빈 디렉터리다. 경고가 있으면 두 전원망 검사까지 기록한 뒤 종료한다.

```bash
mkdir "$REOPEN"
(cd "$REOPEN" && T2_DB="$ATTEMPT/route.odb" T2_INVENTORY="$BACKEND/tcl/db_inventory.tcl" T2_LIBERTY="$WORK/private/pdk/library.lib" T2_SDC="$ATTEMPT/t2_top.sdc" "$ROUTER" -exit "$BACKEND/tcl/reopen.tcl")
python3 -B "$BACKEND/tools/route_quality.py" --attempt "$ATTEMPT" --reopen "$REOPEN"
```

`route_quality.py`는 내부 검사 충족 0, 물리 결함 관측 1, 증거 부족 2로 종료한다. 결과의 범위는 코어의 구현 중 검사다.
