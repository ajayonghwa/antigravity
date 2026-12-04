# Shared Agent Rules — ANSYS Offline Automation Mock Project

## 0. 프로젝트 배경 및 최종 목적
- **현업 환경 제약:** 실제 ANSYS(Classic MAPDL, Workbench Mechanical, SpaceClaim)는 보안상 인터넷이 차단된 오프라인 Windows 11 PC에서만 구동되며, 사내 해석 모델의 외부 반출이 불가능하다. 오프라인 환경에서는 자동화 코드 개발과 디버깅에 한계가 크다.
- **최종 목표:** 인터넷이 되는 MacBook(Apple Silicon)에서 ANSYS의 핵심 워크플로우(형상 단순화, 높이별 슬라이싱, 메쉬 생성 로직, APDL/PyAnsys 스크립트 생성)를 모사(Mock)하고 사전 검증하는 개발 환경을 구축한다.
- **개발 및 반입 전략:**
  1. MacBook에서 오픈소스 엔진(`CadQuery`, `Gmsh`, `PyVista`)과 경량 `MockMAPDL`/`MockMechanical`을 조합해 자동화 로직의 80~90%를 완벽히 개발·테스트한다.
  2. Mechanical 자동화는 **PyMechanical (`ansys-mechanical-core`)**을 우선 대상으로 삼고, IronPython 기반 레거시 ACT는 버전 호환성 이슈를 피해 추후 단계로 분리한다.
  3. 규칙 기반(하드코딩)으로 처리하기 어려운 비정형 형상 판단이나 예외 상황은, 향후 오프라인 PC의 로컬 LLM(**PolyStrata + Gemma 4 26B 4-bit 양자화**, OpenAI 호환 `http://127.0.0.1:8080/v1`, Ollama 선택 지원)에게 판단을 위임할 수 있도록 인터페이스(`src/llm_hooks/`)를 미리 설계해 둔다.
     - 4-bit 로컬 모델의 정확도와 속도를 극대화하기 위해 자유 코드 생성 대신 **제한된 후보 액션(`candidate_actions`) + 구조화 JSON 출력 + `ansys_knowledge_v261.sqlite` 소량 RAG 컨텍스트 주입** 패턴을 기본으로 사용한다.
  4. 개발 완료된 파이썬 코드를 오프라인 PC로 반입했을 때, 코드 수정 없이 `config.py`의 `USE_MOCK = False` 스위치 전환만으로 실제 PyAnsys와 로컬 PolyStrata에 붙어 동작하고, 오프라인에서 발생한 실제 예외만 보정하는 것을 목표로 한다.

---

## ANSYS Mock 필수 코딩 규칙
1. **위상(Topology) ID 하드코딩 절대 금지:** 오프라인 실제 ANSYS와의 호환성을 위해 Face ID, Edge ID, Body ID, Node ID, Element ID를 코드에 절대 하드코딩하지 않는다.
2. **기하학적 조건 기반 선택 강제:** 모든 형상·절점·요소 선택은 반드시 기하학적 조건(좌표 범위, 법선 벡터, 바운딩 박스, 면적, 중심점 등)과 `config.GEOM_TOL` 공차를 사용하는 공용 래퍼 함수로 작성한다.
3. **단위계 통일 (`mm-tonne-s-N-MPa`):** CadQuery/STEP, Gmsh, MAPDL, PyMechanical 전 구간에서 길이 `mm`, 힘 `N`, 응력/압력/탄성계수 `MPa`, 질량 `tonne`, 시간 `s` 기준으로 일관되게 작성한다.
4. **어댑터 패턴 유지 (`USE_MOCK`):** 워크플로우 코드는 `src/mock_ansys/factory.py` 및 `src/llm_hooks/fallback.py`의 팩토리와 공통 인터페이스만 호출하며, `config.USE_MOCK = False` 전환만으로 실제 오프라인 PyAnsys/PolyStrata로 전환되어야 한다.
5. **APDL 선택 상태 위생:** `NSEL`/`ESEL` 등 부분 선택 후에는 `CM`으로 명명하거나 다음 단계 전에 `ALLSEL`로 선택 상태를 복구해 선택 누수(selection leak)를 방지한다.
6. **오프라인 Windows 11 반입 호환성:**
   - 모든 파일 경로는 `pathlib.Path`로 처리한다 (POSIX 경로 하드코딩 금지).
   - 모든 텍스트/APDL/로그 I/O에 `encoding="utf-8"`을 명시한다.
   - `gmsh.initialize()` / `gmsh.finalize()`는 `try/finally`로 수명주기를 보호하고, `pytest` 실행 시 `PYVISTA_OFF_SCREEN=true`를 유지한다.

---

## 내장 범용 검증 툴킷 모듈 (새 자동화 코드 작성 시 적극 활용)
- `src/geometry/slicer.py`: 바운딩 박스 기반 Z-슬라이싱(`slice_solid_by_z`, `slice_solid_equal_z`) 및 STEP 내보내기
- `src/geometry/mesher.py`: CadQuery/STEP → Gmsh(`python-gmsh`) 3D/Conformal 메쉬 생성(`mesh_cadquery_shapes`, `mesh_step_files`, `MeshData`)
- `src/mock_ansys/mock_mapdl.py`: `load_mesh()`, `ET`/`MP`/`NSEL`/`ESEL`/`CM`/`CMSEL`/`ALLSEL`/`D`/`F`/`SF`/`SOLVE` 및 `validate()` (빈 선택, 선택 누수, 단위계 혼입, 위상 ID 하드코딩 감지)
- `src/mock_ansys/mock_mechanical.py`: PyMechanical 워크플로우 모사(`import_geometry`, `create_named_selection`, `set_mesh_size`, `add_material`, `add_fixed_support`, `add_force`, `add_pressure`, `solve`, `validate`) + ANSYS 2026 R1 (`v261`) AST/스텁 실시간 문법·API 감사
- `src/visualization/inspector.py`: PyVista 3D 선택 영역 스냅샷 렌더링(`render_selection_snapshot`)으로 기하 선택 결과를 이미지(PNG)로 육안 검증
- `src/knowledge/`: 공식 PyMAPDL(1,495개) + ANSYS 2026 R1(`v261`) Mechanical 스텁(56,625개) 기반 SQLite FTS5 레퍼런스 DB 빌더(`db_builder.py`), 검색/오프라인 PolyStrata RAG(`search.py`), 실시간 검증기(`validators.py`)
- `src/workflows/z_slice_inertia.py` & `scripts/run_z_slice_inertia.py`: 임의 STEP/STP Z-평면 슬라이싱 + 질량/CoG/6성분 관성텐서(CoG & 원점) 추출 + 물리 보존법칙 자가 검증 + CSV/JSON/PyMechanical/3D PNG 출력
- `src/decomposer/` & `scripts/run_solid_decomposer.py`: 범용 LLM 가이드 3D 솔리드 자동 분할기(Sweepability 수학적 판정, 구멍/오목 모서리 탐지, What-If 최소 분할 룩어헤드, 결정론적 절단/자동 롤백, Gmsh Conformal 메쉬 & PyMechanical v261 검증)
- `src/reduced_model/` & `scripts/run_reduced_pipeline.py` (단일 파트용 `scripts/run_beam_modal_updater.py`): **핵심 목표 3단계 워크플로우**
  - **Stage 1 (`stage1_part.py`, `sections.py`):** 부품 STEP별 Z-슬라이싱 → 질량/CoG/관성텐서 추출 + 다점 높이 스캔으로 파라메트릭 단면(`CTUBE`, `CSOLID`, `RECT`, `HREC`, `ASEC`) 실제 `[min, max]` 치수 바운드 추출 & 소형 돌출부(러그) 이상치 자동 경고 → `<part>.reduced.json` 저장
  - **Stage 2 (`stage2_assembly.py`, `llm_assistant.py`):** 다중 파트 조립 + 실무 연결 요소(`CP` 선택 자유도 커플링, `RBE3` 1:N 보간, `MPC184` 원거리 강체, `RIGID_BEAM`, `COMBIN14` 튜닝 스프링) + 중앙 주석 **튜닝 변수 시트(`tuning_variables.yaml`: `enabled: true/false` 수동 고정/제외)** + **Local LLM 자연어 편집 어시스턴트**(바운드 보정, 단면 타입 변경, 연결 추가)
  - **Stage 3 (`stage3_updater.py`):** SVD Nullspace 기반 멀티 파트 조립체 모드해석(`--eval-only` 수동 확인 지원) + `enabled: true` 물리 치수/스프링만 바운드 내 최적화(재료·질량 고정, `DENS=0` 기본) + `MPC184` 기반 CSYS 안전 APDL(`.inp`)·리포트·3D PNG 생성 (쉘 요소는 후속 단계)
  - **독립 스위치 (`config.py`):** `USE_MOCK_ANSYS` (`ANSYS_USE_MOCK_ANSYS`)와 `USE_MOCK_LLM` (`ANSYS_USE_MOCK_LLM`)을 독립 전환 가능 (미지정 시 `USE_MOCK` 상속)
- `src/reduced_model/contacts.py` & `scripts/run_contact_builder.py` & `docs/CONTACT_GUIDE.md`: 모드해석용 6종 Bonded Contact(`beam_beam`, `beam_shell`, `beam_solid`, `shell_shell`, `shell_solid`, `solid_solid`) + Workbench Pilot Node(`TARGE170` `TSHAP,PILO` + `CONTA174`/`175` 공식 `KEYOPT(4)` Deformable/Rigid/Coupled) + Classic `RBE3` APDL 생성기 (`MockMAPDL` 검증 + 한글 주석 + SQLite 지식 DB 노트 등록)

---

## 공식 매뉴얼 및 문서 동기화 규칙 (컨텍스트 유지 필수)
- **단일 공식 매뉴얼:** 프로젝트의 모든 기능, CLI 옵션, Python API, 환경변수, Windows 11 반입 절차는 `docs/USER_MANUAL.md` (AI/개발자 공용)와 `docs/USER_MANUAL.html` (브라우저용 오프라인 인터랙티브 가이드)에 기록한다.
- **질문 응답 시:** 사용자가 기존 기능·사용법·옵션을 물어보면 반드시 `docs/USER_MANUAL.md`를 먼저 읽어 정확히 답변한다.
- **기능 추가/변경 시:** 새로운 CLI 스크립트, 워크플로우, 설정 항목을 추가하거나 수정하면 반드시 `docs/USER_MANUAL.md`와 `docs/USER_MANUAL.html`을 함께 갱신한다.
