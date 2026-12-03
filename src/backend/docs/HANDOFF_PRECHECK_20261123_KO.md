# MyChip 2팀 후단 검토 인수서

**공식 검사 전 자료 인계는 `DATA_HANDOFF_READY`이며, 공식 검사 환경은 `RUNTIME_PENDING`입니다.** 팀 검토 대상은 합성·전원망·셀 배치·CTS·상세배선을 마친 코어와 GPIO를 포함한 전체 칩 `v_match4_top`입니다. 공식 DRC·LVS·PEX, 추출 후 sign-off STA와 제작 제출은 모두 `NOT_EXECUTED`입니다.

## 먼저 확인할 RTL

물리 설계에 쓴 RTL은 [DUT 커밋 03f74256e895](https://github.com/SNU-SSC-Lab/circuit-team-02/commit/03f74256e895feb84f38b55d699bbfbaa0aced3b)입니다. 문서를 추가하기 직전인 2026-11-23에 기존 [PR #7](https://github.com/SNU-SSC-Lab/circuit-team-02/pull/7)의 head [8480800cc758](https://github.com/SNU-SSC-Lab/circuit-team-02/commit/8480800cc758b8cc02618e30466c0111565904c3)와 main [bf0bab72a0e3](https://github.com/SNU-SSC-Lab/circuit-team-02/commit/bf0bab72a0e369a593a1b8331ca7a50e73bd4fed)을 조회했습니다.

| RTL 파일 | 물리 DUT | PR #7·main |
|---|---|---|
| `t2_hamming_core.v` | 세 버전의 바이트와 Git blob이 일치합니다. | 동일 |
| `t2_top.v` | `RST_N=0`인 첫 클록 상승 에지에서 동기 초기화합니다. | 두 브랜치 파일이 바이트 단위로 같습니다. `RST_N`을 두 플립플롭에 통과시킨 뒤 내부 reset에 사용합니다. |

물리 DUT의 `rtl/`과 PR·main의 `src/rtl/`에 있는 설계 원본 두 파일을 각각 읽고 비교했습니다. 물리 DUT의 두 해시는 실제 후단 실행에 봉인된 RTL과도 일치합니다. PR의 통합 CI는 해당 PR의 head 코드를 시험합니다. 파일별 전체 커밋·blob·SHA-256은 [산출물 색인](./PRECHECK_ARTIFACT_INDEX_20261123.json)에 있습니다.

## 받을 자료와 검토 순서

| 자료 | 받을 곳 | 대조할 내용 |
|---|---|---|
| 후단 코드·검토 문서 | 이 PR의 `src/backend/` | 이번 문서 두 파일과 이전 후단 코드 변경 내역 |
| 전체 칩 GDS와 기준 회로 | 승인된 팀 전용 경로로 전달할 native ZIP | `selected/ports/selected/chip_top_ports.gds`와 `integration/reference/chip.entry.cdl`의 top 및 해시 |
| 인수 설정과 준비 도구 | 비공개 closeout delta의 `HANDOFF_KO.md`, `cadence/*/FORM_FIELDS.json` | 단계별 입력, 포트표, GUI 필드, 규칙 버전, 실제 실행 전제조건 |

**비공개 자료는 `PRIVATE_DELIVERY_PENDING`입니다.** 확인된 팀 수신 위치와 수신 영수증이 필요합니다. native ZIP과 closeout delta의 파일명·해시는 색인에 있습니다. 검토자는 사용 권한이 있는 자체 공식 PDK를 사용합니다. 도면·회로·물리 DB·공정 덱은 승인된 비공개 경로에서만 열람합니다.

1. **회로와 단자**  ·  기준 회로의 서브회로 42개 중 28개가 top에서 도달 가능합니다. 코어는 399셀입니다. 실제 GPIO는 PIC 7개, POB4 6개, PVDD 2개, PVSS 2개이며 17개 인스턴스에서 단자·망 대응 60개를 확인했습니다. 전원·벌크 연결과 15개 top 포트를 대조해 주세요.
2. **다이와 보드**  ·  GDS의 PADTXT 47/0 라벨 28개를 다이 위치별 포트표와 대조했습니다. **DNC 11개는 내부 VSS이며 보드에서 연결·구동하면 안 됩니다.** 본딩 방향·핀 1·최종 SOP 번호와 보드 부하는 패키지·보드 담당 확인 사항입니다.
3. **검사 입력**  ·  인수 순서는 Assura DRC → Assura LVS → 같은 LVS 실행 디렉터리·실행 이름을 사용하는 Quantus PEX입니다. 선택한 구성요소는 Assura 04.16-s813과 Quantus 21.22-p045입니다. 제공 JSON은 입력할 GUI 필드를 정리한 표입니다. 실제 RSF/CCL, LVS 연결 DB, DSPF는 첫 공식 실행에서 생성·보존할 산출물입니다.
4. **PEX·모델 범위**  ·  첫 후보는 `rcx_typical`, 25 °C, 신호망 RC, Decoupled, 기준 VSS, Transistor DSPF입니다. 원본 템플릿의 C Only에서 RC로 선택하는 항목을 최초 실행 때 확인해 주세요. 전원망 RC·IR 및 신호 간 명시적 CC·누화 판정은 별도 범위입니다. DFF 모델과 ESD/well도 담당 검토가 남아 있습니다.

피드백에는 파일·커밋 또는 해시, 위치, 기대한 결과와 관측한 결과를 함께 적어 주세요. RTL·핀 계약은 이 PR에서 논의할 수 있습니다. 공정 자료가 포함된 상세 증거는 승인된 팀 전용 위치에서 검토합니다.
