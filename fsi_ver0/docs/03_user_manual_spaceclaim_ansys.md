# `fsi_ver0` 통합 실무 사용 설명서 (SpaceClaim DXF · Python · ANSYS)

> **이 문서 하나만 보시면 `fsi_ver0`에 구현된 모든 기능**(SpaceClaim 3D CAD 단면 추출 → 임의 형상 2D 부가질량 계산 → 고유진동수 저하·연성 검토 → ANSYS `MATRIX27`·임시노드·`RBE3` 적용 → 나선형 코일·3D 끝단 누설 검토)을 처음부터 끝까지 바로 사용하실 수 있습니다.

---

## 1. 전체 작업 흐름 한눈에 보기

```text
[1단계: SpaceClaim]  구조물 3D CAD에서 원하는 높이 z_k에 단면 자르기 → 2D DXF (mm) 저장
        │
        ▼
[2단계: Python CLI]  fsi_from_dxf.py 실행 (외부 패키지 불필요, 1~2초 소요)
        │  ├─ ① DXF 인식 확인 이미지 (*_dxf_check.png) → 외통/주변구조물/관 자동 분류 확인
        │  ├─ ② 부가질량 행렬 M_a & Dry/Wet 고유진동수 저하율 리포트 (*_fsi_summary.json)
        │  └─ ③ ANSYS용 MATRIX27 + 임시노드 + RBE3 매크로 (*_matrix27.mac) 자동 생성
        ▼
[3단계: ANSYS]       로컬 모델에 /INPUT 으로 매크로 삽입
        │  ├─ 모드해석: 임시노드 고정 (D, FSI_DUMMY_NODES, ALL, 0) → Wet 모드 완료
        │  └─ 동해석:   임시노드에 글로벌 응답 u_L(z_k, t) 강제변위 입력 → 유체 연성 하중 자동 적용
```

---

## 2. 1단계 — SpaceClaim 3D CAD에서 2D DXF (`mm`) 추출하기

### 자주 묻는 질문 2가지
* **Q. 물(유체) 볼륨을 따로 만들어야 하나요?**
  * **아니요!** 원래 가지고 계신 **구조물만 있는 3D CAD**에서 단면을 그대로 따시면 됩니다.
* **Q. 복잡한 형상(L자형 배플, 곡면 리브, 비정형 외벽 등)을 원이나 사각형으로 단순화해야 하나요?**
  * **단순화할 필요 없습니다!** `fsi_ver0`의 2D BEM 솔버는 임의의 다각형·호(`ARC`)·스플라인(`SPLINE`) 윤곽선을 그대로 패널로 쪼개서 풉니다.
  * 또한 속이 빈 파이프의 **내경 원(Inner Bore)**이나 외통의 **바깥쪽 두께 선**이 DXF에 같이 들어 있어도, 파서가 **물과 닿는 경계면(외통 내벽 + 각 내부 구조물의 최외곽선)만 자동으로 선별하고 나머지는 무시**해 줍니다.

### SpaceClaim 추출 절차 (단위: `mm`)
1. SpaceClaim에서 구조물 3D CAD를 엽니다. (단위계: `mm` 확인)
2. `Design` → **`Plane`**으로 대표 높이 $z_k$에 수평 단면 평면을 만듭니다.
3. 해당 평면을 선택하고 **`Section Mode` (단면 보기, `X` 키)**로 들어갑니다.
4. 단면 교차선(외통 내벽 + 주변 육중한 구조물 + 얇은 관들)을 선택해 **`Ctrl+C` → 새 디자인 탭에 `Ctrl+V`**로 2D 스케치 곡선만 복사합니다.
   * *(권장 팁: 유체 관성에 영향이 없는 0.5 mm 이하 미세 필렛·볼트 구멍 등은 지워주면 계산이 더 빠르고 깔끔합니다. 안 지워도 `min_edge_mm` 옵션이 미세 선분을 자동 병합합니다.)*
5. `File` → **`Save As`** → 파일 형식 **`AutoCAD DXF (*.dxf)`** (ASCII DXF, 단위 `mm`)로 저장합니다.

---

## 3. 2단계 — 원클릭 Python 실행 (`scripts/fsi_from_dxf.py`)

터미널에서 아래 명령어 한 줄만 실행하면 됩니다.

### (A) 기본 제공 샘플(L자형 배플 + 4개 중공관 + 외통)로 먼저 시험 실행
```bash
cd /Users/yonghwaheo/Documents/antigravity/fsi_ver0
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py
```
실행 후 `outputs/dxf_demo/` 폴더에 다음 3개 파일이 자동 생성됩니다:
* `sample_spaceclaim_L_baffle_dxf_check.png` — 외통·L자형 블록·관 4개 및 자동 무시된 내경(점선) 확인 그림
* `sample_spaceclaim_L_baffle_fsi_summary.json` — 부가질량비($M_{ii}/M_1$, $M_{i,\text{Heavy}}/M_1$), Dry vs Wet 고유진동수 저하율
* `sample_spaceclaim_L_baffle_matrix27.mac` — ANSYS에 바로 넣을 수 있는 `MATRIX27` + 임시노드 + RBE3 매크로

### (B) 내 SpaceClaim DXF 파일로 실행할 때
```bash
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_from_dxf.py \
  --dxf /경로/내_단면.dxf \
  --unit mm \
  --water 20C \
  --length 1.50 \
  --tube-thickness-mm 2.0 \
  --bc cantilever \
  --n-stations 15 \
  --ansys-mode shell3d \
  --out-dir outputs/my_case
```

| 옵션 | 설명 | 기본값 |
| :--- | :--- | :--- |
| `--dxf` | SpaceClaim에서 내보낸 ASCII `.dxf` 경로 | 샘플 자동 생성 |
| `--unit` | DXF 단위 (`mm`, `m`, `cm`, `inch`) | `mm` |
| `--water` | 수온/밀도 (`20C`: $998.2\text{ kg/m}^3$, `300C`: $712.4\text{ kg/m}^3$) | `20C` |
| `--length` | 수중 잠긴 관 길이 $L$ [m] | `1.20` |
| `--tube-thickness-mm` | 얇은 관 두께 [mm] (Dry/Wet 모드 스크리닝용) | `1.5` |
| `--bc` | 지지 조건 (`cantilever`, `pinned-pinned`, `fixed-fixed`) | `cantilever` |
| `--n-stations` | 축방향 분할 구간 수 ($z_1 \dots z_m$) | `11` |
| `--ansys-mode` | `beam` (1D 보 모델용) 또는 `shell3d` (3D 쉘/솔리드 RBE3 파일럿 노드 포함) | `shell3d` |
| `--target-bodies` | **레이어 없이** 그림의 번호(`B1, B2, ...`)로 관심 구조물 직접 지정 (예: `--target-bodies 2,4`). 관이 아닌 판/브래킷에도 사용 가능 | 자동 인식 |
| `--prune-tol` | 연성 크기 기준 약한 `MATRIX27` 쌍 자동 생략 (예: `0.01` = 자기 부가질량의 1% 미만 쌍 생략, 자기 부가질량은 100% 보존) | `0.0` (생략 안 함) |

> **레이어 없이 쓰는 2단계 팁 (SpaceClaim 레이어 불필요!)**:
> 1. 먼저 `--target-bodies` 없이 한 번 실행해 `*_dxf_check.png` 그림을 엽니다. 모든 내부 물체에 `B1`, `B2`, `B3`, ... 번호가 적혀 있습니다.
> 2. 내가 로컬 해석할 작은 구조물이 만약 원형 관이 아니라 판/브래킷(예: `B1`번)이라면 `--target-bodies 1`만 붙여서 다시 실행하면 끝! 지정한 번호는 관심 구조물(파란색), 나머지는 전부 주변 구조물 임시노드(회색)로 자동 배정됩니다.

---

## 4. 3단계 — ANSYS 적용 가이드 (임시노드 · `RBE3` · `MATRIX27`)

### 4.1 작은 구조물 모델 형태별 연결 방법

1. **작은 관이 1D 보(`BEAM188`) 모델인 경우 (`--ansys-mode beam`)**
   * 관 축방향 절점(`1001..`)과 같은 높이의 주변 구조물 임시노드(`FSI_DUMMY_NODES`)가 `MATRIX27`으로 1:1 직접 연결됩니다.
2. **작은 관이 3D 쉘/솔리드(`SHELL181`/`SOLID186`) 메쉬인 경우 (`--ansys-mode shell3d`)**
   * 관을 축방향으로 $m$개 구간(예: 10~15개)으로 나눈 뒤, 각 구간 $k$의 관 외표면 절점들을 **Deformable Remote Point (`RBE3`)**로 그 구간 중심의 파일럿 노드(`1001..`)에 묶습니다.
   * **주의**: Rigid(`RBE2`)로 묶으면 관이 인위적으로 딱딱해지므로 반드시 **Deformable(`RBE3`)**를 사용하세요.
   * 이후 파일럿 노드 ↔ 주변 구조물 임시노드 사이를 자동 생성된 `MATRIX27` 매크로가 연결합니다.

### 4.2 ANSYS MAPDL / Mechanical Command Snippet 실행법

생성된 `*_matrix27.mac` 파일을 ANSYS 작업 폴더에 두고 Command Snippet으로 불러옵니다.

```apdl
! 1) 전처리(/PREP7)에서 임시노드 및 MATRIX27 일괄 생성
/PREP7
/INPUT, my_section_matrix27, mac

! 2-A) 수중(Wet) 모드해석 시: 주변 구조물 임시노드 전부 고정!
/SOLU
ANTYPE, MODAL
D, FSI_DUMMY_NODES, ALL, 0
MODOPT, LANB, 20
SOLVE

! 2-B) 글로벌-로컬 동해석(Transient / Harmonic) 시:
!      글로벌 해석에서 뽑아온 주변 구조물의 높이별 변위 u_L(z_k, t)를
!      각 높이의 임시노드(예: 5001, 5002, ...)에 강제변위(D)로 입력!
!      -> MATRIX27의 교차항 M_a,sL이 자동으로 유체 연성 하중(-M_a,sL * u_ddot_L)을 관에 가합니다!
/SOLU
ANTYPE, TRANS
! D, 5001, UX, %TABLE_BLOCK_Z1%   ! 높이 z_1에서의 주변 구조물 변위 테이블
! D, 5002, UX, %TABLE_BLOCK_Z2%   ! 높이 z_2에서의 주변 구조물 변위 테이블
```

> **높이별 단면이 달라지는 경우**: 단면이 크게 바뀌는 구간마다 DXF를 2~3장 저장해 각각 `fsi_from_dxf.py`를 돌린 뒤, 해당 높이 구간($z_a \sim z_b$)의 `MATRIX27` 블록만 조합해서 `/INPUT`하면 됩니다.

---

## 5. `fsi_ver0`의 기타 모든 기능 빠른 사용 레시피

이 프로젝트에는 DXF 원클릭 파이프라인 외에도 다음 5가지 실무 도구가 모두 들어 있습니다.

| 목적 | 실행 명령어 | 주요 산출물 |
| :--- | :--- | :--- |
| **① 고전 해석해 스크리닝** (간극비 $g/D$별 연성 생략 가능 여부 판정) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase1_screening.py` | `outputs/figures/phase1_screening_charts.png` (동심원 $g/D \approx 2.79$, 2관 $g/D \approx 2.39$ 5% 기준선) |
| **② 임의 단면 2D 압력장 시각화** (비대칭 블록 + 관 다발 데모) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase2_benchmark_and_demo.py` | `outputs/figures/phase2_asymmetric_2d_bem.png` |
| **③ Python 보(Beam) 글로벌–로컬 동해석** (유체 교차항 포함 vs 미포함 응력 비교) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase3_beam_dynamics.py` | `outputs/figures/phase3_beam_global_local_fsi.png` |
| **④ 나선형 코일(원통 휘감은 관) FSI & 3D 회전 `MATRIX27`** | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_helical_coil_example.py` | `outputs/figures/example_helical_coil_fsi.png`, `outputs/ansys/matrix27_helical_coil.mac` |
| **⑤ 3D 끝단 누설 검증** (짧은 외팔보 $L/D$별 2D 오차 확인) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase5_3d_end_leakage.py` | `outputs/figures/phase5_3d_end_leakage.png` |
| **⑥ 축대칭 3D 라플라스 BEM** (원판·반구형 돔·직경 다른 적층판 — **상하 `UZ` 및 횡방향 `UX/UY` 선택 계산** + 3D `MATRIX27`) | `MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_axisymmetric_3d_demo.py` | `outputs/figures/example_axisymmetric_3d_disks_dome.png`, `outputs/ansys/matrix27_axisymmetric_disks_dome.mac` |
| **⑦ ANSYS 고급 템플릿 참고** (`MATRIX50`, `APDL Math`, 비정합 3D FSI) | `ansys_templates/` 폴더 및 `docs/02_ansys_integration_guide.md` 참고 | `.mac` 템플릿 3종 |
| **⑧ 전체 코드 무결성 검증** | `/opt/homebrew/bin/python3 -m unittest discover -s tests -p "test_*.py" -v` | 전체 단위·물리 테스트 PASS 확인 |

---

## 6. 해석 후 필수 사후 점검 (3가지 체크리스트)

1. **진폭 대 간극비 ($A_{\max} / g$)**:
   * 계산된 최대 상대 변위 $A_{\max}$가 간극 $g$의 **20% 이하($A_{\max}/g \lesssim 0.2$)**이면 선형 부가질량 해석이 매우 정확합니다. $A_{\max}/g \ge 1.0$이면 충돌(`CONTA178`) 검토로 전환하세요.
2. **세장비 ($L/D$)**:
   * $L/D \ge 10$이면 2D 스트립 이론으로 충분(안전측 보수적). $L/D < 5$인 짧은 외팔보는 `analytical.py`의 Dong 3D 보정계수 $C_L$ 또는 Phase 5 3D 라플라스로 보정하세요.
3. **주파수 비압축성 한계**:
   * 관심 주파수 $f \ll c / (8 L_{\text{local}})$ 확인 (`analytical.py`의 `check_potential_flow_validity()`).
