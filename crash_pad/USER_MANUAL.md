# 확관형 크래시패드(Expansion-Type Crash Pad) 사용자 매뉴얼

비선형 대변형 FEM 해석 이전에 확관형 충돌 에너지 흡수장치의 **이론 수식 계산, 실시간 단면 시각화, 정적 하중 검증, 외부 충격·지반 가속도 동역학 해석, 공간 제약 자동 최적화, 방법 ①(3축 직교 6패드 + 구면 조인트) 3D 시뮬레이션**을 수행하는 오프라인 호환 엔지니어링 워크벤치 매뉴얼입니다.

---

## 목차

1. [프로젝트 구성](#1-프로젝트-구성)
2. [이론 수식 & 변수 1:1 대응표](#2-이론-수식--변수-11-대응표)
3. [사용 방법 A — 인터랙티브 HTML 스튜디오 (1축 / 3축)](#3-사용-방법-a--인터랙티브-html-스튜디오-1축--3축)
4. [사용 방법 B — Python 엔진 · 배치 최적화 · 고해상도 플롯](#4-사용-방법-b--python-엔진--배치-최적화--고해상도-플롯)
5. [오프라인 Windows 11 PC로 옮기는 방법](#5-오프라인-windows-11-pc로-옮기는-방법)
6. [ANSYS 요소화 — USER300 UPF & 무빌드 COMBIN39 가이드](#6-ansys-요소화--user300-upf--무빌드-combin39-가이드)
7. [실무 설계 체크리스트 & 트러블슈팅](#7-실무-설계-체크리스트--트러블슈팅)

---

## 1. 프로젝트 구성

```text
crash_pad/
├── README.md                              # 프로젝트 개요 및 빠른 시작
├── USER_MANUAL.md                         # 상세 사용·이론·오프라인 이식 매뉴얼 (현재 문서)
├── __init__.py                            # 공개 API 통합 내보내기
├── core/
│   ├── materials.py                       # 재료 프리셋(S235, S355, STS304, Al6061/6063) & 사용자 정의 재질
│   ├── base_absorber.py                   # 추후 허니콤/주름튜브 확장용 공통 인터페이스
│   ├── expansion_tube.py                  # 확관형 튜브 이론 수식, 4대 안전율, 정적 하중 지지 검증
│   ├── dynamics.py                        # 1D 비선형 RK4 적분기, 7종 파형 & 개별 로브(PulseLobe)
│   ├── optimizer.py                       # 1축 목표 기반 최적화 & 제한 공간 3종 추천 설계기
│   └── assembly_3d.py                     # 방법 ① 3축 직교 6패드 + 구면 조인트 3D 엔진, GEH 베어링 선정, 3D 최적화 & 완화 가이드
├── viz/
│   └── plotting.py                        # 2D 실축 단면도, 특성/동역학/3D 어셈블리 Matplotlib 대시보드
├── web_app/
│   ├── crash_pad_offline.html             # [1축 단품] 인터넷·Python 불필요 100% 오프라인 스튜디오
│   └── crash_pad_3d_offline.html          # [3축 6패드] 인터넷·Python 불필요 100% 오프라인 3D 스튜디오
├── examples/
│   ├── run_demo_10g_pulse.py              # 1000 kg / 10g 50 ms 지반 펄스 1축 최적화 데모
│   ├── run_demo_3d_method1.py             # 1000 kg / X·Y·Z 3축 동시 충격 데모
│   └── outputs/                           # 생성된 PNG 대시보드 예시
└── tests/
    ├── test_expansion_physics.py          # SymPy 슬랩 ODE 엄밀해·극한식·병렬 스케일링 검증
    ├── test_dynamics_and_opt.py           # 10g 펄스, 다중 로브, 정적 하중, 공간 추천기 검증
    ├── test_assembly_3d.py                # 3D 6패드 에너지 보존, 틸트각, 3D 최적화·완화 가이드 검증
    └── test_visualization.py              # 헤드리스 플롯 렌더링 검증
```

---

## 2. 이론 수식 & 변수 1:1 대응표

사이즈가 소형 장비용이든 대형 열차용이든 **확관형 튜브의 지배 수식은 1세트**이며, 입력 치수·물성 숫자만 바꾸면 그대로 계산됩니다.

### 2.1 입력 치수 ↔ 수식 기호 대응

| 입력 변수 | 기호 | 물리적 의미 |
|---|---|---|
| 튜브 초기 내경 | $D_{i0}$ ($r_{i0} = D_{i0}/2$) | 늘어나기 전 바깥 튜브의 안쪽 지름 |
| 튜브 벽두께 | $t_0$ | 튜브 벽면 두께 |
| 맨드렐 외경 | $D_m$ ($r_m = D_m/2$) | 안으로 밀려 들어가는 강체 테이퍼 원통의 최종 외경 ($D_m > D_{i0}$) |
| 테이퍼 반각 | $\alpha$ | 맨드렐 경사면과 중심축 사이의 각도 |
| 마찰계수 | $\mu$ | 맨드렐–튜브 접촉면 쿨롱 마찰계수 (윤활 0.08~0.12, 건식 0.15~0.25) |
| 평균 유동응력 | $\sigma_0$ | 가공경화 반영 평균 소성강도 $\sigma_0 = \sigma_y + \frac{K}{n+1}\varepsilon_\theta^n$ |

- 확관 전/후 평균 반경: $R_0 = r_{i0} + t_0/2$, $\; R_1 = r_m + t_0/2$
- 튜브 단면적: $A_0 = 2\pi R_0 t_0$, $\;$ 원주 진변형률: $\varepsilon_\theta = \ln(R_1/R_0)$

### 2.2 정상 확관력 3성분 분해 ($F_{\text{ss}} = F_{\text{hoop}} + F_{\text{fric}} + F_{\text{bend}}$)

1. **원주 팽창 + 콘 마찰 (박벽 슬랩 평형 ODE 엄밀해)**:
   $$F_{\text{hoop+fric}} = \lambda_y A_0 \sigma_0 \cdot \frac{1 + B}{B}\left[1 - \left(\frac{R_0}{R_1}\right)^B\right], \qquad B = \mu \cot\alpha$$
   - 무마찰 극한($B \to 0$)에서 순수 소성 팽창력 $F_{\text{hoop}} = \lambda_y A_0 \sigma_0 \ln(R_1/R_0)$으로 정확히 환원됩니다.
   - 마찰 성분은 $F_{\text{fric}} = F_{\text{hoop+fric}} - F_{\text{hoop}}$ 입니다.
2. **진입·이탈부 굽힘/펴짐 저항 ($F_{\text{bend}}$)**:
   - 전소성 모멘트 $M_p = \lambda_y \sigma_0 t_0^2 / 4$, 셸 굽힘 특성길이 $\ell_b = \sqrt{R_m t_0}$에 비례하며, $\alpha \to 0$ 또는 $\Delta R \to 0$에서 0으로 매끄럽게 수렴합니다.
   - $\alpha$가 작으면 마찰 폭증, 크면 굽힘 증가 → 중간에 힘이 최소가 되는 **최적각 $\alpha_{\text{opt}}$** 존재.
3. **고속 변형률 속도 효과 (Cowper–Symonds)**:
   $$\dot{\varepsilon}_\theta = \dot{x}\tan\alpha \cdot \frac{\ln(R_1/R_0)}{R_1 - R_0}, \qquad \text{DAF}(\dot{x}) = 1 + \left(\frac{\dot{\varepsilon}_\theta}{D}\right)^{1/q}$$
4. **구조 건전성 4대 안전율 & 정적 하중 검토**:
   - `SF_yield` (비확관부 축방향 항복), `SF_euler` (Johnson 비탄성 컷오프 포함 기둥 좌굴), `SF_local_buckle` (NASA SP-8007 knockdown 국부 셸 좌굴), `SF_ductility` (보수적 내면 원주 변형률 $\ln(r_m/r_{i0})$ 기준 파단 여유)
   - **정적 하중 미발동 여유율**: $\text{SF}_{\text{static}} = F_{\text{ss}} / F_{\text{static}} \ge 1.25$ (평상시 자중/운전하중으로 소성 확관이 발생하지 않도록 보장)

### 2.3 방법 ①: 3축 직교 6패드 + 양끝 구면 조인트 (3D 2력 부재)

- 압축 전용 확관 패드 6개(`+X, -X, +Y, -Y, +Z, -Z`) 양끝에 구면 플레인 베어링(ISO `GEH`)을 연결합니다.
- 변위 벡터 $\mathbf{u} = (u_x, u_y, u_z)$에 대해 각 패드 $i$의 현재 핀간 벡터 $\mathbf{L}_i = L_{i0}\hat{\mathbf{e}}_{i0} + \mathbf{u}$로부터:
  - 실제 압축 스트로크: $s_i = L_{i0} - \|\mathbf{L}_i\|$
  - 구면 조인트 스윙(틸트) 각도: $\theta_i = \arccos(\hat{\mathbf{e}}_i \cdot \hat{\mathbf{e}}_{i0})$
  - 3D 운동방정식: $m\ddot{\mathbf{u}} + \sum_{i=1}^6 F_i(s_i, \dot{s}_i, s_{\text{pl},i})\hat{\mathbf{e}}_i = -m\mathbf{a}_{\text{base}}(t) + m\mathbf{g}$
- 양끝이 구면 관절이므로 어느 방향에서 충격이 와도 패드는 **휘지 않고 순수 축력으로만 작동**하며, 직교 패드는 그네처럼 $\theta_i$만큼 회전만 합니다.

---

## 3. 사용 방법 A — 인터랙티브 HTML 스튜디오 (1축 / 3축)

별도 설치 없이 브라우저에서 바로 열어 쓰는 도구입니다.

### 3.1 1축 단품 스튜디오 (`web_app/crash_pad_offline.html`)

1. **치수 · 재질 입력 (좌측 1번 카드)**
   - 슬라이더를 밀거나 옆 **숫자 입력칸에 직접 입력**합니다. 현재 최대값보다 큰 숫자를 입력하면 슬라이더 범위가 자동 확장되며, 상단 **「슬라이더 최대값 설정」**에서 전체 최대값을 일괄 지정할 수도 있습니다.
   - **임의 재질 추가**: **「물성 편집/추가」** 클릭 → 필수 5개(`E`, `ν`, `ρ`, `σ_y`, `ε_f`)와 선택 4개(`K`, `n`, `D`, `q`)를 입력 후 **「목록 추가」** 클릭. *(경화/속도효과를 모르면 `K = 0`, `변형률 속도효과` 체크 해제)*
2. **정적 하중 & 충격 파형 입력 (좌측 2번 카드)**
   - **정적 하중 지지 검토**: 자중 배수(수직 설치 `1.0 g`, 수평 설치 `0 g`)와 추가 정하중을 입력하면 미발동 여유율과 탄성 처짐이 실시간 판정됩니다.
   - **파형 선택**: `rect`, `half_sine`, `haversine`, `triangle`, `double_sine`, `double_triangle`, `triple_triangle` 지원.
   - 다중 파형 선택 시 **개별 피크(Lobe) 편집기**가 열려 1차·2차·3차 피크 크기($\pm A_k$ [g]), 지속시간($\Delta t_k$ [ms]), 삼각파 정점비($r_k$)를 자유롭게 입력할 수 있습니다.
3. **제한 공간 기반 추천 설계 형상 3종 (좌측 3번 카드 → 우측 상단)**
   - 허용 외경 $D_{\max}$, 허용 설치 길이 $L_{\max}$, 목표 최대 가속도 [g] 입력 후 **「제한 공간 내 추천 설계 형상 3종 생성」** 클릭.
   - **① 최소 질량형 / ② 최소 스트로크형 / ③ 최소 가속도형** 카드에서 **「이 형상 적용 및 단면 보기」**를 누르면 단면도·확대도·모든 그래프에 즉시 반영됩니다.

### 3.2 3축 6패드 스튜디오 (`web_app/crash_pad_3d_offline.html`)

1. **고정 조건 설정 (좌측 1번 카드)**: 질량 $m$, 1g 중력 포함 여부, 재질 선택 후 `[X축]` `[Y축]` `[Z축]` 탭에서 각 축의 파형과 개별 로브($A_k, \Delta t_k, r_k$)를 설정합니다.
2. **공간 제약 & 출력 목표 최적화 (좌측 2번 카드)**:
   - 수평·수직 패드 최대 설치 길이($L_{\max,XY}, L_{\max,Z}$)와 최대 외경($D_{\max,XY}, D_{\max,Z}$), 원하는 수평/수직 출력 가속도 [g], 허용 구면 틸트각 $\theta_{\max}$ [°]를 입력하고 **「공간 제약 · 목표 가속도 · 최대 틸트각 기반 3축 최적화」** 클릭.
3. **결과 확인 & 완화 가이드**:
   - 우측 상단 카드에 PASS 여부 또는 **불가 시 구체적인 조건 완화 수치(필요 $L_{\max}$, 완화 틸트각, 목표 G, 재질 변경)**가 표시됩니다.
   - **「▶ 재생」** 버튼이나 시간 슬라이더로 XZ 정면도·XY 평면도에서 6개 패드의 확관 및 구면 조인트 스윙을 애니메이션으로 확인합니다.
   - 하단 표에서 각 패드별 추천 **ISO `GEH` 구면 플레인 베어링 규격 및 안전율($C_0/F$)**을 확인합니다.

---

## 4. 사용 방법 B — Python 엔진 · 배치 최적화 · 고해상도 플롯

### 4.1 기본 데모 & 전체 단위 테스트 실행

프로젝트 루트(`/Users/yonghwaheo/Documents/antigravity` 또는 오프라인 PC의 상위 폴더)에서 실행합니다.

```bash
# 1) 전체 22개 단위 테스트 (SymPy ODE 엄밀해, 에너지 보존, 1D/3D 최적화)
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 -m unittest discover -s crash_pad/tests -v

# 2) 1축 1000 kg / 10g 50ms 최적화 데모 + PNG 대시보드 저장
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 crash_pad/examples/run_demo_10g_pulse.py

# 3) 방법 ① 3축 6패드 동시 충격 데모 + 3D PNG 대시보드 저장
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 crash_pad/examples/run_demo_3d_method1.py
```

*(Windows PowerShell에서는 `set PYTHONPATH=.` 후 `python -m unittest discover -s crash_pad/tests -v`로 실행)*

### 4.2 Python 코드에서 사용자 정의 재질 + 3축 공간 최적화 호출 예시

```python
from crash_pad import (
    Assembly3DConfig,
    Goals3D,
    PulseLobe,
    PulseSpec,
    SpaceEnvelope3D,
    create_custom_material,
    optimize_assembly_3d,
)
from crash_pad.viz import plot_assembly_3d_dashboard

# 1) 임의 재질 정의 (필수 5개 물성만으로 생성 가능)
mat = create_custom_material(
    "Custom SS400",
    E_GPa=205.0, nu=0.30, rho=7850.0, sigma_y_MPa=245.0, eps_fracture=0.28,
    K_hard_MPa=300.0, n_hard=0.26, rate_sensitive=True,
)

# 2) 3축 비대칭 다중 파형 입력
px = PulseSpec("double_triangle", lobes=(PulseLobe(8.0, 0.025, 0.45), PulseLobe(-6.0, 0.030, 0.50)))
py = PulseSpec("half_sine", amplitude_g=5.0, duration=0.040)
pz = PulseSpec("rect", amplitude_g=10.0, duration=0.050)

# 3) 공간 제약 & 목표 출력 가속도·틸트각 기반 3축 자동 최적화
opt = optimize_assembly_3d(
    envelope=SpaceEnvelope3D(max_length_xy_m=1.25, max_length_z_m=0.90, max_od_xy_m=0.12, max_od_z_m=0.12),
    goals=Goals3D(max_accel_xy_g=4.0, max_accel_z_g=4.0, max_tilt_deg=15.0),
    config=Assembly3DConfig(mass=1000.0, include_gravity=True),
    pulse_x=px, pulse_y=py, pulse_z=pz,
    material=mat,
)

print("충족 여부:", opt.feasible)
for line in opt.relaxation_advice:
    print(" -", line)

plot_assembly_3d_dashboard(opt.assembly, opt.result, target_accel_g=4.0, save_path="my_3d_result.png")
```

---

## 5. 오프라인 Windows 11 PC로 옮기는 방법

용도에 따라 **2가지 방법** 중 선택하시면 됩니다.

### 방법 1 — HTML 스튜디오만 사용 (설치 라이브러리 **0개**, 가장 간편)

1. 인터넷 PC(또는 현재 Mac)에서 아래 2개 파일(또는 `crash_pad/web_app/` 폴더 통째로)을 USB/보안매체로 복사합니다.
   - `crash_pad/web_app/crash_pad_offline.html` (1축 단품 스튜디오)
   - `crash_pad/web_app/crash_pad_3d_offline.html` (3축 6패드 스튜디오)
2. 오프라인 Windows 11 PC에 붙여넣고 **Edge 또는 Chrome에서 더블클릭**하면 끝입니다.
   - 외부 CDN, 인터넷, Python 설치가 **전혀 필요 없습니다.**

### 방법 2 — Python 엔진 + SciPy 정밀 최적화 + Matplotlib PNG 출력까지 전체 이식

#### 필요한 Python 라이브러리
- **필수 (3개)**: `numpy`, `scipy`, `matplotlib`
- **선택 (1개)**: `sympy` *(단위 테스트의 기호 미분방정식 검증 실행 시에만 필요. 실사용 해석·최적화에는 불필요)*

#### 오프라인 이식 절차 (인터넷 PC → 오프라인 Windows 11 PC)

**Step 1. 인터넷이 되는 PC에서 Windows용 `.whl` 패키지 받기**
*(오프라인 PC에 설치된 Python 버전에 맞춰 `--python-version` 지정, 예: Python 3.11 → `3.11`)*

```bash
mkdir -p crash_pad_wheelhouse
pip download numpy scipy matplotlib sympy \
  -d crash_pad_wheelhouse \
  --platform win_amd64 \
  --python-version 3.11 \
  --only-binary=:all:
```

*(이미 오프라인 PC에 Anaconda / Miniconda가 설치되어 있다면 `numpy`, `scipy`, `matplotlib`, `sympy`가 기본 포함되어 있으므로 Step 1·3을 생략하고 Step 2만 수행하면 됩니다.)*

**Step 2. 보안매체로 복사**
- `crash_pad/` 폴더 전체
- `crash_pad_wheelhouse/` 폴더 (Step 1에서 받은 `.whl` 모음)

**Step 3. 오프라인 Windows 11 PC에서 가상환경 생성 및 오프라인 설치 (PowerShell)**

```powershell
# 작업 폴더(예: C:\work)에 crash_pad\ 와 crash_pad_wheelhouse\ 복사 후:
cd C:\work
python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install --no-index --find-links=crash_pad_wheelhouse numpy scipy matplotlib sympy
```

**Step 4. 설치 검증**

```powershell
$env:PYTHONPATH = "."
python -m unittest discover -s crash_pad/tests -v
python crash_pad/examples/run_demo_3d_method1.py
```

`Ran 31 tests ... OK`가 출력되면 오프라인 이식이 100% 완료된 것입니다.

---

## 6. ANSYS 요소화 — USER300 UPF & 무빌드 COMBIN39 가이드

확관형 크래시패드를 ANSYS Workbench Mechanical / MAPDL에서 2-노드 선 요소(`UX, UY, UZ` 3자유도 → **양끝 구면 조인트 2력 부재** 자동 구현)로 바로 해석할 수 있습니다.

### 6.1 구성 파일 (`crash_pad/upf/`)
- `userelem.F`: ANSYS 공식 60-인자, 고정형식($\le 72$열) Fortran `USER300` 요소 (`NLGEOM,ON` 대변형 기하강성 + Cowper–Symonds 속도감쇠 행렬 `eDamp` + 틸트각·바닥치기 `RsltVar` 출력)
- `upf_config.py` / `element_twin.py`: `RealConst(1..14)`, `saveVars(1..8)`, `RsltVar(1..8)` 단일 진실 공급원 & Python 1:1 디지털 트윈
- `apdl_export.py`: Workbench Spring용 `USER300` Snippet, 방법 ① 6패드 일괄 치환 매크로, **DLL 불필요 `COMBIN39` 간편 근사 Snippet** 자동 생성
- `build_upf_win_v261.bat`: 오프라인 Windows 11 (ANSYS 2026 R1 `v261` / 2024 R2 `v242`) 원클릭 UPF DLL 빌드 배치파일

### 6.2 `RealConst(1..14)` & `RsltVar(1..8)` 규격 (기본 단위계: `mm-tonne-s-N-MPa`)
- `R(1..6)`: `D_i0` [mm], `t_0` [mm], `D_m` [mm], `alpha_deg` [°], `L_stroke` [mm], `L_tube` [mm]
- `R(7..12)`: `mu` [-], `E_mod` [MPa], `sigma_y` [MPa], `K_hard` [MPa], `n_hard` [-], `cs_D` [s⁻¹] *(0이면 속도효과 해제)*
- `R(13..14)`: `cs_q` [-], `n_par` [ea]
- `KEYOPT(1)`: `0` = 압축 전용(방법 ① 6패드), `1` = 인장·압축 양용 / `KEYOPT(2)`: `0` = Tresca, `1` = von Mises
- `RsltVar(1..8)` (NMISC 후처리): `stroke`, `s_pl_pos`, `f_axial`, `k_t_axial`, `tilt_deg`, `tilt_max`, `bot_flag`, `tot_work`

### 6.3 오프라인 Windows 11에서 ANSYS UPF DLL 빌드 및 Workbench 적용

1. **사전 설치**: Windows 11 PC에 **Visual Studio 2022 (C++ 데스크톱 개발)** + **Intel oneAPI Base & HPC Toolkit** 설치.
2. **DLL 빌드**: `crash_pad\upf\build_upf_win_v261.bat` 실행 → `crash_pad\upf\build_dll\` 안에 `.dll` 생성.
   *(참고: oneAPI 2025+ 환경에서 ANSYS의 `ANSUSERSHARED.bat`이 `ifort`를 호출하면 복사본에서 `ifx`로 교체)*
3. **환경변수 등록 (PC당 1회)**:
   ```cmd
   setx ANS_USER_PATH_261 "C:\work\crash_pad\upf\build_dll"
   ```
   등록 후 ANSYS Workbench를 재시작합니다.
4. **Command Snippet 생성 및 삽입**:
   ```bash
   PYTHONPATH=. python3 crash_pad/examples/export_ansys_snippets.py
   ```
   - **단품 패드**: Workbench **Connection → Spring** 하위에 `workbench_user300_single.inp` 붙여넣기 + Analysis Settings에서 **Large Deflection (`NLGEOM,ON`)** 활성화.
   - **방법 ① 3축 6패드**: 수평 4개 스프링을 Element Named Selection `CM_PAD_XY`, 수직 2개 스프링을 `CM_PAD_Z`로 묶고 `workbench_user300_method1_6pad.inp` 삽입.
   - **DLL 빌드 없이 준정적 간이 해석만 할 때**: `workbench_combin39_nodll.inp` (내장 `COMBIN39` 근사) 그대로 붙여넣기.

---

## 7. 실무 설계 체크리스트 & 트러블슈팅

| 항목 | 실무 가이드 |
|---|---|
| **허용 틸트각 $\theta_{\max}$ 선정** | 일반 `GE` 구면 베어링: **6°~8°** / 고경사 `GEH` 구면 베어링(기본 권장): **14°~15°** / 하이-미스얼라인먼트 스페이서·유니버설 조인트: **20°~30°** |
| **조인트 체결 방식** | 큰 충격 하중에서는 얇은 나사 목의 저가형 로드엔드 대신 **클레비스(귀) + ISO `GEH` 베어링 압입 + 고장력 핀** 조합을 사용하세요. |
| **연강(S235/S355) 속도경화 주의** | 연강은 Cowper–Symonds 속도경화가 커서 고속 충돌 시 동적 반력이 준정적 $F_{\text{ss}}$의 약 1.8~2.2배까지 올라갑니다. 1g 정적 지지와 낮은 목표 가속도(예: ≤2.5g)를 동시에 맞추기 어려우면 **속도민감도가 매우 낮은 알루미늄(`Al6061-T6`)**이 유리합니다. |
| **3축 최적화 불가 시 대처** | 스튜디오 상단 **「조건 완화 가이드」**의 제안 수치대로 ① 해당 축 핀간 공간 $L_{\max}$ 확대, ② 허용 틸트각 상향(고경사 조인트 적용), ③ 목표 출력 가속도 소폭 완화 중 하나를 조정한 뒤 재최적화하세요. |
| **추후 FEM 검증 연계** | 본 워크벤치에서 도출한 최적 치수($D_{i0}, t_0, D_m, \alpha$)를 최종 후보로 고정한 뒤, ANSYS Explicit / LS-DYNA 등 비선형 FEM에서 최종 상세 검증(마찰열, 실제 필렛 반경, 클레비스 응력)을 수행하는 흐름을 권장합니다. |
