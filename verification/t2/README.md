# MyChip 2팀 RTL 검증

이 디렉터리는 팀 저장소의 현재 checkout에 있는 `rtl/t2_top.v`와 `rtl/t2_hamming_core.v`를 외부 핀에서 시험한다. 처음 사용하는 팀원은 [팀원 안내](../../docs/verification/t2/TEAM_GUIDE_KO.md)에서 reset 반례와 재시험 기준을 볼 수 있다.

## 실행

기존 Ubuntu WSL에서 저장소 루트로 이동한 뒤 다음 명령을 실행한다. Python 3.12.3, Icarus/vvp 12.0, Verilator 5.020, Yosys 0.33에서 확인했다. 각 실행에는 **아직 없는 출력 폴더**를 지정한다.

~~~bash
python3 -B verification/t2/verify.py --repo . --out ../t2-full --profile full --timing dispatch
~~~

맨 마지막 줄과 `../t2-full/RESULT.json`의 `exit_code`를 확인한다.

| 종료값 | 의미 | 먼저 볼 곳 |
|---|---|---|
| 0 | 선택한 범위의 필수 검사 통과 | suite, timing, stages, 실제 검사 수 |
| 1 | DUT 핀 계약 또는 선택한 구현 호환 조건 위반 | first_failure, stages.reset_pins, logs/reset/stdout.log |
| 2 | 검사 불완전, 도구·대상·로그·실행기 문제 | error 또는 INCOMPLETE 단계, 해당 stdout.log와 stderr.log |

원본 `99cb0f2c0c0b402a47d0637c9c4f7c381688ea9c`의 full 기대 결과는 종료값 **1**이다. 첫 reset 상승 에지 뒤 유효 출력 노출이 9사례였다. 수정본의 목표는 0사례, 165/165 복구와 정상 기능 회귀 유지다. 오류가 새로 나타나거나 검사가 덜 끝나면 같은 종료값만으로 같은 반례라고 판단하지 않는다.

~~~bash
python3 -B verification/t2/verify.py --repo . --out ../t2-qualification --suite qualification
python3 -B verification/t2/verify.py --repo . --out ../t2-spec --profile smoke --timing spec
python3 -B verification/t2/verify.py --repo . --out ../t2-pins --suite pins --profile smoke --timing spec
~~~

- `gate`가 기본이다. `full`은 원본 quick/full 및 독립 smoke/quick/full, 구조 검사, reset 매트릭스를 실행한다. `smoke`도 gate에서는 reset 165사례를 실행한다.
- `dispatch`는 현재 구현의 응답 11클록과 공백 없는 시작 간격 53클록을 추가로 검사한다. `spec`은 응답 상한 32클록과 외부 핀 계약을 사용한다. 11/53을 내장한 원본 TB는 이 모드에서는 미실행으로 표시한다.
- `pins`는 정상 기능·핀 타이밍의 선택 시험이다. reset 합격 여부는 `gate`의 결과에서 확인한다. `qualification`은 오류를 주입해 검증기를 시험한다.
- 특정 커밋을 요구하려면 `--expected-revision`에 전체 Git OID를 준다. 기본값은 Git HEAD와 네 입력 파일의 실제 바이트가 일치해야 한다. 커밋 전 수정안을 고의로 시험할 때만 `--working-tree`를 사용한다. 두 해시가 결과에 남는다. 원본 TB가 바뀌면 검사 수를 검토한 뒤 `--legacy-counts QUICK FULL`로 지정한다.
- 핀 판정은 내부 레지스터를 참조하지 않는다. 원본 두 RTL의 해시가 일치할 때만 별도 DISPATCH 진단 어댑터로 53개 상태 조합을 계측한다. 새 구현의 진단 어댑터가 없어도 165개 핀 시험은 실행한다.

## 증거와 과거 재현

`RESULT.json`에는 실제 Git OID, 소스의 저장소 상대경로·로컬 절대경로, Git blob과 SHA-256, 복사본 해시, 실행 전후 대조, 사용한 검사기 해시가 있다. `logs/<단계>/command.json`에는 명령·시간 제한·종료값과 두 로그의 해시가 있다. `artifacts/`에는 재현용 자극과 핀 표가 남는다. 로컬 원시 결과에는 장치 경로가 들어가므로 팀 공유에는 [경로를 제거한 요약](../../docs/verification/t2/baseline_summary.json)을 사용한다.

과거 증거의 재현에는 별도 `history.py`가 필요하다. 원본 반환 ZIP을 로컬에 두고 그 경로를 `--archive`, 새 디렉터리를 `--out`에 준다. 이 도구는 원본 ZIP 및 434개 payload를 검증한 뒤 당시 실행기를 그대로 실행한다. `HISTORICAL_MATCH`의 종료값 0은 옛 DUT의 실패까지 재현했다는 뜻이다. 수정된 checkout의 합격은 위의 `verify.py`로 판정한다.
