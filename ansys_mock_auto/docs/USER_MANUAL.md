# ANSYS Offline Automation Mock — 사용자 및 에이전트 통합 매뉴얼

> **문서 목적:** 이 문서는 `ansys_mock_auto` 프로젝트에 구현된 모든 기능, CLI 사용법, Python API, 환경 설정, 오프라인 Windows 11 반입 절차를 한곳에 정리한 **단일 공식 매뉴얼(Single Source of Truth)**입니다.  
> - **사용자:** 나중에 기능이 헷갈릴 때 복붙해서 바로 실행할 수 있는 실전 가이드  
> - **AI 에이전트(Antigravity / Claude):** 새로운 대화 세션이나 컨텍스트 초기화 이후에도 프로젝트의 전체 기능과 사용법을 즉시 복원하기 위한 마스터 인덱스

---

## 1. 프로젝트 한눈에 보기

### 1.1 왜 만들었는가?
- 실제 ANSYS(Classic MAPDL, Workbench Mechanical 2026 R1)는 보안상 **인터넷이 차단된 오프라인 Windows 11 PC**에서만 실행됩니다.
- 본 프로젝트는 인터넷이 연결된 **MacBook (Apple Silicon)**에서 오픈소스 엔진(`CadQuery`, `Gmsh`, `PyVista`)과 경량 `MockMAPDL`/`MockMechanical`, 그리고 공식 ANSYS 2026 R1(`v261`) API 지식 DB를 조합해 **자동화 로직의 80~90%를 사전 개발·검증**하기 위해 구축되었습니다.
- 개발이 끝나면 코드 수정 없이 **`config.py`의 `USE_MOCK = False` (또는 환경변수 `ANSYS_USE_MOCK=false`)** 전환만으로 오프라인 Windows 11의 실제 **PyAnsys + 로컬 LLM(PolyStrata / Gemma 4 26B Q4)**에 그대로 연결됩니다.

### 1.2 전체 아키텍처

```mermaid
flowchart LR
    subgraph Input["입력 데이터"]
        STEP[".step / .stp 3D CAD 모델"]
    end

    subgraph Core["MacBook 사전 검증 엔진 (USE_MOCK=True)"]
        SLICER["src/geometry/slicer.py<br/>Z-슬라이싱 & STEP 출력"]
        DECOMP["src/decomposer/<br/>LLM 가이드 3D 솔리드 자동 분할"]
        INERTIA["src/workflows/z_slice_inertia.py<br/>구간별 질량·CoG·관성텐서 추출"]
        MESHER["src/geometry/mesher.py<br/>Gmsh 3D / Conformal 메쉬"]
        VIS["src/visualization/inspector.py<br/>PyVista 3D PNG 육안 검증"]
    end

    subgraph Adapter["어댑터 & 검증 계층 (USE_MOCK 스위치)"]
        FACTORY["factory.py / fallback.py"]
        MOCK["MockMAPDL / MockMechanical<br/>MockLLMHook"]
        KB["data/ansys_knowledge_v261.sqlite<br/>PyMAPDL 1,495 + Mech v261 56,625 심볼"]
    end

    subgraph Offline["오프라인 Windows 11 실전 (USE_MOCK=False)"]
        LIVE_ANSYS["실제 PyMAPDL / PyMechanical 2026 R1"]
        LIVE_LLM["로컬 PolyStrata (Gemma 4 26B Q4)<br/>http://127.0.0.1:8080/v1"]
    end

    STEP --> SLICER & DECOMP & INERTIA
    SLICER --> MESHER
    DECOMP --> MESHER & VIS & FACTORY
    INERTIA --> VIS & FACTORY
    MESHER --> MOCK & VIS
    FACTORY -->|"USE_MOCK=True"| MOCK
    FACTORY -->|"USE_MOCK=False"| LIVE_ANSYS & LIVE_LLM
    KB --> MOCK & LIVE_LLM
```

### 1.3 절대 원칙 (모든 코드에 강제 적용)
1. **위상(Topology) ID 하드코딩 금지:** Face ID, Edge ID, Body ID, Node ID, Element ID를 절대 숫자로 적지 않습니다. (`.Ids = [...]`, `NSEL,S,NODE,,1` 등은 자동 검증기에서 즉시 ERROR/WARN으로 차단)
2. **기하학적 조건 기반 선택:** 모든 선택은 좌표 범위(`x_range`, `y_range`, `z_range`), 법선 벡터, 바운딩 박스, 면적, `config.GEOM_TOL` (`1e-4 mm`)을 사용합니다.
3. **표준 단위계 통일 (`mm-tonne-s-N-MPa`):**
   | 물리량 | 표준 단위 | 예시 (구조용 강재 Structural Steel) |
   |---|---|---|
   | 길이 / 좌표 | `mm` | `100.0` |
   | 힘 (Force) | `N` | `-500.0` |
   | 응력 / 압력 / 탄성계수 (`EX`) | `MPa` (`N/mm²`) | `210000.0` (Pa `2.1e11`이나 GPa `210` 넣으면 경고!) |
   | 밀도 (`DENS`) | `tonne/mm³` | `7.85e-9` (`7850 kg/m³ × 1e-12`) |
   | 질량 (Mass) | `tonne` (`1 tonne = 1000 kg`) | `0.00785` (= `7.85 kg`) |
   | 시간 (Time) | `s` | `1.0` |
4. **APDL 선택 상태 위생:** `NSEL`/`ESEL` 이후에는 반드시 `CM`으로 명명하거나 `SOLVE` 전에 `ALLSEL`을 호출해 선택 누수(selection leak)를 막습니다.
5. **OS 이식성:** 모든 경로는 `pathlib.Path`, 모든 파일 입출력은 `encoding="utf-8"`을 사용합니다.

---

## 2. 현재 구현된 핵심 기능 요약표

| # | 기능명 | 실행 진입점 (CLI / 모듈) | 핵심 용도 | 주요 산출물 |
|---|---|---|---|---|
| **1** | **Z-평면 슬라이싱 & 질량/CoG/관성텐서 추출기** | `scripts/run_z_slice_inertia.py`<br/>`src/workflows/z_slice_inertia.py` | 임의의 3D STEP/STP를 원하는 Z 높이들로 절단하고 각 구간별 질량, 무게중심, 6성분 관성텐서(CoG 기준 + 원점 기준), 주축 관성모멘트 계산 및 물리 보존법칙 자가 검증 | 구간별 `.step`, `.csv`, `.json`, `pymechanical_verify_slices.py`, 3D `.png` |
| **2** | **★ 3단계 멀티 파트 빔+`MASS21` 축약 & 치수 기반 모드 최적화 파이프라인** | `scripts/run_reduced_pipeline.py`<br/>`src/reduced_model/` | **Stage 1**(부품별 `CTUBE`/`CSOLID`/`RECT`/`HREC`/`ASEC` 다점 스캔 & 러그 이상치 경고) → **Stage 2**(다중 파트 조립 `CP`/`RBE3`/`MPC184`/`RIGID_BEAM`/`COMBIN14` + 중앙 `tuning_variables.yaml` + **Local LLM 자연어 편집**) → **Stage 3**(조립체 모드해석 & `enabled: true` 치수만 최적화) | `<part>.reduced.json`, `assembly.reduced.json`, `tuning_variables.yaml`, `reduced_assembly_modal.inp` (`MPC184`), `.csv`/`.json`/`.png` |
| **2.5** | **6종 Contact · Pilot Node · `RBE3` APDL 생성기** | `scripts/run_contact_builder.py`<br/>`src/reduced_model/contacts.py`<br/>`docs/CONTACT_GUIDE.md` | 빔–빔 / 빔–쉘 / 빔–솔리드 / 쉘–쉘 / 쉘–솔리드 / 솔리드–솔리드 Bonded Contact, Pilot Node(`TSHAP,PILO`, Deformable vs Rigid `KEYOPT(4)`), `RBE3`의 한글 주석 포함·검증 완료 APDL 생성 + SQLite 지식 DB 등록 | 검증된 APDL 스니펫(`.inp`), `docs/CONTACT_GUIDE.md` |
| **3** | **범용 LLM 가이드 3D 솔리드 자동 분할기 (Hex/Sweep용)** | `scripts/run_solid_decomposer.py`<br/>`src/decomposer/` | 복잡한 3D STEP/STP 형상을 Hex/MultiZone(Sweep) 메쉬 가능한 **최소 개수의 서브바디**로 자동 분할 (구멍 손상·슬리버 방지, 자동 롤백, Conformal 메쉬 검증) | 분할된 `SUB_01..N.step`, `decomposition_trace.json`, `pymechanical_decomposed_import.py`, 3D `.png` |
| **4** | **ANSYS 2026 R1 (`v261`) 지식 DB & 실시간 문법/API 검증기** | `src/knowledge/`<br/>`data/ansys_knowledge_v261.sqlite` | PyMAPDL 1,495개 + Mechanical `v261` 56,625개 심볼 FTS5 오프라인 검색, 사내 팁 저장, APDL/PyMechanical 오타·Enum·위상ID 실시간 감사, LLM RAG 컨텍스트 주입 | `ansys_knowledge_v261.sqlite` (단일 휴대용 DB, ~56 MB) |
| **5** | **MockMAPDL & MockMechanical 어댑터** | `src/mock_ansys/` | MacBook에서 ANSYS 라이선스 없이 APDL/PyMechanical 자동화 로직 실행, Gmsh 메쉬 연동, 선택 누수·단위 혼입·문법 오류 사전 감사 | `.inp` APDL 스크립트, `.py` PyMechanical 스크립트, `ValidationReport` |
| **6** | **형상 슬라이싱·Gmsh 메싱·PyVista 3D 검사 툴킷** | `src/geometry/`<br/>`src/visualization/` | CadQuery Z-슬라이싱, 다중 바디 Conformal 3D 메싱(`occ.fragment`), 선택된 절점/컴포넌트 3D PNG 스냅샷 렌더링 | `.step`, `.msh`, `MeshData`, 3D 확인용 `.png` |
| **7** | **오프라인 로컬 LLM 훅 (PolyStrata / Ollama)** | `src/llm_hooks/fallback.py` | 비정형 형상 판단을 로컬 LLM(**PolyStrata + Gemma 4 26B Q4** 기본, Ollama 선택)에 위임. 제한된 `candidate_actions` + 구조화 JSON + SQLite RAG 자동 첨부 | `GeometryDecisionResponse` |

---

## 3. 바로 써먹는 CLI 기능 사용법

> **실행 전 준비:** 프로젝트 루트(`/Users/yonghwaheo/Documents/antigravity/ansys_mock_auto`)에서 CadQuery/Gmsh/PyVista가 설치된 Conda 환경을 활성화한 뒤 실행합니다.
> ```bash
> cd /Users/yonghwaheo/Documents/antigravity/ansys_mock_auto
> conda activate <사용중인_conda_환경명>
> ```

---

### 기능 1: Z-평면 슬라이싱 & 질량 / CoG / 관성모멘트 텐서 추출기

임의의 `.step` 또는 `.stp` 파일을 지정한 Z 높이(mm)들로 자른 뒤, 전체 및 각 구간(Slice)의 **정확한 B-Rep 체적, 질량, 무게중심(CoG), 6성분 관성모멘트 텐서(CoG 기준 & 원점 `(0,0,0)` 기준), 주축 관성모멘트(`Ip1, Ip2, Ip3`)**를 산출합니다.

#### 실행 명령어

```bash
# 1) 내장 비대칭 샘플 모델(Z = 0..900 mm)로 바로 데모 실행
python scripts/run_z_slice_inertia.py --z-planes 50 150 500 700

# 2) 내 실제 CAD 파일(.step 또는 .stp)에 적용 (예: 알루미늄 2700 kg/m^3)
python scripts/run_z_slice_inertia.py \
  --step /path/to/your_model.stp \
  --z-planes 50 150 500 700 \
  --density 2700 \
  --output output/my_model_inertia

# 3) 3D PNG 렌더링 생략하고 빠르게 수치(CSV/JSON)만 추출
python scripts/run_z_slice_inertia.py \
  --step /path/to/your_model.step \
  --z-planes 100 300 600 \
  --no-snapshot
```

#### CLI 옵션 상세

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--step` | `None` (자동 생성) | 입력 `.step` / `.stp` 파일 경로 (mm 단위). 생략하면 0~900 mm 비대칭 타워 샘플 STEP 자동 생성 |
| `--z-planes` | `50 150 500 700` | 절단할 Z 좌표(mm) 목록 (공백 구분). 정렬되지 않거나 중복·범위 밖 값은 자동 정리됨 |
| `--density` | `7850.0` | 재료 밀도 (`kg/m³`). 내부적으로 `× 1e-12`하여 `tonne/mm³`로 변환 (강재 `7850`, 알루미늄 `2700`) |
| `--output` | `output/z_slice_inertia_demo` | 결과 저장 폴더 경로 |
| `--no-snapshot` | `False` | 지정 시 PyVista 3D 이미지 렌더링을 건너뜀 |

#### 생성되는 출력 파일 (`--output` 폴더 안)
- `slices_step/SLICE_01_Z0_to_50.step`, ... — 각 구간별로 절단된 개별 STEP 파일
- `slice_inertia_report.csv` — Excel에서 바로 열어볼 수 있는 24개 컬럼 표 (각 구간 + `TOTAL` 행 포함)
- `slice_inertia_report.json` — 프로그램 후처리용 전체 데이터 (`conservation` 보존오차 포함)
- `pymechanical_verify_slices.py` — 오프라인 ANSYS Mechanical 2026 R1에서 `Body.Mass`, `CentroidX/Y/Z`, `MomentOfInertiaIp1/2/3`를 교차 검증하는 `v261` 검증 완료 스크립트
- `z_slices_3d_check.png` — 구간별 색상 + 검은색 CoG 구체가 표시된 3D 확인 이미지

#### 관성모멘트 부호 규약 및 자동 보존법칙 검증
- **표준 역학 부호 규약 (OCCT & ANSYS 동일):**
  - $I_{xx} = \int (y^2+z^2)\,dm$, $I_{yy} = \int (x^2+z^2)\,dm$, $I_{zz} = \int (x^2+y^2)\,dm$
  - $I_{xy} = -\int xy\,dm$, $I_{xz} = -\int xz\,dm$, $I_{yz} = -\int yz\,dm$
- **자가 검증 (`ConservationCheck`):** 실행할 때마다 아래 3가지 물리 법칙을 자동 확인해 `PASS/FAIL`을 출력합니다.
  1. $\sum m_i = M_{\text{total}}$ (상대오차 $\le 10^{-5}$)
  2. $\frac{\sum m_i \mathbf{r}_i}{\sum m_i} = \mathbf{r}_{\text{total}}$ (절대오차 $\le 10^{-3}\text{ mm}$)
  3. $\sum \mathbf{I}_{\text{origin}, i} = \mathbf{I}_{\text{origin, total}}$ (6성분 모두 상대오차 $\le 10^{-5}$)

---

### 기능 1.5 (핵심 목표): 3단계 멀티 파트 빔+`MASS21` 축약 & Local LLM 보조 치수 최적화 (`scripts/run_reduced_pipeline.py`)

실제 복잡한 어셈블리는 **부품별 생성(Stage 1) → 다중 파트 조립 & 중앙 튜닝 시트(Stage 2) → 수동/Local LLM 보정 → 전체 조립체 모드해석 및 최적화(Stage 3)**로 분리해 작업합니다. *(단일 파트 원스톱 데모는 `scripts/run_beam_modal_updater.py`도 계속 지원합니다.)*

#### 3단계 실행 흐름 (복붙 예시)

```bash
# [빠른 체험] 2-파트 중공 원통(소형 러그 포함) + CP/COMBIN14 + Local LLM 보정 + Stage 3 전체 데모
python scripts/run_reduced_pipeline.py demo

# [Stage 1] 부품별로 STEP -> 파라메트릭 단면(CTUBE 등) + 실제 [min, max] 치수 바운드 추출 (모드해석 안 함)
python scripts/run_reduced_pipeline.py stage1 \
  --step outer_vessel.stp --part-name OUTER_VESSEL --z-planes 400 --section-type CTUBE \
  --output output/parts/outer_vessel.reduced.json

python scripts/run_reduced_pipeline.py stage1 \
  --step inner_barrel.stp --part-name INNER_BARREL --z-planes 400 --section-type CTUBE \
  --output output/parts/inner_barrel.reduced.json

# [Stage 2] 여러 파트를 조립(CP / RBE3 / MPC184 / RIGID_BEAM / COMBIN14) + 중앙 tuning_variables.yaml 생성
python scripts/run_reduced_pipeline.py stage2 \
  --parts output/parts/outer_vessel.reduced.json output/parts/inner_barrel.reduced.json \
  --name MY_VESSEL_ASM --connections connections.json --output output/asm

# [선택: Local LLM 자연어 편집] 작은 러그 바운드 보정 / 단면 타입 변경 / 튜닝 제외 / 연결 추가
# (오프라인 Windows 11에서 실제 PolyStrata Gemma 4 26B Q4 사용 시 --live-llm 추가!)
python scripts/run_reduced_pipeline.py llm-edit \
  --assembly output/asm/assembly.reduced.json \
  --tuning-sheet output/asm/tuning_variables.yaml \
  --instruction "OUTER_VESSEL SLICE_01은 작은 러그 때문에 외반경이 튀었으니 상한을 165로 줄이고 내경은 튜닝에서 제외해줘." \
  --live-llm

# [Stage 3] tuning_variables.yaml의 enabled: true 변수만 바운드 내에서 최적화 (또는 --eval-only로 수동값 1회 평가)
python scripts/run_reduced_pipeline.py stage3 \
  --assembly output/asm/assembly.reduced.json \
  --tuning-sheet output/asm/tuning_variables.yaml \
  --targets solid_target_modes.json \
  --output output/asm/stage3_out
```

#### 지원 단면 타입 & 실무 연결 요소
- **단면 타입 (네이티브 APDL `SECTYPE`/`SECDATA`):** `CTUBE` (`R_in, R_out`), `CSOLID` (`R_out`), `RECT` (`B, H`), `HREC` (`B, H, t`), `ASEC` (비정형 일반단면)
- **연결 요소:** `CP` (일치 절점 또는 `UX/UY/UZ` 선택 자유도 커플링), `RBE3` (1 Master ↔ 다중 Slave 보간), `MPC184` (원거리 6-DOF 강체, `NROTAT` 안전), `RIGID_BEAM` (고강성 대구경 무질량 빔), `COMBIN14` (6-DOF 스프링, 튜닝 변수 연동 가능)
- **중앙 튜닝 시트 (`tuning_variables.yaml`):** 모든 단면 치수와 튜닝 스프링 강성을 한 파일에 주석·경고와 함께 정리. 에디터에서 `enabled: false`로 바꾸면 튜닝에서 제외되고 `value`가 그대로 고정됨.

#### `connections.json` 실제 작성 예시 (Stage 2 `--connections` 입력용)

```json
{
  "connections": [
    {
      "connection_id": "LOWER_PIN_CP",
      "conn_type": "CP",
      "node_a": {"part_name": "OUTER_VESSEL", "z_mm": 100.0},
      "node_b": {"part_name": "INNER_BARREL", "z_mm": 100.0},
      "dofs": ["UX", "UY", "UZ"],
      "note": "병진 3자유도만 CP 커플링 (회전은 핀 조인트처럼 자유)"
    },
    {
      "connection_id": "MID_SPRING_GUIDE",
      "conn_type": "COMBIN14",
      "node_a": {"part_name": "OUTER_VESSEL", "z_mm": 400.0},
      "node_b": {"part_name": "INNER_BARREL", "z_mm": 400.0},
      "stiffness": {"kx": 200000.0, "ky": 200000.0},
      "tunable_scale_bounds": [0.2, 5.0],
      "note": "0.2~5배 범위로 tuning_variables.yaml에 자동 등록되는 탄성 스프링"
    },
    {
      "connection_id": "REMOTE_RIGID_MPC",
      "conn_type": "MPC184",
      "node_a": {"part_name": "OUTER_VESSEL", "z_mm": 700.0},
      "node_b": {"part_name": "INNER_BARREL", "z_mm": 700.0}
    },
    {
      "connection_id": "TOP_RBE3_LINK",
      "conn_type": "RBE3",
      "node_a": {"part_name": "INNER_BARREL", "z_mm": 750.0},
      "slave_nodes": [
        {"part_name": "OUTER_VESSEL", "z_mm": 400.0, "weight": 0.5},
        {"part_name": "OUTER_VESSEL", "z_mm": 800.0, "weight": 0.5}
      ],
      "dofs": ["UX", "UY", "UZ"]
    }
  ],
  "boundary_conditions": [
    {
      "bc_id": "VESSEL_BASE_FIX",
      "target": {"part_name": "OUTER_VESSEL", "z_mm": 0.0},
      "dofs": ["UX", "UY", "UZ", "ROTX", "ROTY", "ROTZ"]
    }
  ]
}
```
*(고강성 대구경 무질량 빔으로 연결하려면 `"conn_type": "RIGID_BEAM"`을 사용하고 필요 시 `"rigid_beam_ex_mpa": 2.1e9, "rigid_beam_radius_mm": 200.0`을 지정합니다.)*

---

### (단일 파트 원스톱 버전) `scripts/run_beam_modal_updater.py`

오프라인 PC의 3D 솔리드 모드해석에서 얻은 **주요 모드(고유진동수 + 방향별 유효질량비)**를 입력하면, 아래 절차로 자유도 축약 빔 모델을 자동 생성하고 단면 강성을 최적화합니다:
1. STEP 모델을 Z-평면들로 잘라 구간별 **질량·CoG·6성분 관성텐서**와 초기 단면(`A, Iyy, Izz, J`)을 자동 추출.
2. **질량–강성 분리:** 기본값 `beam_density_zero=True`로 빔 밀도를 `DENS = 0`으로 두고, 각 구간의 질량/관성을 중간 절점에 `MASS21`(+주축 정렬 `LOCAL`/`NROTAT` + 편심 강체연결 `CERIG`)로 배치. (필요 시 `--use-beam-density`로 빔 자체 밀도 포함 가능)
3. **모드 교차(Mode Switching) 방어 최적화:** 재료(`E, ν`)와 질량(`MASS21`)은 100% 고정한 채, Hungarian 1:1 매칭 + `Powell` → `L-BFGS-B` 2단계 최적화로 구간별 단면 계수(`k_Iyy, k_Izz, k_J, k_A`)만 자동 튜닝.
4. 오프라인 ANSYS에서 바로 돌릴 수 있는 `reduced_beam_modal.inp` (`BEAM188` + `MASS21` + `CERIG` + 선택적 `COMBIN14` 스프링 + `ANTYPE,MODAL`)를 생성하고 `MockMAPDL`로 전수 검증. *(원판/쉘 요소 자동 치환은 후속 단계로 예정)*

#### 실행 명령어

```bash
# 1) 내장 비대칭 900 mm 타워 + 시프트된 타겟 모드로 데모 실행
python scripts/run_beam_modal_updater.py

# 2) 실제 STEP/STP + 오프라인 솔리드 주요모드 JSON 파일로 단면 강성 최적화
python scripts/run_beam_modal_updater.py \
  --step /path/to/your_model.stp \
  --z-planes 50 150 500 700 \
  --targets /path/to/target_modes.json \
  --density 7850 \
  --youngs-modulus 210000 \
  --output output/my_beam_update
```

#### 타겟 주요모드 JSON 형식 (`target_modes.json`)

```json
{
  "target_modes": [
    {"target_id": "SOLID_M1_Y", "freq_hz": 249.40, "eff_mass_ratio_x": 0.00, "eff_mass_ratio_y": 0.41, "eff_mass_ratio_z": 0.00},
    {"target_id": "SOLID_M2_X", "freq_hz": 391.73, "eff_mass_ratio_x": 0.41, "eff_mass_ratio_y": 0.00, "eff_mass_ratio_z": 0.00}
  ]
}
```
*(유효질량비는 `0.41`처럼 비율로 넣어도 되고, `41.0`처럼 %로 넣어도 자동 정규화됩니다.)*

#### CLI 옵션 상세

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--step` | `None` (자동 생성) | 입력 `.step` / `.stp` 파일 경로 (mm) |
| `--z-planes` | `50 150 500 700` | 빔 구간 분할 Z 좌표 목록 (mm) |
| `--targets` | `None` (데모 자동 생성) | 오프라인 솔리드 주요모드 JSON 파일 경로 |
| `--density` / `--youngs-modulus` / `--poissons-ratio` | `7850` / `210000` / `0.3` | 원본 재료 물성 (최적화 동안 고정됨) |
| `--use-beam-density` | `False` (`DENS=0` 기본) | 켜면 빔 자체 밀도(`DENS > 0`)를 포함 |
| `--spine-mode` | `global_cog` | 빔 축 XY 배치 (`global_cog`, `origin`, `slice_cog`) |
| `--scale-min` / `--scale-max` | `0.15` / `5.0` | 단면 스케일 팩터 허용 상하한 |
| `--output` | `output/beam_modal_updater_demo` | 결과 저장 폴더 (`reduced_beam_modal.inp`, `.csv`, `.json`, `.png`) |

---

### 기능 2: 범용 LLM 가이드 3D 솔리드 자동 분할기 (Hex / Sweep 메쉬용)

복잡한 3D 솔리드(단차, 측면 보스, 서로 직교하는 다축 구멍 등)를 **특정 형상 하드코딩 없이** 분석하여, ANSYS Mechanical의 **Sweep / MultiZone Hex 메쉬**가 가능한 **최소 개수의 서브바디**로 반복 분할합니다.

#### 실행 명령어

```bash
# 1) 내장 복합 형상 데모(단차 베이스 + 오프셋 기둥 + 측면 보스 + Z관통홀 + Y교차홀)로 테스트
python scripts/run_solid_decomposer.py

# 2) 임의의 실제 STEP/STP 모델 분할 (MacBook Mock 정책 모드)
python scripts/run_solid_decomposer.py \
  --step /path/to/complex_part.stp \
  --output output/my_decomp \
  --max-cuts 10 \
  --min-thickness 3.0

# 3) 오프라인 Windows 11에서 로컬 PolyStrata (Gemma 4 26B Q4)를 직접 호출해 분할
python scripts/run_solid_decomposer.py \
  --step C:\models\complex_part.stp \
  --output output\my_decomp \
  --live-llm
```

#### CLI 옵션 상세

| 옵션 | 기본값 | 설명 |
|---|---|---|
| `--step` | `None` (자동 생성) | 입력 `.step` / `.stp` 파일 경로. 생략 시 4가지 메쉬 난제가 결합된 복합 파트 자동 생성 |
| `--output` | `output/solid_decomposer_demo` | 결과 저장 폴더 |
| `--max-cuts` | `10` | 허용할 최대 누적 절단 횟수 |
| `--min-thickness` | `3.0` | 슬리버(sliver, 얇은 조각)로 간주할 최소 두께 기준 (mm) |
| `--live-llm` | `False` | 켜면 `MockLLMHook` 대신 실제 오프라인 `PolyStrataLLMHook` (Gemma 4 26B Q4) 사용 |

#### 내부 동작 파이프라인 (어떻게 텍스트 전용 LLM으로 3D를 자르는가?)
1. **Sweepability 수학적 판정 (`evaluator.py`):**
   - 모든 내부 구멍(`detect_holes`)이 후보 스윕 축과 평행한가?
   - 스윕 축에 수직인 오목 모서리(Concave/Reflex Edge, `detect_concave_edges`)가 없는가?
   - 축 방향 15%, 50%, 85% 단면적이 일정(오차 $\le 2\%$)하고 슬리버가 아닌가?
2. **후보 절단면 추출 + What-If 룩어헤드 (`extractor.py`):**
   - 오목 모서리 인접 평면, 내부 평면, 서로 다른 축의 구멍 사이 분리 평면을 수집해 후보 `P01..Pk` 생성.
   - 각 후보를 실제로 미리 잘라보며 **구멍 축방향 손상(`damages_holes`) vs 구멍 수직 절단(`transverse_cuts_holes`)** 구분, 슬리버/초소형 조각 여부, 그리고 최종 예상 바디 수(`estimated_final_bodies`)를 계산해 **최소 분할 원칙(Parsimony Principle)** 순으로 정리.
3. **LLM 의사결정 (`planner.py`):**
   - 텍스트 전용 Gemma 4 26B Q4가 잘 판단하도록 압축된 `SemanticGeometryDigest` JSON과 `candidate_actions = ["P01", ..., "STOP"]`만 전달해 **하나의 ID만 선택**하게 함.
4. **결정론적 절단 & 자동 롤백:**
   - CadQuery로 정확히 절단 후 체적 보존(상대오차 $\le 10^{-3}$) 및 B-Rep 유효성 검사. 실패 시 자동 롤백하고 실패 원인을 `error_context`에 담아 재시도(최대 3회).
5. **최종 검증:**
   - 모든 서브바디에 대해 **Gmsh Conformal 3D 메쉬** 생성 성공 여부 검증 + **ANSYS 2026 R1 PyMechanical MultiZone 임포트 스크립트** 생성 및 `v261` 검증 + PyVista 3D PNG 렌더링.

#### 생성되는 출력 파일 (`--output` 폴더 안)
- `sub_bodies_step/SUB_01.step`, `SUB_02.step`, ... — 분할된 최종 서브바디 STEP 파일들
- `decomposition_trace.json` — 매 스텝마다 어떤 평면을 왜 선택했는지 기록한 의사결정 감사 로그 + 최종 Sweepability 리포트
- `pymechanical_decomposed_import.py` — ANSYS 2026 R1에서 모든 서브바디를 불러와 `MultiZone` 메쉬를 적용하는 검증 완료 스크립트
- `decomposition_3d_check.png` — 서브바디별 색상과 `[SWEEP:Z]` / `[SWEEP:Y]` 배지가 표시된 3D 이미지

---

### 기능 3: 오프라인 ANSYS 2026 R1 (`v261`) 지식 DB & 실시간 검증기

인터넷이 끊긴 환경에서도 ANSYS 공식 API를 검색하고, 스크립트의 오타나 잘못된 Enum을 실시간으로 잡아내는 모듈입니다.

#### 현재 구축된 DB 현황 (`data/ansys_knowledge_v261.sqlite`)
- **대상 버전:** ANSYS `2026R1` (`v261`, `ansys-mapdl-core 0.74.1`)
- **인덱싱 규모:**
  - PyMAPDL 명령어: **1,495개** (`mapdl_commands`)
  - PyMechanical `v261` 클래스·메서드·프로퍼티·Enum: **56,625개** (`mechanical_symbols`)
  - SQLite FTS5 전문검색 인덱스: **58,120행** (`api_fts`)

#### DB 재빌드 및 Python 사용 예시

```bash
# DB를 새로 빌드/갱신하고 싶을 때 (Python stdlib sqlite3만 사용)
python -m src.knowledge.db_builder
```

```python
from src.knowledge import AnsysKnowledgeBase

kb = AnsysKnowledgeBase()  # 기본: data/ansys_knowledge_v261.sqlite

# 1) 전문 검색 (BM25 랭킹)
hits = kb.search("FixedSupport Location", source="mechanical", limit=5)
for h in hits:
    print(h.source, h.symbol, h.signature, "-", h.summary)

# 2) 정확한 MAPDL 명령어 시그니처 조회
print(kb.get_mapdl_command("NSEL"))

# 3) Mechanical v261 Enum/클래스 멤버 존재 여부 확인
assert kb.has_mechanical_member("GeometryDefineByType", "Worksheet")

# 4) 사내 오프라인 트러블슈팅 팁 영구 저장 (FTS5 자동 색인됨!)
kb.add_custom_note(
    category="offline_tip",
    title="2026R1 License Timeout",
    content="Windows 11 사내망에서는 ANSYSLMD_LICENSE_FILE 포트 확인 필요.",
    tags="license,2026r1,windows11",
)

# 5) 로컬 LLM 프롬프트용 소량 RAG 컨텍스트 생성
rag_text = kb.format_context_for_llm("NSEL selects nodes", source="mapdl", limit=4)
```

---

## 4. 파이썬 개발자용 핵심 툴킷 API 레퍼런스

새로운 자동화 워크플로우를 작성할 때 아래 공용 모듈들을 조합해서 사용합니다.

### 4.1 형상 슬라이싱 & 메싱 (`src/geometry/`)
- **`slice_solid_by_z(target, z_planes, tol=GEOM_TOL) -> list[SliceResult]`**  
  바운딩 박스 기반 슬래브 교차 연산으로 위상 ID 없이 Z-절단.
- **`slice_solid_equal_z(target, num_slices, tol=GEOM_TOL) -> list[SliceResult]`**  
  Z 높이를 균등 `num_slices`층으로 분할.
- **`export_step(target, output_path) -> Path`**  
  CadQuery `Workplane`/`Shape`를 mm 단위 STEP 파일로 저장.
- **`mesh_cadquery_shapes(targets, mesh_size_min=2.0, mesh_size_max=10.0, conformal=True, dim=3, output_msh_path=None) -> MeshData`**  
  CadQuery 형상(단일 또는 다중 `SliceResult`/바디)을 Gmsh로 3D 메싱. `conformal=True`이면 다중 바디 경계면에 `gmsh.model.occ.fragment`를 적용해 절점을 공유시킴.
- **`mesh_step_files(step_paths, ...)`** — STEP 파일 목록을 직접 Gmsh로 메싱.
- **`filter_nodes_by_geometry(mesh, x_range=None, y_range=None, z_range=None, tol=GEOM_TOL) -> set[int]`** — 좌표 범위로 절점 ID 필터링.

### 4.2 MockMAPDL (`src/mock_ansys/mock_mapdl.py`)
```python
from src.mock_ansys import create_mapdl, select_nodes_by_z, select_nodes_by_bbox
from src.visualization import render_selection_snapshot

mapdl = create_mapdl()          # config.USE_MOCK=True면 MockMAPDL, False면 실제 launch_mapdl()
mapdl.load_mesh(mesh)           # MeshData 로드 (Mock 전용; 실제 MAPDL에서는 CDREAD/IMPORT 사용)

mapdl.prep7()
mapdl.et(1, "SOLID187")
mapdl.mp("EX", 1, 210000.0)     # MPa (Pa나 GPa 입력 시 validate()에서 경고!)
mapdl.mp("PRXY", 1, 0.3)
mapdl.mp("DENS", 1, 7.85e-9)    # tonne/mm^3

# 기하학적 선택 래퍼 (실제 PyMAPDL과 100% 공용)
select_nodes_by_z(mapdl, z_min=0.0, z_max=0.0, component_name="BASE_FIX")
select_nodes_by_z(mapdl, z_min=40.0, z_max=40.0, component_name="TOP_LOAD")

mapdl.solu()
mapdl.cmsel("S", "BASE_FIX")
mapdl.d("ALL", "ALL", 0.0)
mapdl.cmsel("S", "TOP_LOAD")
mapdl.sf("ALL", "PRES", 5.0)    # MPa
mapdl.allsel()                  # 생략하면 validate()가 Selection Leak ERROR 검출!
mapdl.solve()
mapdl.finish()

report = mapdl.validate()       # errors / warnings 감사
print(report.summary())
mapdl.export_apdl_script("output/job.inp")
render_selection_snapshot(mapdl, "output/check.png")
```
- **특징:** `MockMAPDL`은 직접 구현된 명령 외에 `__getattr__` 동적 프록시를 통해 **공식 PyMAPDL 1,495개 메서드 전부**(예: `mapdl.antype("STATIC")`, `mapdl.esize(5.0)`)의 시그니처를 실시간 검증하며, 오타 시 비슷한 명령어를 추천합니다.

### 4.3 MockMechanical (`src/mock_ansys/mock_mechanical.py`)
```python
from src.mock_ansys import create_mechanical

mech = create_mechanical()      # USE_MOCK=False면 실제 launch_mechanical()
mech.import_geometry("model.step", mesh_data=mesh)  # mesh_data 바인딩 시 실제 절점 매칭 검증!
mech.create_named_selection("BOTTOM_FIX", z_range=(0.0, 0.0))
mech.create_named_selection("TOP_LOAD", z_range=(30.0, 30.0))
mech.set_mesh_size(6.0, method="Tetrahedrons")
mech.add_material("Structural Steel", youngs_modulus_mpa=210000.0, poissons_ratio=0.3)
mech.add_fixed_support("BOTTOM_FIX")
mech.add_force("TOP_LOAD", vector_n=(0.0, 0.0, -500.0))
mech.solve()

report = mech.validate()        # Python 문법 + v261 Enum/API + .Ids 하드코딩 금지 감사
mech.export_script_log("output/pymechanical_workflow.py")
```

### 4.4 오프라인 로컬 LLM 훅 (`src/llm_hooks/fallback.py`)
```python
from src.llm_hooks import GeometryDecisionRequest, create_llm_hook

llm = create_llm_hook()  # USE_MOCK=True -> MockLLMHook | False -> PolyStrataLLMHook (기본)
decision = llm.decide(
    GeometryDecisionRequest(
        task="choose_mesh_strategy",
        geometry_summary={"thin_wall_mm": 0.8, "aspect_ratio": 15.0},
        candidate_actions=["SWEEP_HEX", "TET_REFINED", "SHELL_MIDSURFACE"],
    )
)
print(decision.selected_action, decision.rationale, decision.source)
```
- `PolyStrataLLMHook`은 **Python 표준 라이브러리(`urllib`)만 사용**하며, Gemma 4의 `<thought>...</thought>` 블록이나 ```` ```json ```` 코드 펜스가 섞여 나와도 안전하게 JSON을 파싱하고, `candidate_actions` 밖의 엉뚱한 액션을 반환하면 즉시 예외를 발생시킵니다.

---

## 5. 환경 설정 (`config.py`) 및 환경변수 총정리

코드 수정 없이 환경변수로도 런타임 설정을 덮어쓸 수 있습니다.

| 설정 항목 (`config.py`) | 환경변수 | 기본값 | 설명 |
|---|---|---|---|
| `USE_MOCK` | `ANSYS_USE_MOCK` | `True` (`"true"`) | 전체 기본 스위치 (`False` 설정 시 ANSYS + LLM 모두 실전 연결) |
| `USE_MOCK_ANSYS` | `ANSYS_USE_MOCK_ANSYS` | `None` (`USE_MOCK` 상속) | **ANSYS 전용 독립 스위치** (`false` 시 실제 PyMAPDL/PyMechanical만 연결) |
| `USE_MOCK_LLM` | `ANSYS_USE_MOCK_LLM` | `None` (`USE_MOCK` 상속) | **LLM 전용 독립 스위치** (`false` 시 실제 PolyStrata Gemma 4 26B Q4만 연결) |
| `UNIT_SYSTEM` | — | `"mm-tonne-s-N-MPa"` | 전 구간 표준 단위계 |
| `GEOM_TOL` | — | `1e-4` | 기하학적 선택 기본 공차 (mm) |
| `ANSYS_VERSION` | — | `"2026R1"` | 대상 ANSYS 버전 |
| `ANSYS_STUB_VERSION` | — | `"v261"` | Mechanical 스텁 및 SQLite DB 버전 (`ansys.mechanical.stubs.v261`) |
| `KNOWLEDGE_DB_PATH` | — | `data/ansys_knowledge_v261.sqlite` | 오프라인 지식 DB 경로 |
| `LLM_PROVIDER` | `ANSYS_LLM_PROVIDER` | `"polystrata"` | 로컬 LLM 백엔드 (`"polystrata"` 또는 `"ollama"`) |
| `POLYSTRATA_BASE_URL` | `POLYSTRATA_BASE_URL` | `"http://127.0.0.1:8080/v1"` | PolyStrata OpenAI 호환 API 주소 |
| `POLYSTRATA_API_KEY` | `POLYSTRATA_API_KEY` | `"polystrata-local"` | 로컬 인증 키 |
| `POLYSTRATA_MODEL` | `POLYSTRATA_MODEL` | `"gemma4-26b-q4"` | 오프라인 양자화 모델 ID |
| `OLLAMA_BASE_URL` | `OLLAMA_BASE_URL` | `"http://127.0.0.1:11434"` | (선택) Ollama 서버 주소 |
| `OLLAMA_MODEL` | `OLLAMA_MODEL` | `"qwen2.5-coder:14b"` | (선택) Ollama 모델명 |
| — | `PYVISTA_OFF_SCREEN` | `"true"` (`conftest.py`) | 헤드리스 환경에서 PyVista GUI 창 멈춤 방지 |

---

## 6. 오프라인 Windows 11 사내 PC 반입 및 실전 작업 순서 (Step 0 ~ Step 6)

### 6.1 반입할 파일/폴더 목록
- `config.py`, `src/`, `scripts/`, `data/ansys_knowledge_v261.sqlite` (~56 MB), `docs/` (`USER_MANUAL.md`, `USER_MANUAL.html`, `LOCAL_LLM_PROMPT.md`, `CONTACT_GUIDE.md`), `tests/`

### 6.1.5 오프라인 Windows 11 필수 / 선택 패키지 매트릭스 (중요!)

오프라인 PC에 **모든 패키지가 깔려 있을 필요는 없습니다.** 용도에 따라 필요한 패키지가 다릅니다:

| 패키지 | 필요 여부 | 사용 기능 | 안 깔려 있을 때 동작 여부 |
|---|---|---|---|
| **Python 3.10+ 표준 라이브러리** (`sqlite3`, `urllib`, `json`, `csv`, `ast`) | **필수** | `run_contact_builder.py`, `PolyStrataLLMHook`, SQLite 지식 DB, `tuning_variables.yaml` 읽기/쓰기 | — |
| **`numpy` + `scipy`** | **핵심 필수** | `Stage 2` 조립, `Stage 3` 모드해석 & 치수 최적화, `llm-edit`, `run_beam_modal_updater.py` | Stage 2/3 실행 불가 |
| **`cadquery`** (OCCT 포함) | **STEP 입력 시 필수** | `Stage 1` (STEP 슬라이싱·질량·단면 스캔), `run_z_slice_inertia.py`, `run_solid_decomposer.py` | STEP 읽기 불가 (단, 이미 생성된 `.reduced.json`으로 Stage 2/3·Contact·LLM은 동작) |
| **`pyvista`** | **선택 (없어도 됨)** | 3D 확인용 `.png` 스냅샷 렌더링 | **`--no-snapshot` 붙이면 100% 정상 동작!** |
| **`gmsh` (`python-gmsh`)** | **선택 (없어도 됨)** | `run_solid_decomposer.py`의 Conformal 메쉬 검증 & 일부 3D PNG 실루엣 | **`--no-snapshot` 시 Stage 1/2/3 · Z-슬라이싱 · Contact 100% 정상 동작!** |
| **`ansys-mapdl-core` / `ansys-mechanical-core`** (**PyAnsys**) | **선택 (원격 직접 실행 시만 필요)** | `--live-ansys` 또는 `USE_MOCK_ANSYS=False`로 Python에서 ANSYS를 **직접 실행**할 때만 필요 | **없어도 100% 정상 동작!** `data/ansys_knowledge_v261.sqlite` 자동 폴백으로 문법 검증된 `.inp`/`.py`를 생성 → 기존 ANSYS GUI에서 `/INPUT`으로 수동 투입! |
| **`PyYAML`** | **선택 (없어도 됨)** | `tuning_variables.yaml` 파싱 | **없어도 내장 표준 라이브러리 파서로 100% 동작!** |

- **추천 실전 최소 조합 (APDL `.inp` 생성 → ANSYS GUI `/INPUT` 투입):** `Python 3.10+` + `cadquery` + `numpy` + `scipy` + `data/ansys_knowledge_v261.sqlite`
- **완전 자동 실행 조합 (Python → ANSYS 원격 제어):** 위 조합 + `ansys-mapdl-core` (+ 필요 시 `ansys-mechanical-core`)
- **Contact/Pilot/RBE3 스니펫 & PolyStrata RAG만 쓸 때:** **순수 Python 3.10+만 (외부 패키지 0개!)**

### 6.2 사내 오프라인 PC 현장 작업 순서 (Step 0 ~ Step 6)

1. **Step 0 — 최초 1회 환경 확인 (PowerShell):**
   ```powershell
   cd C:\work\ansys_mock_auto
   # 필수 패키지 3개 확인 (pyvista/gmsh 없어도 --no-snapshot 붙이면 전부 동작)
   python -c "import cadquery, numpy, scipy; print('OK')"

   # PolyStrata(Gemma 4 26B Q4)를 쓸 때만 지정 (모델명은 사내 서버 표시명과 일치시킬 것)
   $env:POLYSTRATA_BASE_URL = "http://127.0.0.1:8080/v1"
   $env:POLYSTRATA_MODEL = "gemma4-26b-q4"
   ```
   *(채팅 UI에서 PolyStrata에게 사용법을 묻고 싶을 때는 `docs/LOCAL_LLM_PROMPT.md`의 `PROMPT START ~ END` 구간을 시스템 프롬프트에 붙여넣고 질문하세요.)*

2. **Step 1 — 원래 쓰던 ANSYS / CAD에서 입력 2종 준비:**
   - 빔으로 치환할 부품들을 파트별 `.stp` (`mm` 단위)로 내보내기 (예: `cad\outer_vessel.stp`, `cad\inner_barrel.stp`).
   - 기존 3D 솔리드 모드해석의 주요 모드(주파수 Hz + X/Y/Z 유효질량비)를 `work\target_modes.json`에 기록.

3. **Step 2 — Stage 1: 부품별로 하나씩 빔 파트 JSON 뽑기 (아직 해석 안 함):**
   ```powershell
   python scripts\run_reduced_pipeline.py stage1 `
     --step cad\outer_vessel.stp --part-name OUTER_VESSEL `
     --z-planes 400 700 --section-type CTUBE --density 7850 --youngs-modulus 210000 `
     --output work\parts\outer.reduced.json

   python scripts\run_reduced_pipeline.py stage1 `
     --step cad\inner_barrel.stp --part-name INNER_BARREL `
     --z-planes 400 --section-type CTUBE --density 7850 --youngs-modulus 210000 `
     --output work\parts\inner.reduced.json
   ```
   *(터미널 출력에서 각 구간의 `R_in`/`R_out` 바운드와 `[소형 돌출부/러그 의심]` 경고를 확인합니다.)*

4. **Step 3 — Stage 2: 파트 합치기 + 연결 조건 + 중앙 `tuning_variables.yaml` 생성:**
   - `work\connections.json`에 파트 간 연결(`CP`, `RBE3`, `MPC184`, `RIGID_BEAM`, `COMBIN14`)과 경계조건 작성.
   ```powershell
   python scripts\run_reduced_pipeline.py stage2 `
     --parts work\parts\outer.reduced.json work\parts\inner.reduced.json `
     --name MY_ASM --connections work\connections.json `
     --output work\asm --no-snapshot
   ```

5. **Step 4 — 튜닝 시트 다듬기 (메모장 직접 수정 OR Local LLM `llm-edit`):**
   - **직접 수정:** `work\asm\tuning_variables.yaml`에서 러그로 튄 `bounds`를 고치거나, 고정할 변수를 `enabled: false`로 변경.
   - **Local LLM 자연어 수정:**
     ```powershell
     python scripts\run_reduced_pipeline.py llm-edit `
       --assembly work\asm\assembly.reduced.json `
       --tuning-sheet work\asm\tuning_variables.yaml `
       --instruction "OUTER_VESSEL SLICE_01은 작은 러그 때문에 외반경이 튀었으니 상한을 165로 줄이고 내경은 튜닝에서 제외해줘." `
       --live-llm
     ```

6. **Step 5 — Stage 3: 모드해석 & 치수 최적화 → 최종 APDL(`.inp`) 생성:**
   ```powershell
   # (선택) 수동 입력값으로 오차만 먼저 1회 확인: --eval-only 추가
   python scripts\run_reduced_pipeline.py stage3 `
     --assembly work\asm\assembly.reduced.json `
     --tuning-sheet work\asm\tuning_variables.yaml `
     --targets work\target_modes.json `
     --output work\stage3 --eval-only --no-snapshot

   # 자동 최적화 실행 (enabled: true 변수만 바운드 내 튜닝 -> reduced_assembly_modal.inp 생성)
   python scripts\run_reduced_pipeline.py stage3 `
     --assembly work\asm\assembly.reduced.json `
     --tuning-sheet work\asm\tuning_variables.yaml `
     --targets work\target_modes.json `
     --output work\stage3 --no-snapshot
   ```

7. **Step 6 — 오프라인 실제 ANSYS에 최종 투입 및 확인:**
   - 생성된 `work\stage3\reduced_assembly_modal.inp`를 ANSYS MAPDL에서 `/INPUT,reduced_assembly_modal,inp`로 실행(또는 Step 5 명령에 `--live-ansys` 추가 / Workbench Mechanical Commands APDL 삽입)해 실제 ANSYS 고유진동수·유효질량을 최종 확인합니다.
   - 필요 시 Step 4로 돌아가 `tuning_variables.yaml`을 미세 조정 후 Step 5를 재실행합니다.
   - *(PyMechanical 스크립트 `pymechanical_*.py`는 ANSYS Mechanical 2026 R1 Scripting 콘솔 또는 `mechanical.run_python_script_from_file(...)`로 실행합니다.)*

---

## 7. 테스트 실행 가이드 (`pytest`)

기능을 수정하거나 새 워크플로우를 추가한 뒤 반드시 아래 명령어로 회귀 테스트를 통과시켜야 합니다.

```bash
PYVISTA_OFF_SCREEN=true pytest -v
```

| 테스트 파일 | 검증 내용 |
|---|---|
| `tests/test_smoke.py` | CadQuery 균등 Z-슬라이싱, `MockMAPDL` 기본 상태/명령 로그, `MockMechanical` 위상 ID 차단, LLM 훅 팩토리 및 `<thought>`+JSON 파서 |
| `tests/test_toolkit_e2e.py` | CadQuery → Z-슬라이싱 → Gmsh Conformal 메쉬 → `MockMAPDL` 정적 해석 → PyVista PNG E2E, 오프라인 버그 탐지(Pa 혼입·빈 선택·선택 누수), `MockMechanical` E2E & `.Ids` 감사 |
| `tests/test_knowledge_and_validators.py` | `ansys_knowledge_v261.sqlite` 빌드·FTS5 검색·커스텀 노트, `MapdlApiValidator` 1,495개 명령·오타 추천, `MechanicalScriptValidator` 문법·v261 Enum·API 검증 |
| `tests/test_z_slice_inertia.py` | 오프셋 직육면체 해석해(Closed-form) 정밀 대조, 비대칭 타워 `Z=[50, 150, 500, 700]` 절단 & 질량/CoG/원점관성텐서 보존법칙 검증, `.stp` 확장자·비정렬 평면·알루미늄 밀도 테스트 |
| `tests/test_beam_modal_updater.py` | 외팔보 끝단질량 4축(X/Y/Z/비틀림) 해석해 & 유효질량 합 `1.0` 보존 검증, `DENS=0` 질량 불변 토글, Mode Switching 타겟 주요모드 최적화(`<1.5%` 오차) + APDL `CSYS/LOCAL/NROTAT` 검증, `COMBIN14` 스프링 검증 |
| `tests/test_staged_assembly_pipeline.py` | `USE_MOCK_ANSYS`/`USE_MOCK_LLM` 독립 스위치, Stage 1 `CTUBE` 다점 스캔 & 소형 러그 이상치 경고, Stage 2 2-파트 조립(`CP`/`RBE3`/`MPC184`/`RIGID_BEAM`/`COMBIN14`) & YAML 라운드트립, Local LLM 자연어 패치, Stage 3 고정변수 불변 & 치수 최적화 + APDL 검증 |
| `tests/test_contacts_and_pilot.py` | 6종 Contact Pair(`beam/shell/solid` 조합) `MockMAPDL` 검증, `CONTA174` vs `CONTA175` Pilot Node 공식 `KEYOPT(4)` 검증, `TARGE170` DOF 마스크, `RBE3` 및 SQLite 지식 DB RAG 검색 검증 |
| `tests/test_solid_decomposer.py` | 단일 Z-홀 판재(0회 절단 통과), 복합 다중특징 파트(2회 절단→3바디 100% Sweepable, 구멍 무손상, Gmsh Conformal 메쉬, PyMechanical v261 통과), `SemanticGeometryDigest` & `STOP` 액션 준수 |

---

## 8. 프로젝트 디렉토리 맵 (AI 에이전트 빠른 색인)

```text
ansys_mock_auto/
├── AGENTS.md / GEMINI.md / CLAUDE.md   # 에이전트 공통 규칙 및 협업 프로토콜
├── config.py                           # USE_MOCK, 단위계, 경로, ANSYS/LLM 설정
├── docs/
│   ├── USER_MANUAL.md                  # ★ 공식 마스터 매뉴얼 (본 문서)
│   ├── USER_MANUAL.html                # ★ 브라우저용 오프라인 인터랙티브 가이드
│   ├── LOCAL_LLM_PROMPT.md             # ★ PolyStrata(Gemma 4 26B Q4) 채팅용 초경량 프롬프트
│   └── CONTACT_GUIDE.md                # ★ 6종 Contact · Pilot Node · RBE3 실전 가이드
├── data/
│   └── ansys_knowledge_v261.sqlite     # ANSYS 2026 R1 (v261) FTS5 지식 DB (PyAnsys 미설치 시 검증 폴백 겸용)
├── scripts/
│   ├── run_z_slice_inertia.py          # [CLI] Z-슬라이싱 & 질량/CoG/관성텐서 추출
│   ├── run_reduced_pipeline.py         # [CLI] ★ 3단계 멀티 파트 빔+MASS21 축약 & LLM 편집 & 최적화
│   ├── run_contact_builder.py          # [CLI] 6종 Contact · Pilot Node · RBE3 APDL 생성 (외부 패키지 0개)
│   ├── run_beam_modal_updater.py       # [CLI] 단일 파트 원스톱 빔 축약 & 모드 매칭 최적화
│   └── run_solid_decomposer.py         # [CLI] LLM 가이드 3D 솔리드 자동 분할
├── src/
│   ├── geometry/
│   │   ├── slicer.py                   # 바운딩 박스 기반 Z-슬라이싱 & STEP 출력
│   │   └── mesher.py                   # CadQuery/STEP -> Gmsh 3D/Conformal 메쉬 (gmsh 지연 임포트)
│   ├── reduced_model/
│   │   ├── models.py                   # StickBeamModel, TargetMode, SpringSpec 등 데이터 모델
│   │   ├── sections.py                 # 파라메트릭 단면(CTUBE/CSOLID/RECT/HREC/ASEC) & 다점 스캔/러그 경고
│   │   ├── stage1_part.py              # Stage 1 파트 빌더 (<part>.reduced.json)
│   │   ├── stage2_assembly.py          # Stage 2 멀티 파트 조립(CP/RBE3/MPC184/RIGID_BEAM/COMBIN14) & YAML 시트
│   │   ├── llm_assistant.py            # Local LLM 자연어 패치 어시스턴트 (PolyStrata/Mock)
│   │   ├── stage3_updater.py           # Stage 3 SVD Nullspace 조립체 솔버, 치수 최적화 & MPC184 APDL
│   │   ├── contacts.py                 # 6종 Bonded Contact · Pilot Node(TSHAP,PILO) · RBE3 생성기 & KB 노트
│   │   ├── extractor.py                # 단일 파트 STEP -> Mass/CoG/관성 + 초기 ASEC 추출
│   │   ├── solver.py                   # 3D Timoshenko 빔 + 6-DOF MASS21(CoG 오프셋) + COMBIN14 솔버
│   │   ├── optimizer.py                # Hungarian 모드교차 방어 매칭 + 단면 강성 최적화기
│   │   └── apdl_builder.py             # 단일 파트 APDL 생성 + PyVista 3D 체크
│   ├── decomposer/
│   │   ├── geometry_ops.py             # B-Rep 구멍/오목 모서리 탐지, 임의 평면 절단
│   │   ├── evaluator.py                # 수학적 Sweepability 점수 및 슬리버 판정
│   │   ├── extractor.py                # 후보 절단면 What-If 시뮬레이션 & 최소분할 Digest
│   │   └── planner.py                  # 반복 LLM 의사결정 루프, 롤백, 산출물 출력
│   ├── workflows/
│   │   └── z_slice_inertia.py          # Z-슬라이싱 + 관성텐서 + 보존법칙 검증 파이프라인
│   ├── mock_ansys/
│   │   ├── factory.py                  # create_mapdl(), create_mechanical() (USE_MOCK)
│   │   ├── mock_mapdl.py               # MockMAPDL + 1,495개 동적 프록시 + 선택 래퍼
│   │   ├── mock_mechanical.py          # MockMechanical + v261 스텁 검증기
│   │   └── validation.py               # ValidationReport 데이터클래스
│   ├── knowledge/
│   │   ├── db_builder.py               # PyMAPDL + v261 스텁 -> SQLite FTS5 빌더
│   │   ├── search.py                   # AnsysKnowledgeBase (검색, 커스텀 노트, RAG)
│   │   └── validators.py               # MapdlApiValidator, MechanicalScriptValidator
│   ├── llm_hooks/
│   │   └── fallback.py                 # MockLLMHook, PolyStrataLLMHook, OllamaLLMHook
│   └── visualization/
│       └── inspector.py                # PyVista 3D 선택/분할 PNG 스냅샷 렌더러
└── tests/                              # pytest 자동 회귀 테스트 5종
```

> **유지보수 규칙:** 새로운 CLI 스크립트나 주요 모듈을 추가할 때마다 이 문서(`docs/USER_MANUAL.md`)와 `docs/USER_MANUAL.html`의 기능 요약표 및 사용 예시를 함께 갱신하세요.
