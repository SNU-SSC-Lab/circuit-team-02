# 선택 DB와 검사 결과를 묶는 candidate 계약

Codex가 실제 실행 결과로 작성한다. 예시 숫자·가상 PASS를 채우지 않는다.

`gate.py --root <private_bundle> --candidate <candidate.json> --out <new_result.json>`는 파일 해시, 검사 binding, 원시 router count/marker, GDS의 두 cut 규칙 결과를 확인한다. **GDS 전체의 제조 적합성을 증명하는 도구가 아니다.** 기타 검사는 해당 실행기·원시 보고서와 독립 검토로 뒷받침한다.

최상위 키:
- `schema`: `t2-pre-signoff-closure-1`
- `level`: `CORE` 또는 `CHIP_TOP`
- `artifacts`: 아래 파일을 이름별 `{path: 상대경로, sha256: 실제해시}`로 등록. private bundle 내부 파일만. symlink·상위탈출·누락·바이트 변경 거절.
- `snapshot_id`: `gate.snapshot(artifacts)`로 계산. design 11개 항목의 해시만 사용하여 검사 보고서와 순환 참조를 피한다.
- `executed_excluded_stages`: `official_drc,lvs,pex,extracted_signoff_sta,submission` 각각 실제로 실행하지 않았으면 `false`. 누락/true는 이번 경계 위반이다.
- `raw_cells_preserved`, `raw_gds_cells_preserved`: 실제 hash/geometry 대조 결과. `true`로 쓰려면 원시 근거가 있어야 함.
- `obstruction_reclassification`: 반드시 `false`. CONT-only 비교본은 production 후보로 채택하지 않는다.
- `checks`: 아래 모든 검사를 `{status, snapshot_id, evidence_artifacts}`로 등록. status는 PASS/FAIL/NOT_EXECUTED/UNVERIFIED. artifact 참조가 없거나 다른 snapshot이면 거절.
- `cell_model_resolution`: `{status: QUALIFIED_FOR_IMPLEMENTATION|UNRESOLVED, evidence_artifacts: [...]}`. official 행동 모델의 실패를 지워 QUALIFIED를 만들지 말고 qualification 방법/범위를 보고서에 명시한다. 공급자 승인을 뜻하지 않는다.
- chip-top이면 `pinmap_status`: `TEAM_RATIFIED` 또는 `PROVISIONAL`. 잠정 핀맵으로 물리 후보 제작은 가능하지만 최종 handoff gate는 pending을 남긴다.

Design artifact 11개: `rtl_contract, source_binding, liberty, raw_cell_lef, effective_tech_lef, route_odb, route_def, route_netlist, sdc, gds, tool_lock`.
추가 필수 artifact: `router_report, router_log, cuts_report`. 각 check의 실제 보고서/로그도 artifacts에 등록한다.

Core checks: `source_binding,functional,reset,equivalence,placement,power,signal_continuity,clock_sinks,electrical_limits,timing_estimate,rule_canaries,well_substrate,gds_roundtrip,grid`.
`signal_continuity`에는 `method=GEOMETRIC_ROUTED_GRAPH`, `negative_control_detected=true`도 필요하다. 단순 netlist나 dbWire 유무 검사는 이 조건을 충족하지 않는다. 실제 배선으로부터 핀까지 연결된 shape graph를 확인하는 구현 수준 점검이며, 트랜지스터 추출 LVS를 수행하라는 뜻이 아니다.

Chip-top 추가 checks: `aperture,pad_assembly,pad_polarity,pad_power_esd,unused_pads,port_to_package_connectivity`.

증거 파일이 존재해도 문서상 주장만 쓰면 검증이 되지 않는다. mapper가 무엇을 검증했는지, test가 몇 개이고 어떤 조건인지, tool error/timeout은 없었는지, 음성 대조를 실제로 잡았는지까지 후속 검토 자료에 남긴다.
