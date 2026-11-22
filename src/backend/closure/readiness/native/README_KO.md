# GPIO native source 수신

수신기는 운영자가 허용한 비공개 작업공간에서 실제 schematic export를 검토할 때 사용한다. 인수에는 내보낸 source와 재귀 include, 실제 단자 순서, effective CDF, 전원·벌크 대응, 원래 경고 로그, 프로젝트 사용 허용 근거의 해시가 필요하다. 설치된 도구 경로 또는 빈 템플릿만 있는 경우에는 종료값 2를 반환한다.

```bash
python3 -B src/backend/closure/readiness/native/receive_native.py \
  --root "$NATIVE_SOURCE_DIR" --intent "$SELECTED_INTENT" \
  --missing "$SELECTED_SOURCE_CONTRACT" --out "$NEW_PRIVATE_REPORT"
python3 -B -m unittest discover -s src/backend/closure/readiness/native/tests -v
python3 -B -O -m unittest discover -s src/backend/closure/readiness/native/tests -v
```

`provider_binding.json`의 네 root를 실제 설계 instance와 대응시킨다. 이름이 일치하는 공급·접지 단자를 바꾸거나, 추가 제어 단자를 임의로 기존 레일에 묶으면 거부한다. 여러 formal이 하나의 기존 role과 실제로 동일한 도체를 사용한다면 비표준 formal별 `terminal_alias_evidence`에 해당 role·실제 physical counterpart·회로 근거와 레이아웃 근거의 상대 경로 및 SHA-256이 필요하다. 이 항목은 실제 공급자 자료로 채운다. 기존 도체에서 대응할 수 없는 단자가 있으면 변경 후보를 별도 검토한다.

종료값 0은 다음 named-to-positional 결합을 진행할 구조적 전제만 확인한다. 권한과 단자 해석의 진위는 실제 제공자와 원문을 대조해야 한다. 인수 후 각 GPIO의 모든 순서 있는 호출과 PG·bulk를 독립적으로 확인하고 전체 계층을 읽어야 한다. 지원하지 않는 native 문법은 원문을 보존하고 해당 설치의 parser 또는 별도 검증된 지원 경로로 검토한다.
