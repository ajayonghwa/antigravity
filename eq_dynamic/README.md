# eq_dynamic — Offline Analytical Mechanics & Multibody Dynamics Workbench

오프라인 소형/중형 로컬 LLM(`Gemma 4 e2b / 26b`, `Qwen4 35B`, `Inkling`, `PolyStrata`, `Ollama`)이 **해석역학(Kane / Lagrange)** 모델을 구조화하고, 실제 미분·연립·수치적분·반력·고유진동수 계산과 **자동 물리 검증**은 Python(`SymPy` + `SciPy`)이 전담하는 오프라인 워크벤치입니다.

---

## 1. 폴더 구조

- `knowledge/` — 오프라인 LLM에 주입되는 해석역학 지식베이스
  - `00_decision_tree.md`: 문제 유형별 정식화 선택 트리 (Kane vs Lagrange vs Hamilton)
  - `01_modeling_rules.md`: 좌표계·강체 기구학·관성 텐서·보조속도 반력 추출 규칙
  - `02_sympy_cookbook.md`: `sympy.physics.mechanics` 표준 패턴 및 자주 틀리는 함정 12가지
  - `03_mechanical_elements.md`: 기어, 스크류, 마찰, 댐퍼 해석역학 빌딩블록
- `core/` — 공통 물리·검증·리포트 엔진
  - `model.py`: 공용 모델 규격 (`DynamicsModel`)
  - `dsl_compiler.py`: JSON 부품 명세서 → 결정론적 SymPy `KanesMethod` 자동 컴파일러 (기어, 볼스크류/리드스크류, 헬리컬/판스프링, 폐루프 링크, 마찰, 외력/토크)
  - `simulator.py`: ODE 적분(`DOP853`/`Radau`), 구속 초기조건 자동 투영, Baumgarte 안정화, 가속도·반력 추출, 구속 다양체 위 선형화 고유진동수 해석
  - `verifier.py`: 11단계 자동 물리 검증기 (질량행렬 대칭/양정치성·조건수, $T \ge 0$, 에너지 보존/수동성 $dE/dt \le 0$/일-에너지 정리 $\Delta E = \int P_{\text{nc}} dt$, 초기 복원 방향, Kane vs. Lagrange 독립 교차검증, 구속 잔차, 100배 허용오차 적분 교차검증, 정지/빈 축 경고, 5초 검수용 물리 요약 카드)
  - `reporter.py`: LaTeX 수식·검증 스코어보드·그래프(`*.png`)·FEM 입력용 CSV(`reactions_and_motion.csv`) 자동 생성
- `benchmarks/` — 교재·해석해·Newton-Euler로 교차검증된 기준 문제 6종
  - `rolling_disc.py`: 3D 굴러가는 동전 (비홀로노믹 구름 구속, 바닥 반력 $F_t, F_l, N_c$, 임계속도 $\sqrt{g/(3r)}$)
  - `four_bar_linkage.py`: 평면 폐루프 4절 링크 (Baumgarte 안정화, 8개 핀 반력 Newton-Euler `7.1e-14` 검증, 고유진동수)
  - `gear_and_screw.py`: 모터+외접기어+볼스크류 반사관성·축력, 수직 리드스크류 자립 vs 볼스크류 역구동(Shigley 마찰), 탄성 기어 치면 진동
  - `slider_crank_dsl.py`: JSON DSL 기반 폐루프 크랭크-슬라이더 (피스톤 변위 해석해 검증 + 6채널 핀 반력)
  - `springs_and_ballscrew.py`: 헬리컬 스프링($k=Gd^4/8D^3N_a$, Rayleigh $m_s/3$, Wahl 응력), 판스프링 3종(`cantilever`, `simply_supported`, `guided`), 탄성 볼스크류 축방향 고유진동수
  - `reaction_wheel_masterson.py`: Masterson (1999, MIT) 5자유도 자이로 연성 Reaction Wheel 외란 모델 (전/후진 선회 분기, Campbell 선도, Empirical vs Analytical 공진 증폭, Waterfall 스펙트로그램, 베이스 반력/모멘트 FFT & FEM CSV)
  - `verify_fault_detection.py`: 불량 수식 적발 테스트 스위트 (음의 댐퍼, 중력 누락, 스프링 부호 반전, 일-에너지 불일치, 정지 모델 자동 적발 검증)
- `runner.py` — 로컬 LLM(PolyStrata / Ollama) 연동 실행기 (대화형 REPL 및 1회성 CLI, 자동 자가수정 루프)
- `Start_EqDynamic_PolyStrata.bat` — 오프라인 Windows PC용 원클릭 실행 배치파일 (`http://127.0.0.1:8080/v1` 자동 연결)

---

## 2. 오프라인 Windows PC 설치 및 적용 가이드

### ① 폴더 복사 & 필수 패키지 4개 준비 (최초 1회)
1. 이 `eq_dynamic` 폴더를 오프라인 PC(예: `C:\eq_dynamic`)에 복사합니다.
2. Miniforge 환경(`polystrata` 또는 새 `eq_dynamic` 환경)에 아래 **4개 패키지**가 설치되어 있어야 합니다:
   `sympy`, `scipy`, `numpy`, `matplotlib`
3. 오프라인 PC에 패키지가 아직 없다면, 인터넷이 되는 PC에서 Windows용 `.whl` 파일만 미리 받아 옮겨 설치합니다:
   ```bash
   # (온라인 PC) Windows 64bit, Python 3.11 기준 wheel 다운로드
   pip download sympy scipy numpy matplotlib --only-binary=:all: --platform win_amd64 --python-version 311 -d wheels/

   # (오프라인 PC, Miniforge 프롬프트에서)
   pip install --no-index --find-links=wheels sympy scipy numpy matplotlib
   ```
   *(온라인 환경에서는 `conda env create -f environment.yml`로 한 번에 설치 가능)*

### ② PolyStrata와 함께 사용하기 (가장 간편한 방법)
1. 평소처럼 **PolyStrata**(`Gemma 4 26B` / `Qwen4` / `Inkling`)를 먼저 실행해 둡니다 (`http://127.0.0.1:8080/v1`).
2. `Start_EqDynamic_PolyStrata.bat`를 **더블클릭**합니다.
   - 실행 중인 모델 이름을 `/v1/models`에서 **자동 감지**하고 한국어 입력창이 열립니다.
3. 문제를 한국어로 입력하고 엔터를 누릅니다:
   ```text
   [dsl] 문제를 설명하세요 > 모터(관성 0.002)로 감속비 3:1 외접기어를 거쳐 리드 10mm 볼스크류로 20kg 테이블을 구동해. 모터 토크 2 N*m, 외력 150N이고 기어 토크와 스크류 축력을 구해줘.
   ```
4. 대화창 내부 명령어:
   - `/dsl`: **JSON 부품 명세 → 결정론적 Kane 컴파일러 모드 (기본값·권장)** — 기어, 볼스크류/리드스크류, 헬리컬/판스프링, 다물체 링크/폐루프, 마찰·감쇠 조합에 최적화.
   - `/code`: **자유 SymPy 코드 생성 모드 (`26B/36B+` 권장)** — DSL에 없는 완전히 새로운 3D 특수 기구(동전, 3D 자이로, 커스텀 메커니즘)를 풀 때 사용.
   - `/quit`: 종료.

### ③ 결과물 확인 (`outputs/<실행이름>/`)
실행이 통과하면 결과 폴더에 아래 파일들이 자동 생성됩니다:
- `report.md`: 유도된 LaTeX 지배방정식, 물리 검증 스코어보드(PASS/FAIL), 최대 변위·가속도·반력 요약
- `*.png`: 변위·속도·가속도, 에너지·구속 오차, 반력 그래프
- `reactions_and_motion.csv`: ANSYS/FEM 과도·정적 해석 하중 입력으로 바로 불러올 수 있는 시간이력 CSV

---

## 3. CLI 직접 실행 예시

### 1) 기준 벤치마크 단독 실행 (파라미터 수정 후 재계산용)
```bash
python benchmarks/rolling_disc.py
python benchmarks/four_bar_linkage.py
python benchmarks/gear_and_screw.py
python benchmarks/slider_crank_dsl.py
python benchmarks/springs_and_ballscrew.py
python benchmarks/reaction_wheel_masterson.py
```

### 2) 로컬 Ollama (macOS / Linux 테스트용)
```bash
# 대화형 모드
python runner.py --backend ollama --model gemma4:e4b --mode dsl

# 1회성 실행
python runner.py \
  "수평 레일 위 카트(3kg, 스프링 40N/m)에 이중 강체 진자(0.6m/1.2kg, 0.5m/0.8kg)가 달린 3자유도 시스템, 두 핀 반력 추출" \
  --name test_dsl --mode dsl --backend ollama --model gemma4:e2b
```

### 3) 오프라인 PC PolyStrata CLI 직접 실행
```bash
python runner.py --backend openai --base-url http://127.0.0.1:8080/v1 --model auto --mode dsl
```
