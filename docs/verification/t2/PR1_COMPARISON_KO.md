# PR #1과 현재 main의 파일별 비교

읽기 확인 시점의 main은 `99cb0f2c0c0b402a47d0637c9c4f7c381688ea9c`, 열린 PR #1의 head는 `4970f36b85ccc8b8f83542096edb9809fced9277`이다. PR 메타데이터에 표시된 base SHA는 `4f62a256b2a03a947c829216d64476983bfdb093`이다. 비교에는 조회한 현재 main과 PR head의 Git blob을 사용했다.

| PR #1 추가 경로 | 현재 main과의 차이 | 이번 인계에서의 처리 |
|---|---|---|
| t2_hamming_core.v | main의 rtl/t2_hamming_core.v와 동일 blob | 기존 rtl/ 소스에서 시험 |
| t2_top.v | main의 rtl/t2_top.v와 동일 blob | 기존 rtl/ 소스에서 시험 |
| tb_t2_top.v | main의 tb/tb_t2_top.v에 GTKWave 안내와 앞부분 16작업 이후 파형 기록을 끄는 조건이 추가됨. 소스 diff의 나머지 검사 로직은 동일 | 기존 tb/를 원본 기준선으로 사용 |
| tb_t2_top_vivado.v | main에 대응 파일 없음. Verilog-2001 기반으로 SystemVerilog 난수와 fork/join_any 의존을 피한 Vivado/xsim용 선택지 | 별도 도구 이식성 검토 대상으로 기록. xsim 실행은 NOT_EXECUTED |

PR #1은 루트 네 파일을 제안하며, 이 검증 브랜치에는 그 파일을 가져오지 않았다. 이 비교는 PR #1에 대한 병합·승인 판단을 포함하지 않는다.
