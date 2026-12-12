# `fsi_ver0` 통합 실무 사용 설명서 (SpaceClaim DXF · Python · ANSYS)

> **기본 단위계 통일: `mm, ton(tonne), s, N, MPa`** (`--ansys-unit mm_ton` 기본값)
> 이 문서 하나만 보시면 SpaceClaim DXF 단면 추출 → Python 2D BEM 부가질량 계산 → ANSYS `MATRIX27`/임시노드 적용 → 나선형 코일 · 축대칭 3D 라플라스까지 `fsi_ver0`의 모든 기능을 바로 사용하실 수 있습니다.

---

## 1. 전체 작업 흐름 한눈에 보기

```text
[1단계: SpaceClaim]  구조물 3D CAD에서 대표 높이 z_k에 단면 자르기 → 2D DXF (mm) 저장
                     (레이어 정리 불필요 · 파이프 내경/외통 외벽 자동 무시)
        │
        ▼
[2단계: Python CLI]  fsi_from_dxf.py 실행 (1~2초 소요)
        │  ├─ ① 단면 인식 확인 그림 (*_dxf_check.png) — Body 번호(B1, B2...) 확인
        │  ├─ ② 순수 단위 길이당 부가질량 행렬 (*_Ma_per_mm.csv) [ton/mm]
        │  └─ ③ ANSYS MATRIX27 + 임시노드 매크로 (*_matrix27.mac) [mm, ton]
        ▼
[3단계: ANSYS]       로컬 모델에 /INPUT 으로 매크로 삽입
        │  ├─ 모드해석: 임시노드 고정 (D, FSI_DUMMY_NODES, ALL, 0) → Wet 모드 완료
        │  └─ 동해석:   임시노드에 글로벌 응답 u_L(z_k, t) 강제변위 입력 → 유체 연성 하중 자동 적용
```

---

## 2. 1단계 — SpaceClaim 3D CAD에서 2D DXF (`mm`) 추출

* **유체(물) 볼륨을 따로 만들 필요 없이**, 원래 가지고 계신 **구조물만 있는 3D CAD**에서 단면을 그대로 따시면 됩니다.
* **복잡한 형상(L자형 배플, 곡면 리브, 비정형 외벽 등)**을 원/사각형으로 단순화할 필요 없이 그대로 풉니다.
* 파이프 **내경 원(Inner Bore)**이나 외통 **바깥쪽 두께 선**이 같이 남아 있어도 자동으로 무시됩니다.

### SpaceClaim 클릭 순서
1. 구조물 3D CAD 열기 (단위: `mm`).
2. `Design` → **`Plane`**으로 대표 높이 $z_k$에 수평 단면 평면 생성.
3. 평면 선택 → **`Section Mode` (`X` 키)** 진입.
4. 단면 교차선 선택 → **`Ctrl+C` → 새 디자인 탭에 `Ctrl+V`** (2D 스케치만 복사).
5. `File` → **`Save As`** → **`AutoCAD DXF (*.dxf)`** (ASCII DXF, 단위 `mm`)로 저장.

---

## 3. 2단계 — Python 실행 (`scripts/fsi_from_dxf.py`)

### (A) 기본 샘플 실행 (L자형 배플 + 중공관 4개 + 외통)
```bash
cd /Users/yonghwaheo/Documents/antigravity/fsi_ver0
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py
```

### (B) 내 SpaceClaim DXF 파일로 실행 (`mm, ton, s, N, MPa` 일관 단위계)
```bash
# 방법 1: 대표 구간 길이 --dz (예: 100 mm)에 대한 MATRIX27 1세트 생성
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py \
  --dxf /경로/내_단면.dxf \
  --rho 998.2 \
  --sonc 1482.0 \
  --dz 100.0

# 방법 2: 전체 길이 --length (예: 1200 mm)를 --n-stations (11개) 구간으로 균등 분할해 일괄 생성
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py \
  --dxf /경로/내_단면.dxf \
  --rho 998.2 \
  --sonc 1482.0 \
  --length 1200.0 \
  --n-stations 11 \
  --target-bodies 1,3 \
  --prune-tol 0.01
```

### 옵션 정리 (군더더기 없이 필수 물리량만!)

| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--dxf` | SpaceClaim ASCII `.dxf` 경로 | 샘플 자동 생성 |
| `--dxf-unit` | 입력 DXF 도면 단위 (`mm`, `m`, `cm`, `inch`) | `mm` |
| `--ansys-unit` | 출력 ANSYS 일관 단위계: **`mm_ton`** (`mm, ton, s, N, MPa`) 또는 **`si`** (`m, kg, s, N, Pa`) | **`mm_ton`** |
| `--rho` | 유체 밀도 `DENS` [$\text{kg/m}^3$] *(내부에서 `ton/mm³`로 자동 환산)* | `998.2` |
| `--sonc` | 유체 음속 `SONC` [$\text{m/s}$] *(비압축성 유효 주파수 상한 체크용)* | `1482.0` |
| `--dz` | 단일 구간 길이 [`mm`] (지정 시 그 구간 길이 1세트만 생성) | 없음 |
| `--length` | 전체 잠긴 길이 [`mm`] (`--dz` 미지정 시 사용) | `1200.0` |
| `--n-stations` | `--length`를 나눌 균등 축방향 절점 수 | `11` |
| `--target-bodies` | **레이어 없이** 그림의 번호(`B1, B2...`)로 관심 구조물 직접 지정 (예: `1,3`) | 자동 인식 |
| `--prune-tol` | 연성 크기 기준 약한 `MATRIX27` 쌍 자동 생략 (예: `0.01` = 1% 미만 생략, 자기 부가질량 100% 보존) | `0.0` |

> **참고**: 지지 조건(캔티레버·양단지지·핀지지)이나 요소 종류(Beam/Shell/Solid)는 ANSYS 모델에 이미 들어가 있고 `MATRIX27` 숫자와 무관하므로, 이 CLI에서는 받지 않습니다.

---

## 4. 3단계 — ANSYS 적용 가이드 (`MATRIX27` · 임시노드 · `RBE3`)

1. **타겟 노드 연결**:
   * **1D 보(`BEAM188`) 모델**: 보 축방향 절점과 임시노드를 `MATRIX27`으로 직접 연결.
   * **3D 쉘/솔리드 모델**: 관/작은 구조물을 축방향 구간으로 나누고, 각 구간 외표면을 **Deformable Remote Point (`RBE3`, 절대 Rigid `RBE2` 금지)**로 파일럿 노드에 묶은 뒤 `MATRIX27` 연결.
2. **모드해석 vs 동해석**:
```apdl
! 전처리: 임시노드 및 MATRIX27 일괄 생성 (단위: mm, ton, s, N, MPa)
/PREP7
/INPUT, my_section_matrix27, mac

! (A) 수중(Wet) 모드해석: 주변 구조물 임시노드 전부 고정!
/SOLU
ANTYPE, MODAL
D, FSI_DUMMY_NODES, ALL, 0
MODOPT, LANB, 20
SOLVE

! (B) 글로벌-로컬 동해석: 글로벌 해석에서 뽑은 주변 구조물의 높이별 변위 u_L(z_k, t)를
!     각 높이의 임시노드에 강제변위(D)로 입력 -> -M_a,sL * u_ddot_L 자동 적용!
```

---

## 5. `fsi_ver0`의 기타 모든 기능 빠른 실행 레시피

| 형상 / 목적 | 실행 명령어 | 주요 산출물 |
| :--- | :--- | :--- |
| **① 고전 해석해 스크리닝** ($g/D$별 연성 생략 기준) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase1_screening.py` | `outputs/figures/phase1_screening_charts.png` |
| **② 임의 단면 2D 압력장 시각화** | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase2_benchmark_and_demo.py` | `outputs/figures/phase2_asymmetric_2d_bem.png` |
| **③ Python 보(Beam) 글로벌–로컬 동해석** | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase3_beam_dynamics.py` | `outputs/figures/phase3_beam_global_local_fsi.png` |
| **④ 나선형 코일(원통 휘감은 관) FSI & 3D 회전 `MATRIX27`** | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_helical_coil_example.py` | `outputs/figures/example_helical_coil_fsi.png`, `outputs/ansys/matrix27_helical_coil.mac` |
| **⑤ 3D 끝단 누설 검증** (짧은 외팔보 $L/D$별 2D 오차) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase5_3d_end_leakage.py` | `outputs/figures/phase5_3d_end_leakage.png` |
| **⑥ 축대칭 3D 라플라스 BEM** (원판·반구형 돔·적층판 — 상하 `UZ` 및 횡방향 `UX/UY` 선택) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_axisymmetric_3d_demo.py` | `outputs/figures/example_axisymmetric_3d_disks_dome.png`, `outputs/ansys/matrix27_axisymmetric_disks_dome.mac` |
| **⑦ ANSYS 고급 템플릿** (`MATRIX50`, `APDL Math`, 비정합 3D FSI) | `ansys_templates/` 및 `docs/02_ansys_integration_guide.md` | `.mac` 템플릿 3종 |
| **⑧ 전체 코드 자동 검증** | `/opt/homebrew/bin/python3 -m unittest discover -s tests -p "test_*.py" -v` | 31/31 테스트 PASS |
