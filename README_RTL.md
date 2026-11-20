# MyChip 2팀 — 직렬 해밍 거리 4후보 최소비용 선택 코어 (RTL)

기준값 `L` 하나와 후보 `R0~R3` 네 개(각 8비트)를 받아, `L`과 가장 비슷한(다른 비트가 가장 적은) 후보를 고르는 회로입니다.

```
cost[d] = popcount(L XOR R[d])     d = 0, 1, 2, 3     (범위 0~8)
```

결과는 1바이트입니다.

| bit 7 | bit 6 | bit 5:4 | bit 3:0 |
|---|---|---|---|
| tie (동률) | 0 (예약) | d (선택된 후보 번호) | min_cost (최소비용) |

예: `L=A9, R=A8 29 A9 FF` → 비용 `[1,1,0,4]` → 결과 `0x20` (tie=0, d=2, cost=0)

## 목차
- [빠른 시작](#빠른-시작)
- [1. 설치 (처음 한 번)](#1-설치-처음-한-번)
- [2. 파일 구성](#2-파일-구성)
- [3. 사용법](#3-사용법)
- [4. t2_hamming_core.v — 계산 회로](#4-rtlt2_hamming_corev--계산-회로)
- [5. t2_top.v — 최상위 모듈](#5-rtlt2_topv--최상위-모듈)
- [6. tb_t2_top.v — 무엇을 테스트하나](#6-tbtb_t2_topv--무엇을-테스트하나)
- [7. 기준 결과](#7-기준-결과-icarus-120--verilator-5020--yosys-033)
- [8. 합성 보고서 확인](#8-합성-보고서-확인-make-synth-lib-후)
- [9. 팀 확인 필요](#9-팀-확인-필요)

---

## 빠른 시작

설치가 끝난 상태라면 **Ubuntu 24.04 터미널**에서:
```bash
cd ~/circuit-team-02
git pull                     # 팀원의 최신 변경 받기
make lint && make quick      # 마지막 줄에 PASS : 16631 results checked 가 나오면 정상
make wave                    # 파형 보기
```
처음이라면 아래 1장부터 따라 하세요.

---

## 1. 설치 (처음 한 번)

> 모든 명령은 표시된 창에서 실행합니다. **PowerShell**은 Windows 창, **Ubuntu**는 WSL의 Ubuntu 24.04 터미널입니다. Git Bash는 쓰지 않습니다.

### 1-1. WSL2와 Ubuntu 24.04 설치 — PowerShell (관리자)

```powershell
wsl --list --verbose            # 이미 설치된 배포본 확인
wsl --install -d Ubuntu-24.04   # Ubuntu-24.04가 없을 때만
wsl --set-default Ubuntu-24.04  # (선택) 앞으로 wsl 만 입력해도 24.04가 열리게
```
- 설치가 끝나면 Ubuntu 사용자 이름과 비밀번호를 정합니다. 비밀번호는 입력해도 화면에 보이지 않는 게 정상입니다.
- 기존 `Ubuntu`(22.04 등)가 있어도 지우지 않고 함께 쓸 수 있습니다. 팀 기준은 **24.04**입니다(22.04는 도구 버전이 달라 결과가 달라질 수 있음).

**Ubuntu 24.04 터미널 여는 법**: 시작 메뉴에서 `Ubuntu 24.04` 실행, 또는 PowerShell에서 `wsl -d Ubuntu-24.04`. 프롬프트가 `사용자@PC이름:~$` 형태면 Ubuntu 안입니다.
```bash
lsb_release -r    # Release: 24.04 확인
cd ~              # 홈 폴더로 이동
```

### 1-2. 도구 설치 — Ubuntu

```bash
sudo apt update
sudo apt install -y git make python3 unzip gh iverilog gtkwave verilator yosys klayout
```

| 도구 | 용도 |
|---|---|
| `iverilog`, `vvp` (Icarus Verilog) | Verilog 컴파일·시뮬레이션 |
| `gtkwave` | 파형 보기 |
| `verilator` | 코드 정적 검사(lint) |
| `yosys` | 논리 합성, 셀 수 확인 |
| `klayout` | GDS(칩 도면) 보기 — 물리 설계 단계에서 사용 |
| `git`, `gh` | 버전 관리, GitHub 로그인·업로드 |
| `make` | `Makefile`의 명령 실행 |
| `python3`, `unzip` | 보조 스크립트, 압축 해제 |

### 1-3. 버전 확인 — Ubuntu

```bash
iverilog -V 2>&1 | grep -i "icarus verilog version"
verilator --version
yosys -V
```

| 도구 | 팀 기준 버전 |
|---|---|
| Icarus Verilog | 12.0 |
| Verilator | 5.020 |
| Yosys | 0.33 |

`iverilog -V | head -1`로 확인하면 `Unable to get version…` 메시지가 덧붙는데, 출력이 잘려서 생기는 것이라 무시해도 됩니다.

### 1-4. GitHub 로그인 — Ubuntu

```bash
gh auth login
```
`GitHub.com` → `HTTPS` → `Yes` → `Login with a web browser` 순서로 고르고, 화면의 8자리 코드를 브라우저(https://github.com/login/device)에 입력합니다.

```bash
gh auth status                                   # Logged in to github.com account <아이디> 확인
git config --global user.name  "<GitHub 아이디>"
git config --global user.email "<GitHub에 등록한 이메일>"
git config --global --list                       # 설정 확인
```
`git config` 두 줄은 **한 줄씩 따로** 실행합니다.

> 로그인 정보는 `~/.config/gh/hosts.yml`에 저장됩니다. WSL 환경을 export해서 다른 사람에게 줄 때는 이 파일이 포함되지 않게 주의하세요.

### 1-5. 저장소 받기와 첫 실행 — Ubuntu

```bash
cd ~
gh repo clone SNU-SSC-Lab/circuit-team-02
cd circuit-team-02
make lint && make quick
```
마지막에 `PASS : 16631 results checked`가 나오면 설치 완료입니다.

---

## 2. 파일 구성

| 파일 | 내용 |
|---|---|
| `rtl/t2_hamming_core.v` | 계산 회로 (해밍 거리, 최솟값, tie) |
| `rtl/t2_top.v` | 최상위 모듈 (외부 핀 13개, 입출력 약속, reset) |
| `tb/tb_t2_top.v` | 자동 채점 testbench |
| `tb/t2_wave.gtkw` | GTKWave 설정 (주요 신호 목록과 처음 확대 범위) |
| `Makefile` | 실행 명령 모음 |

```
          외부 호스트 (FPGA 등)
             │ IN[3:0], IN_VALID          ▲ OUT[3:0], OUT_VALID
             ▼                            │ IN_READY
  ┌─────────────── t2_top.v ───────────────────────────┐
  │  4비트 nibble 2개 → 1바이트 조립                     │
  │  → core에 1클록 전달 → 계산 중에는 IN_READY = 0      │
  │  → 결과 1바이트를 nibble 2개로 연속 출력              │
  │          ┌──────── t2_hamming_core.v ────────┐       │
  │          │ L 저장                              │       │
  │          │ R마다: L XOR R → 1의 개수 세기(8클록) │       │
  │          │ → 지금까지의 최솟값과 비교·tie 갱신   │       │
  │          └─────────────────────────────────────┘       │
  └─────────────────────────────────────────────────────┘
```

---

## 3. 사용법

### 3-1. make 명령 — Ubuntu, 저장소 폴더에서

| 명령 | 하는 일 | 소요 시간 | 정상 결과 |
|---|---|---|---|
| `make lint` | Verilator로 설계 코드 정적 검사 | 1초 | 명령 줄만 출력되고 경고 없음 |
| `make quick` | 시뮬레이션 (L/R 65,536쌍 제외) | 약 3초 | `PASS : 16631 results checked` |
| `make sim` | 전체 시뮬레이션 | 약 30초 | `PASS : 82167 results checked` |
| `make wave` | 앞부분 16작업의 파형을 저장하고 GTKWave로 열기 | 약 3초 | 주요 신호가 배치된 창이 열림 |
| `make synth` | Yosys로 일반 게이트 합성, 셀 수 출력 → `build/synth_generic.log` | 수 초 | `Number of cells: 238` 근처 |
| `make synth LIB=<경로>.lib` | NSPL Liberty로 실제 셀 매핑 → `build/synth_lib.log` (셀 면적 포함) | 수 초 | `Chip area for top module` 줄, DFF 65개, `$_…`·latch 0개 |
| `make clean` | `build/` 폴더 삭제 | | |

실행 결과물은 모두 `build/`에 생깁니다(`tb.vvp`, `sim.log`, `sim_quick.log`, `t2.vcd`, 합성 보고서 `synth_generic.log`·`synth_lib.log`, 합성 netlist). `build/`는 `.gitignore`에 들어 있어 GitHub에 올라가지 않습니다.

### 3-2. make 없이 직접 실행

```bash
mkdir -p build
iverilog -g2012 -o build/tb.vvp tb/tb_t2_top.v rtl/t2_hamming_core.v rtl/t2_top.v   # 컴파일
vvp build/tb.vvp +quick          # 빠른 시뮬레이션
vvp build/tb.vvp                 # 전체 시뮬레이션
vvp build/tb.vvp +quick +vcd     # 파형 저장 (앞부분 16작업)
vvp build/tb.vvp +quick +vcd +vcd_all   # 파형 전체 저장 (약 100MB, 느림)
gtkwave build/t2.vcd tb/t2_wave.gtkw &  # 파형 보기
verilator --lint-only -Wall --top-module t2_top rtl/t2_hamming_core.v rtl/t2_top.v
```
- `-g2012`는 SystemVerilog 문법을 켜는 옵션입니다. testbench가 `fork … join_any`를 쓰므로 반드시 필요합니다.
- `+quick`, `+vcd`, `+vcd_all`은 testbench에 전달하는 옵션(plusarg)입니다.

### 3-3. GTKWave 사용법

`make wave`로 열면 아래 신호가 미리 배치되어 있고, 처음 약 16μs(작업 3개)가 보입니다.

| 묶음 | 신호 |
|---|---|
| 외부 핀 | `CLK`, `RST_N`, `IN`, `IN_VALID`, `IN_READY`, `OUT`, `OUT_VALID` |
| top | `state`, `byte_index`, `assembled_byte` |
| core | `core_state`, `reference_L`, `diff_bits`(2진수), `running_cost`, `bits_counted`, `best_cost`, `best_index`, `tie_flag` |

| 하고 싶은 것 | 방법 |
|---|---|
| 신호 추가 | 왼쪽 위 SST에서 `tb_t2_top` → `dut` → `u_core` 펼치기 → 아래 목록의 신호 더블클릭 |
| 확대/축소 | 툴바 돋보기 `+` / `-`, 또는 `Ctrl` + 마우스 휠 |
| 전체 보기 | 툴바 `Zoom Fit` |
| 특정 시점 값 | 파형 클릭 → 세로 커서 위치의 값이 신호 이름 옆에 표시 |
| 10진수/2진수로 보기 | 신호 이름 우클릭 → `Data Format` → `Decimal` / `Binary` |
| 배치 저장 | `File` → `Write Save File` → 다음부터 `gtkwave build/t2.vcd <저장파일>.gtkw` |

맨 앞 약 0.3μs의 빨간색(X)은 reset 전이라 정상입니다.

**첫 작업 따라가 보기** (`L=A9`, `R0~R3 = 00, 11, 22, 33`): `assembled_byte`가 `A9 → 00 → 11 → 22 → 33`으로 바뀌고, 각 R마다 `running_cost`가 4까지 올라갑니다. 네 후보 모두 비용 4라서 `best_cost`는 9 → 4, 두 번째 후보부터 `tie_flag=1`. 마지막에 `OUT`이 `4`, `8`로 나와 결과 `0x84`(tie 1, d 0, cost 4)가 됩니다.

### 3-4. Git 작업 순서

```bash
cd ~/circuit-team-02
git pull                          # 1. 시작 전: 팀원 변경 받기
# ... 코드 수정 ...
make lint && make quick           # 2. 올리기 전: 반드시 PASS 확인
git status                        # 3. 바뀐 파일 확인
git add <바뀐 파일들>              # 4. 올릴 파일 고르기
git commit -m "무엇을 바꿨는지 한 줄"  # 5. 내 PC에 기록
git push                          # 6. GitHub에 업로드
```

| 용어 | 의미 |
|---|---|
| repo (저장소) | 프로젝트 폴더 + 모든 변경 기록. GitHub에 원격 repo, 내 PC(`~/circuit-team-02`)에 로컬 repo |
| `clone` | 원격 repo를 내 PC로 처음 복사 |
| `add` | 이번 기록에 넣을 파일 고르기 |
| `commit` | 고른 파일의 현재 상태를 **내 PC**에 기록 (GitHub에는 아직 안 올라감) |
| `push` | 내 PC의 기록을 GitHub에 업로드 |
| `pull` | GitHub의 새 기록을 내 PC로 받기 |
| branch | 갈라진 작업 줄기. `main`은 팀이 확정한 버전 |
| Pull Request (PR) | 내 branch를 `main`에 합쳐 달라는 요청. 다른 팀원이 검토 후 합침 |

**검토가 필요한 수정은 branch + PR로** (계획서: 최종 검토는 작성자가 아닌 사람이 함):
```bash
git switch -c <브랜치이름>              # 새 branch 만들고 이동
# ... 수정, make quick, add, commit ...
git push -u origin <브랜치이름>          # GitHub에 branch 업로드
# GitHub 화면의 "Compare & pull request" → PR 생성 → 팀원 승인 → Merge
git switch main && git pull             # 합쳐진 뒤 main으로 돌아와 최신화
```

**올리면 안 되는 것**: `build/`, NSPL PDK 원본 파일, 로그인 토큰·SSH 키. `git add .` 대신 파일 이름을 직접 적고, 올리기 전에 `git status`로 목록을 확인하세요.

### 3-5. Vivado(xsim)로 돌릴 때

이 저장소의 기준 도구는 Icarus입니다. Vivado로 확인하려면 Tcl Console에서:
```tcl
set_property file_type SystemVerilog [get_files tb_t2_top.v]
set_property top tb_t2_top [get_filesets sim_1]
set_property -name {xsim.simulate.runtime} -value {all} -objects [get_filesets sim_1]
set_property -name {xsim.simulate.xsim.more_options} -value {-testplusarg quick} -objects [get_filesets sim_1]
launch_simulation
```
- testbench를 일반 Verilog로 읽으면 `Syntax Error Files`로 빠지고, 설계(`t2_top`)만 단독 실행되어 모든 신호가 X/Z로 나옵니다.
- Vivado 기본 실행 시간(1000ns)은 작업 하나도 끝나지 않으므로 `runtime all`이 필요합니다.

### 3-6. 자주 나는 문제

| 증상 | 원인과 해결 |
|---|---|
| `gh: command not found` | `sudo apt install -y gh` |
| `cp: cannot stat …` | 경로가 틀림. 공백·한글이 있는 경로는 따옴표로 감싸기. `find /mnt/c/Users/<사용자> -maxdepth 5 -name "파일이름*"`으로 위치 확인 |
| `git config` 사용법만 잔뜩 출력 | 명령 두 개를 한 줄에 붙여 씀. 한 줄씩 실행 |
| `git push` 에서 `rejected … fetch first` | 팀원이 먼저 올림. `git pull` 후 다시 `git push` |
| `git push` 에서 `Permission denied` / `403` | 저장소 쓰기 권한 없음. 저장소 관리자에게 Write 권한 요청 |
| GTKWave가 빈 화면 | `make wave`로 열기(설정 파일 포함). 직접 열었다면 SST에서 신호를 추가하고 `Zoom Fit` |
| 파형이 전부 X | reset 전 구간이거나, testbench 없이 `t2_top`만 실행함 |
| `lsb_release`가 22.04 | 옛 Ubuntu에 들어옴. `exit` 후 `wsl -d Ubuntu-24.04` |
| `/mnt/c` 아래에서 작업하니 느림 | 작업은 WSL 홈(`~/circuit-team-02`)에서. OneDrive 폴더에서 직접 작업하지 않기 |

---

## 4. `rtl/t2_hamming_core.v` — 계산 회로

외부 핀을 모르는 순수 계산부입니다. top이 바이트를 1클록 동안 넘겨주면(`candidate_valid=1`) 받아서 처리합니다.

### 상태기계 (3개 상태)

```
ST_WAIT_BYTE ──(R 받음)──▶ ST_COUNT_BITS ──(8번 셈)──▶ ST_COMPARE ──▶ ST_WAIT_BYTE
     │
     └──(L 받음)── L 저장, 1등 기록 초기화 (상태 그대로)
```

| 상태 | 시점 | 하는 일 |
|---|---|---|
| `ST_WAIT_BYTE` | t | L이면 `reference_L`에 저장하고 `best_cost=9, best_index=0, tie_flag=0`으로 초기화. R이면 `diff_bits <= L ^ R` |
| `ST_COUNT_BITS` | t+1 ~ t+8 | `diff_bits`의 맨 아래 비트를 `running_cost`에 더하고 오른쪽으로 한 칸 shift. 8번 반복 |
| `ST_COMPARE` | t+9 | `running_cost`와 `best_cost` 비교 후 1등 기록 갱신 |

1의 개수를 세는 회로(덧셈기 + shift 레지스터)는 **하나만** 두고 네 후보가 번갈아 씁니다. 병렬로 4개를 두는 것보다 느리지만 면적이 작습니다.

### 최솟값·동률 갱신 규칙

| 새 비용과 현재 최솟값 | best_cost / best_index | tie_flag |
|---|---|---|
| 더 작음 | 새 값으로 갱신 | **0으로 해제** |
| 같음 | 그대로 (먼저 나온 작은 번호 유지) | 1 |
| 더 큼 | 그대로 | 그대로 |

비용 `[1,1,0,4]`를 예로 들면, d=1에서 동률(tie=1)이 되지만 d=2에서 더 작은 0이 나오면서 tie가 다시 0으로 풀립니다. tie를 한 번 켜지면 계속 유지되는 flag로 만들면 틀립니다.

### 주요 신호

| 이름 | 비트 | 의미 |
|---|---|---|
| `reference_L` | 8 | 기준값 L |
| `diff_bits` | 8 | L XOR R. 1인 자리가 "다른 자리" |
| `running_cost` | 4 | 지금까지 센 비용 (0~8) |
| `bits_counted` | 3 | 몇 비트 셌는지 (0~7) |
| `best_cost` | 4 | 현재 최솟값. 시작값 9 (`INITIAL_BEST_COST`) |
| `best_index` | 2 | 현재 최솟값의 후보 번호 |
| `tie_flag` | 1 | 현재 최솟값을 가진 후보가 둘 이상인지 |
| `result_byte` | 8 | 지금 저장된 결과 |
| `result_byte_after_compare` | 8 | 이번 비교가 끝나면 저장될 결과 (top의 출력 타이밍용) |

비용은 0~8이고 시작값이 9라서 4비트가 필요합니다(3비트는 0~7까지만 표현).

---

## 5. `rtl/t2_top.v` — 최상위 모듈

외부 핀과 core를 잇는 부분입니다. 핀 이름은 계획서 3장 그대로입니다.

### 외부 핀 (논리 신호 13개)

| 핀 | 방향 | 비트 | 의미 |
|---|---|---|---|
| `CLK` | 입력 | 1 | 클록 (목표 10 MHz) |
| `RST_N` | 입력 | 1 | 동기식 reset, 0이면 초기화 |
| `IN[3:0]` | 입력 | 4 | 입력 nibble |
| `IN_VALID` | 입력 | 1 | 호스트가 보낼 값이 있음 |
| `IN_READY` | 출력 | 1 | 칩이 받을 수 있음 |
| `OUT[3:0]` | 출력 | 4 | 출력 nibble |
| `OUT_VALID` | 출력 | 1 | 이번 상승 에지에 출력을 받아야 함 |

### 입출력 약속

- 입력 순서: `L, R0, R1, R2, R3` (총 5바이트 = nibble 10개)
- 각 바이트는 **낮은 nibble 먼저** (`A9` → `9`, `A`)
- 상승 에지 직전에 `IN_VALID`와 `IN_READY`가 **둘 다 1일 때만** 수신
- 계산 중과 출력 중에는 `IN_READY = 0` → 호스트는 데이터와 `IN_VALID`를 유지하고 기다림
- 결과는 낮은 nibble부터 **2클록 연속** 출력 (`OUT_READY` 없음, 수신기가 놓치면 안 됨)
- START 신호나 명령 코드 없음. reset 후 첫 바이트가 L
- reset: `RST_N=0`을 최소 4 상승 에지 동안 유지, 하강 에지에서 해제 후 2클록 대기
- **reset 중 출력 약속**: `RST_N=0`이 샘플된 **첫 상승 에지부터** reset이 풀릴 때까지 `IN_READY = 0`, `OUT_VALID = 0`, `OUT = 0`. 진행 중이던 부분 바이트·작업·결과는 모두 버림
  - `IN_READY = 0`인 이유: reset 중 칩은 받은 값을 버리므로, 불을 켜 두면 호스트는 "보냈다"고 믿는데 칩은 못 받아 이후 순서가 어긋남
- **reset 해제 후**: `RST_N=1`이 샘플된 첫 상승 에지부터 `IN_READY = 1` (호스트는 해제 후 2클록 대기 규칙을 그대로 따름)

### 상태기계 (6개 상태)

```
ST_RECV_LOW → ST_RECV_HIGH → ST_SEND_TO_CORE ─(L)─▶ ST_RECV_LOW
                                   └─(R)─▶ ST_WAIT_CORE ─(비교 끝)─▶ ST_RECV_LOW
                                                         └─(R3였으면)─▶ ST_OUT_LOW → ST_OUT_HIGH → ST_RECV_LOW
```

| 상태 | IN_READY | 하는 일 |
|---|---|---|
| `ST_RECV_LOW` | 1 | 낮은 nibble 받아서 `low_nibble`에 보관 |
| `ST_RECV_HIGH` | 1 | 높은 nibble 받아서 `assembled_byte = {IN, low_nibble}` |
| `ST_SEND_TO_CORE` | 0 | 바이트를 core에 1클록 전달, `byte_index` +1 |
| `ST_WAIT_CORE` | 0 | core가 비트 세기·비교를 끝낼 때까지 대기 |
| `ST_OUT_LOW` | 0 | 결과 낮은 nibble 출력, `OUT_VALID=1` |
| `ST_OUT_HIGH` | 0 | 결과 높은 nibble 출력, `OUT_VALID=1` |

`byte_index`는 지금 몇 번째 바이트인지 셉니다 (0=L, 1~4=R0~R3). 전달 직후 +1 되므로 대기 중에 5(`BYTE_INDEX_AFTER_LAST`)이면 R3까지 끝난 것입니다.

### 타이밍 (입력이 쉬지 않을 때)

| 에지 | 사건 |
|---|---|
| e0, e1 | L 수신 |
| e2 | L을 core에 전달 |
| e3 ~ e14 | R0: 수신 2 + 전달 1 + 비트 세기 8 + 비교 1 = 12클록 |
| e15 ~ e26 | R1 |
| e27 ~ e38 | R2 |
| e39 ~ e50 | R3 (e50 = 최종 비교) |
| e51, e52 | 결과 nibble 2개 출력 |
| e53 | 다음 작업의 첫 nibble 수신 가능 |

- 작업 시작 간격 **53클록** (10 MHz에서 5.3 μs)
- 마지막 입력(e40) → 첫 출력(e51) **11클록** (약속 상한 32클록)

### 설계 선택 사항

- **reset**: 동기식 active-low. `RST_N=0`인 **첫 상승 에지**에서 모든 상태와 출력(`IN_READY`, `OUT_VALID`, `OUT`)이 0으로 초기화됨 (학습 가이드: "RST_N=0인 상승 에지에서 초기화"). 초기 버전의 2단 동기화기는 reset을 2클록 늦춰 출력이 폐기되지 않는 문제가 있어 제거함 (B 독립 검증에서 발견)
- **출력 핀 레지스터화**: `IN_READY`, `OUT`, `OUT_VALID`를 플립플롭에서 바로 내보냄 (pad로 순간 잡음이 나가지 않게). 레지스터는 한 클록 늦게 바뀌므로 `next_state`를 보고 미리 세팅
- **e50 → e51 출력**: 최종 비교 에지에 core 결과가 갱신되므로, 그 에지에서 `result_byte_after_compare`(곧 저장될 값)를 출력 레지스터에 넣음
- **출력하지 않을 때 `OUT = 0`**

---

## 6. `tb/tb_t2_top.v` — 무엇을 테스트하나

칩이 되지 않는 시험 프로그램입니다. 가짜 호스트로 입력을 넣고, 정답 모델과 출력을 비교해 PASS/FAIL을 냅니다.

```
[가짜 호스트] send_job(L,R0..R3) ─▶ IN 핀 ─▶ [DUT: t2_top]
      │                                          │
      └─▶ [정답 모델] reference_model ─▶ 기대값 줄 │
                                         │       ▼
                       [모니터] OUT 핀 관찰 ─▶ 기대값과 비교 ─▶ error_count
```

| 구성 요소 | 역할 |
|---|---|
| 가짜 호스트 (`send_nibble`, `send_byte`, `send_job`) | 하강 에지에서 값을 바꿔 `IN` 핀에 넣음. `IN_READY=0`이면 값을 유지하고 기다림 |
| 정답 모델 (`reference_model`) | RTL과 **다른 방식**으로 정답 계산: 네 비용을 모두 구한 뒤 최솟값과 그 개수를 셈 |
| 모니터 (`always @(posedge CLK)`) | 모든 작업에서 상시 프로토콜 검사 + 결과 채점 |

### 시험 항목

| # | 시험 | 내용 | 작업 수 |
|---|---|---|---|
| 1 | 지연 시간 | 쉬지 않고 2작업 연속 → 시작 간격 53, 응답 11클록인지 | 2 |
| 2 | 경계 | 비용 [1,1,0,4] 동률 해제 / XOR=80 (마지막 비트만 다름) / 마지막 후보만 우승 / 2·3·4개 동률 / 비용 0·8 / 동률 후 마지막에 해제 / 다음 작업 초기화 / 학습 가이드 12쪽 예제 3개 | 12 |
| 3 | 비용 조합 전수 | 네 후보의 비용이 0~8인 모든 조합 (9⁴) 을 실제 5바이트 패킷으로 | 6,561 |
| 4 | L/R 쌍 전수 | L과 R0의 모든 조합 (256×256). popcount 256개 전수 포함. `make sim`에서만 실행 | 65,536 |
| 5 | 무작위 | 고정 seed 난수. nibble 사이 30% 확률로 입력 공백, 계산 중에는 VALID를 유지한 채 대기 | 10,000 |
| 6 | reset 복구 | 작업 시작 후 0~55클록 각각에 reset (nibble 사이, 비트 세기 각 단계, 비교, 출력 중) → reset 후 정상 작업이 맞는지 | 56 × 2 |

### 모니터가 모든 작업에서 상시 검사하는 것

- 결과 바이트가 정답과 같은지, 예약 비트(bit 6)가 0인지
- 작업당 입력 수신이 정확히 **10회**인지
- 출력 nibble이 정확히 **2개 연속**인지
- 마지막 입력 → 첫 출력이 **32클록 이하**인지
- 출력 중에 입력을 받지 않는지

### 실행 결과 읽는 법

```
[지연] 작업 시작 간격 = 53클록 (기대 53), 마지막 입력 -> 첫 출력 = 11클록 (기대 11)
[경계] 채점 14개, 오류 0
[비용 조합 6561] 누적 채점 6575개, 오류 0
[무작위 10000] 누적 채점 16575개, 오류 0, 최대 응답 11클록
[reset 복구] 누적 채점 16631개, 오류 0
==================================================
PASS : 16631 results checked
==================================================
```
틀린 경우에는 `ERR <클록>: 받은 값 xx, 기대값 yy (tie=… d=… cost=…)` 형태로 어디서 틀렸는지 출력됩니다.

---

## 7. 기준 결과 (Icarus 12.0 / Verilator 5.020 / Yosys 0.33)

- `make quick`: 16,631개 PASS / `make sim`: 82,167개 PASS
- lint 경고 0
- 일반 게이트 합성 약 238셀 (플립플롭 65개, reset 동기화기 제거 후)
- 일부러 넣은 버그 2종(tie가 해제되지 않는 버그, 동률일 때 뒤 후보로 바뀌는 버그)을 testbench가 검출함을 확인

## 8. 합성 보고서 확인 (`make synth LIB=` 후)

`build/synth_lib.log`에서 확인합니다. 면적 예산과 제출 증거(셀 면적, 순차소자 수)에 씁니다.

- [ ] `Chip area for top module '\t2_top'` 값이 0.30 mm² (= 300,000 µm²) 이하
- [ ] 플립플롭 65개 (reset 동기화기 제거 후 기대값)
- [ ] latch 0개, Yosys 일반 셀(`$_…`) 0개 → 셀 라이브러리 매핑 성공
- [ ] 셀 수가 이전보다 갑자기 몇 배로 늘지 않음 (popcount 직렬 1개 유지)
- [ ] 면적·셀 수 변화와 이유를 기록
- 타이밍(setup/hold)과 전력은 이 보고서에 없음. SDC를 넣은 STA로 따로 확인

## 9. 팀 확인 필요

- **지연**: 계획서 4장의 DISPATCH 안(53클록)으로 구현. 교수님 원안은 48클록 (입력 10 + 계산 36 + 출력 2). 어느 쪽으로 할지 확정 필요
- **독립 검증**: B의 독립 검증에서 기능(83,133패킷) 일치 확인. reset 첫 에지 출력 폐기 문제를 발견해 수정함
