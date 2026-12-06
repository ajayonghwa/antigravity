# 3D 고무 면진요소(VRM-MSEM) 사용자 설명서

> **대상 모델:** 수평 2축 연성 전단 + 수직 1축 인장/압축 비대칭 고무 면진요소 (`USER300` UPF)  
> **개발/피팅 환경:** macOS (Apple Silicon) / Windows 11 (Python 3.11+, NumPy, SciPy)  
> **해석 배포 환경:** 오프라인 Windows 11 ANSYS Mechanical / MAPDL (`2026 R1 / v261` 또는 `2024 R2 / v242`)

---

## 목차
1. [모델 선정 배경 및 핵심 이론](#1-모델-선정-배경-및-핵심-이론)
2. [18개 파라미터(`RealConst`) 및 단위계 규격](#2-18개-파라미터realconst-및-단위계-규격)
3. [시험데이터(CSV) 준비 및 파라미터 자동 피팅](#3-시험데이터csv-준비-및-파라미터-자동-피팅)
4. [Windows 11 ANSYS UPF DLL 빌드 절차](#4-windows-11-ansys-upf-dll-빌드-절차)
5. [ANSYS Workbench Mechanical 적용 방법](#5-ansys-workbench-mechanical-적용-방법)
6. [검증 결과 및 트러블슈팅 체크리스트](#6-검증-결과-및-트러블슈팅-체크리스트)
7. [오프라인 Local LLM 연동 (데이터 → 피팅 → APDL 자동 생성)](#7-오프라인-local-llm-연동-데이터--피팅--apdl-자동-생성)
8. [Workbench 3D 솔리드 기본 물성(`Yeoh` + `Prony`) 자동 산출 (레거시 길 ①)](#8-workbench-3d-솔리드-기본-물성yeoh--prony-자동-산출-레거시-길-①)

---

## 1. 모델 선정 배경 및 핵심 이론

### 1.1 왜 Song & Der Kiureghian (2006) 대신 Vaiana–Rosati + MSEM인가?

| 비교 항목 | Song & Der Kiureghian (2006) | 본 워크벤치 (Vaiana–Rosati + MSEM, 2021~2023) |
| :--- | :--- | :--- |
| 지배방정식 | 1차 미분방정식(ODE) 수치적분 필요 | **폐형식(Closed-form) 대수식** — ODE 적분 오차 없음 |
| 수평 2축 연성 | 기본 1축 (독립 X/Y 스프링 시 45° 과대평가) | **$N=12$ 방사형 MSEM + 등방성 방사 경화** |
| 인장/압축 비대칭 | $\beta_1 \sim \beta_6$ 부호 조합 (경계 역전/발산 위험) | **경계곡선 $c^+(u) > c^-(u)$ 수학적 항시 보장** |
| ANSYS Implicit 수렴성 | $\operatorname{sgn}(\cdot)$ 불연속으로 Newton-Raphson 부담 | **해석적 일관 접선강성($K_t$) + 대칭 강성행렬** |
| 스텝 크기 의존성 | Substepping 필요 | **단조 구간 Semigroup 불변** (1스텝 = 500스텝 일치) |

### 1.2 지배방정식 요약

#### (A) 폐형식 이력 진화식 (공통 엔진)
이전 수렴 스텝 상태 $(u_n, f_n)$과 현재 시도 변위 $u$ ($\Delta u = u - u_n$)에 대해:
* **로딩 ($\Delta u > 0$):**
  $$f(u) = c^+(u) - \left[c^+(u_n) - f_n\right] e^{-\alpha^+ \Delta u}, \qquad k_t(u) = \frac{dc^+(u)}{du} + \alpha^+\left[c^+(u) - f(u)\right]$$
* **언로딩 ($\Delta u < 0$):**
  $$f(u) = c^-(u) + \left[f_n - c^-(u_n)\right] e^{+\alpha^- \Delta u}, \qquad k_t(u) = \frac{dc^-(u)}{du} + \alpha^-\left[f(u) - c^-(u)\right]$$

#### (B) 수평 2축 전단 ($u_x, u_y$): MSEM + 완전 등방성 방사 대변형 경화
수평면에 $N$개(기본 12개)의 1D 대칭 VRM 전단 스프링을 각도 $\theta_m = \frac{(m-1)\pi}{N}$ ($m=1,\dots,N$)로 배치하고, 대변형 S자 경화는 방사 변위 $r = \sqrt{u_x^2 + u_y^2}$에 직접 적용합니다.

$$u_m = u_x \cos\theta_m + u_y \sin\theta_m, \qquad k_{b,s} = \frac{2}{N} k_{h,b}, \quad f_{0,s} = \frac{\pi}{2N} f_{h,0}$$

$$\begin{Bmatrix} F_x \\ F_y \end{Bmatrix} = \sum_{m=1}^{N} f_m \begin{Bmatrix} \cos\theta_m \\ \sin\theta_m \end{Bmatrix} + f_H(r)\begin{Bmatrix} u_x / r \\ u_y / r \end{Bmatrix}, \qquad f_H(r) = 2\beta_{1h}\sinh(\beta_{2h} r)$$

$$\mathbf{K}_{xy} = \sum_{m=1}^{N} k_{t,m} \begin{bmatrix} \cos^2\theta_m & \cos\theta_m\sin\theta_m \\ \cos\theta_m\sin\theta_m & \sin^2\theta_m \end{bmatrix} + \frac{f_H(r)}{r}\mathbf{I} + \left(f_H'(r) - \frac{f_H(r)}{r}\right)\frac{\mathbf{u}\mathbf{u}^T}{r^2}$$

#### (C) 수직 1축 인장/압축 ($u_z$): 비대칭 Vaiana–Rosati 모델
인장($u_z > 0$)과 압축($u_z < 0$)의 강성·루프 폭·경화를 매끄럽게 분리합니다:
$$f_{\text{mid}}(u) = k_{v,bc} u + \frac{k_{v,bt} - k_{v,bc}}{\gamma_s}\ln\!\left(\frac{1 + e^{\gamma_s(u - u_s)}}{1 + e^{-\gamma_s u_s}}\right) + f_{\text{hard}}(u)$$
$$h(u) = f_{v,0c} + (f_{v,0t} - f_{v,0c})\,\sigma(\gamma_s(u - u_s)), \qquad c^\pm(u) = f_{\text{mid}}(u) \pm h(u)$$

* `KeyOpt(1) = 0` (기본): 전역 X, Y = 수평 전단면, 전역 Z = 수직축 (**영길이(zero-length) 절점 일치 요소 지원**)
* `KeyOpt(1) = 1`: Node 1 → Node 2 방향을 국부 수직축(Z)으로 자동 회전 변환

---

## 2. 20개 파라미터(`RealConst`) 및 단위계 규격

**표준 단위계:** `mm-tonne-s-N-MPa` (변위 `mm`, 힘 `N`, 강성 `N/mm`, 시간 `s`).  
*(하위 호환: 기존 18개 `R/RMORE` 스니펫을 그대로 넘겨도 Fortran `userelem.F`가 `R(19)=eta_t=0`, `R(20)=eta_c=0`으로 자동 처리합니다.)*

| APDL `R` 번호 | 변수명 | 물리적 의미 | 단위 (`mm-N`) | 조건 |
| :---: | :--- | :--- | :---: | :---: |
| `R(1)` | `n_springs` | 수평 방사형 스프링 개수 (권장 `12`) | — | `4 ~ 16` |
| `R(2)` | `kh_b` | 수평 전단 항복 후 점근 강성 | `N/mm` | `> 0` |
| `R(3)` | `fh_0` | 수평 전단 히스테리시스 반폭(특성강도) | `N` | `> 0` |
| `R(4)` | `alpha_h` | 수평 전단 로딩/언로딩 곡률 전이율 | `1/mm` | `> 0` |
| `R(5)` | `beta1_h` | 수평 등방성 방사 대변형 S-경화 하중 진폭 (없으면 `0`) | `N` | `>= 0` |
| `R(6)` | `beta2_h` | 수평 등방성 방사 대변형 S-경화 지수율 (없으면 `0`) | `1/mm` | `>= 0` |
| `R(7)` | `kv_bt` | 수직 **인장**($u_z > 0$) 점근 강성 | `N/mm` | `> 0` |
| `R(8)` | `kv_bc` | 수직 **압축**($u_z < 0$) 점근 강성 | `N/mm` | `> 0` |
| `R(9)` | `gamma_s` | 인장↔압축 강성 전환 날카로움 | `1/mm` | `> 0` |
| `R(10)` | `u_s` | 인장↔압축 전환 중심 변위 오프셋 | `mm` | 임의 |
| `R(11)` | `fv_0t` | 수직 **인장** 원점 부근 기본 잔류 루프 반폭 | `N` | `> 0` |
| `R(12)` | `fv_0c` | 수직 **압축** 원점 부근 기본 잔류 루프 반폭 | `N` | `> 0` |
| `R(13)` | `alpha_vp` | 수직 로딩($\Delta u_z > 0$) 전이율 | `1/mm` | `> 0` |
| `R(14)` | `alpha_vm` | 수직 언로딩($\Delta u_z < 0$) 전이율 | `1/mm` | `> 0` |
| `R(15)` | `beta1_vt` | 수직 인장 대변형 경화 진폭 (없으면 `0`) | `N` | `>= 0` |
| `R(16)` | `beta2_vt` | 수직 인장 대변형 경화율 (없으면 `0`) | `1/mm` | `>= 0` |
| `R(17)` | `beta1_vc` | 수직 압축 대변형 경화 진폭 (없으면 `0`) | `N` | `>= 0` |
| `R(18)` | `beta2_vc` | 수직 압축 대변형 경화율 (없으면 `0`) | `1/mm` | `>= 0` |
| `R(19)` | `eta_t` | 수직 **인장 나뭇잎형 루프 성장 기울기** (기존 상수폭은 `0`) | `N/mm` | `0 <= eta_t < kv_bt` |
| `R(20)` | `eta_c` | 수직 **압축 나뭇잎형 루프 성장 기울기** (기존 상수폭은 `0`) | `N/mm` | `0 <= eta_c < kv_bc` |

---

## 3. 시험데이터(CSV) 준비 및 파라미터 자동 피팅

### 3.1 CSV 파일 형식 규격

1. **수평 전단 시험 CSV (1축 반복 전단):**
   ```csv
   ux_mm,fx_N
   0.0,0.0
   2.5,5200.0
   ...
   ```
   *(수평 2축 궤적 시험이라면 4열 `ux_mm,uy_mm,fx_N,fy_N` 형식도 `horizontal_biaxial=True`로 그대로 지원합니다.)*

2. **수직 인장/압축 시험 CSV (부호 규약 필수: `+` 인장, `-` 압축):**
   ```csv
   uz_mm,fz_N
   0.0,0.0
   0.5,3100.0
   ...
   -0.5,-18500.0
   ```

### 3.2 Python으로 자동 피팅 및 Workbench Snippet 생성

```python
from elastomeric_vrm.src.fitter import fit_isolator_3d_from_csv
from elastomeric_vrm.src.apdl_export import save_workbench_snippet

# 1) 시험 CSV -> 18개 파라미터 자동 피팅 (DE 전역탐색 + TRF 국부최적화)
params, h_res, v_res = fit_isolator_3d_from_csv(
    horizontal_csv="data/shear_test.csv",
    vertical_csv="data/axial_test.csv",
    horizontal_biaxial=False,   # 4열 2축 시험이면 True
    n_springs=12,
    include_hardening_h=True,   # 대변형 S-경화가 없으면 False
    include_hardening_v=True,
)

print("수평 피팅 진단:", h_res.diagnostics)
print("수직 피팅 진단:", v_res.diagnostics)

# 2) Workbench Connection > Spring 용 Command Snippet 저장 (_sid)
save_workbench_snippet(params, "out/spring_snippet.inp", keyopt1=0)

# 또는 Named Selection 일괄 치환용 Command Snippet 저장
save_workbench_snippet(
    params, "out/all_isolators_snippet.inp", keyopt1=0, target_cm_name="CM_ISOLATORS"
)
```

### 3.3 피팅 진단 지표 해석 기준
* **`nrmse_pct` (정규화 RMSE):** 일반적으로 **2% 이하**면 우수, **1% 이하**면 매우 정밀한 피팅입니다.
* **`r2` ($R^2$):** **0.99 이상** 권장.
* **`energy_err_pct` (누적 소산에너지 오차):** 면진 등가감쇠비($\xi_{\text{eq}}$)와 직결되므로 **5% 이내**인지 확인하세요.
* 압축 하중이 인장 하중보다 5~20배 큰 경우, 기본 옵션 `balance_tension_compression=True`가 인장 구간 잔차에 균형 가중치를 자동 부여해 인장 루프가 무시되지 않도록 합니다.

---

## 4. Windows 11 ANSYS UPF DLL 빌드 절차

> **라이선스:** 별도 ANSYS 유료 애드온 불필요(기본 MAPDL/Mechanical 라이선스에 UPF 포함).  
> **컴파일러:** Visual Studio 2022 + Intel oneAPI(무료 다운로드 가능).

### 4.1 사전 설치 (빌드용 Windows 11 PC 1대에만 설치)
1. **Microsoft Visual Studio 2022** (Community 또는 Professional)
   * 워크로드에서 반드시 **"C++를 사용한 데스크톱 개발 (Desktop development with C++)"** 체크.
2. **Intel oneAPI Base Toolkit** + **Intel oneAPI HPC Toolkit** (Fortran 컴파일러 포함).
   * **버전 궁합 주의:**
     * **ANSYS 2025 R1 / 2026 R1 (`v251`/`v261`) + oneAPI 2025+:** 신형 **`ifx`** 컴파일러 사용. 만약 `ANSUSERSHARED.bat` 내부에 아직 `ifort`가 남아있다면 복사본에서 `ifort` → `ifx`로 치환.
     * **ANSYS 2024 R2 (`v242`) 이하:** 구형 **`ifort`**가 포함된 **oneAPI 2024 이하** 설치 권장 (`build_upf_win_v261.bat`의 `ANSYS_VER=242`로 변경).

### 4.2 DLL 빌드 및 등록
1. `elastomeric_vrm/upf/` 폴더를 Windows PC로 복사합니다.
2. `upf\build_upf_win_v261.bat` 상단의 `ANSYS_VER`, `ANSYS_ROOT`, `ONEAPI_SETVARS` 경로가 PC 환경과 맞는지 확인 후 실행합니다.
3. 빌드가 성공하면 `upf\build_dll\` 폴더에 UPF `.dll`이 생성됩니다.
4. Windows 명령 프롬프트(CMD)에서 환경변수를 1회 등록합니다 (예: `v261` 기준):
   ```bat
   setx ANS_USER_PATH_261 "C:\경로\elastomeric_vrm\upf\build_dll"
   ```
5. **ANSYS Workbench / MAPDL을 완전히 종료 후 재시작**합니다.
6. *(다른 해석 PC 배포 시)* 컴파일러 설치 없이 `build_dll` 폴더만 복사하고 위 `setx` 한 줄만 실행하면 동일 ANSYS 버전에서 그대로 동작합니다.

---

## 5. ANSYS Workbench Mechanical 적용 방법

### 방법 A: 개별 `Connection > Spring` 하위에 삽입 (가장 간단, 추천)
1. Workbench Mechanical에서 상부·하부 구조물 절점 사이에 **Connection → Spring** 생성 (2절점 `COMBIN14` 자동 생성, 임의 강성 입력).
2. 해당 Spring 오브젝트 우클릭 → **Insert → Commands (APDL)**.
3. `apdl_export.py`가 생성한 스니펫(`_sid` 사용, `/PREP7`·`/SOLU` 없음)을 그대로 붙여넣기:
   ```apdl
   USRELEM, 2, 3, LINE, 20, 36, 10, 0, 1, 0, 0
   USRDOF, DEFINE, UX, UY, UZ
   ET, _sid, USER300
   KEYOPT, _sid, 1, 0
   R,     _sid, 12,   850,   18000, 0.12, 1200, 0.025
   RMORE,       4000, 35000, 1.2,   0.3,  2500, 12000
   RMORE,       0.45, 0.65,  300,   0.15, 4500, 0.22
   RMORE,       450,  4200
   ```

### 방법 B: 면진요소가 수십 개일 때 Named Selection으로 일괄 치환
1. 면진요소(2절점 Spring 또는 2절점 `LINK180`)를 **Element Named Selection** (예: `CM_ISOLATORS`)으로 묶습니다.
   * ⚠️ **주의:** 3절점(방향 절점 포함) `BEAM188` Line Body는 `nNodes = 3`이므로 `USER300`(`nNodes = 2`)으로 치환하면 에러가 납니다. 반드시 **2절점 요소**만 사용하세요.
2. `generate_workbench_spring_snippet(params, target_cm_name="CM_ISOLATORS")` 출력 스니펫을 전처리 단계에 삽입합니다 (기존 `ETYP`/`RCON`과 충돌하지 않도록 `_ISO_ET`와 `_ISO_R`을 별도 할당하고 마지막에 `ALLSEL, ALL`로 선택 상태를 복구합니다).

### 해석 설정 및 후처리 팁
* **시간 스텝(Substep) 권장:** 본 모델은 단조 구간에서는 스텝 크기에 무관하지만, **한 스텝 내부에서 하중 반전(Peak 통과)**이 발생하면 반전점이 잘릴 수 있습니다. 동적/반복 해석에서는 **$\alpha \cdot |\Delta u| \lesssim 1$** 이하가 되도록 최대 시간 증분을 설정하세요.
* **후처리 변수 (`NRSLTVAR = 10`):**
  * `RsltVar(1..3)`: 국부 상대변위 `(ux, uy, uz)`
  * `RsltVar(4..6)`: 국부 복원력 `(Fx, Fy, Fz)`
  * `RsltVar(7..9)`: 국부 접선강성 대각성분 `(Kxx, Kyy, Kzz)`
  * `RsltVar(10)`: 누적 내부일/에너지

---

## 6. 검증 결과 및 트러블슈팅 체크리스트

### 6.1 가상(합성) 시험데이터 검증 요약
실제 시험 파일이 없는 상태에서, 전형적인 고무 면진요소(압축 강성 = 인장의 ~9배, 수평 다진폭 ±35/70/105 mm S-경화)에서 1% 가우시안 측정 잡음을 섞은 **가상 시험데이터**를 생성해 역추정 검증을 수행했습니다 (`examples/run_demo_and_plots.py`).

![Verification Plots](examples/verification_plots.png)

* **수평 전단 피팅:** `NRMSE = 0.514%`, `$R^2 = 0.99953$`, 소산에너지 오차 `0.14%`
* **수직 비대칭 피팅:** `NRMSE = 0.724%`, `$R^2 = 0.99939$`, 소산에너지 오차 `4.63%`
* **전체 자동화 테스트 (15/15 통과):**
  ```bash
  PYTHONPATH=. .unified_venv/bin/python -m unittest discover -s elastomeric_vrm/tests -v
  ```

### 6.2 트러블슈팅 체크리스트

| 증상 | 원인 | 해결 방법 |
| :--- | :--- | :--- |
| `USER300` 실행 시 기본 더미 요소로 돌거나 DLL 미인식 | `ANS_USER_PATH_261` 미등록 또는 Workbench 미재시작 | 환경변수 경로 확인 후 Workbench 완전 재시작 (`Solve.out` 상단의 UPF 로드 메시지 확인) |
| `keyEleErr = 1`로 해석 중단 | ① 3절점 요소(`BEAM188`)에 적용<br>② `KeyOpt(1)=1`인데 두 절점이 일치(영길이)<br>③ `R(1..18)` 중 양수 필수 파라미터가 `0` 이하 | ① 2절점 Spring/`LINK180` 사용<br>② 영길이 요소는 `KEYOPT, ..., 1, 0` 사용<br>③ `R`/`RMORE` 18개 값 누락 여부 확인 |
| `ANSUSERSHARED.bat` 실행 시 `ifort not recognized` | oneAPI 2025+에서 `ifort` 삭제됨 | `ANSUSERSHARED.bat` 복사본에서 `ifort` → `ifx` 수정 또는 oneAPI 2024 설치 |
| Workbench에서 스니펫 이후 경계조건/접촉 에러 | Spring 스니펫 안에 `/SOLU`를 넣음 | 오브젝트 하위 스니펫에는 `/PREP7`, `/SOLU`를 넣지 말 것 |

---

## 7. 오프라인 Local LLM 연동 (데이터 → 피팅 → APDL 자동 생성)

오프라인 Windows 11 PC(또는 macOS 로컬 Ollama)에서 시험 CSV 파일과 자연어 요청만 넘기면 **Local LLM + 결정론적 Python 피팅 엔진 + 고정 APDL 템플릿**이 결합해 Workbench 및 Classic MAPDL 커맨드를 자동 생성합니다.

### 7.1 왜 '제약된 JSON(Constrained JSON) + 고정 템플릿' 구조인가?
* **LLM이 담당하는 일:** CSV 헤더·샘플 행·최소/최대값을 보고 **시간 열 건너뛰기, 변위/하중 컬럼 인덱스, 단위(`kN`, `tf`, `m` 등 → `mm-N`), 인장/압축 부호 반전 여부, Workbench 적용 모드(`_sid` vs Named Selection)**를 JSON으로만 결정하고, 마지막에 피팅 결과 한국어 요약을 작성합니다.
* **Python이 담당하는 일:** 단위 환산, `DE + TRF` 수치 최적화, 그리고 **고정 템플릿에 검증된 18개 숫자만 채워 넣기**. LLM이 APDL 문법을 환각(Hallucination)할 원천 가능성이 0%입니다.
* **외부 의존성 제로:** Python 표준 라이브러리 `urllib.request`만 사용하며, 사내 프록시(`HTTP_PROXY`)가 켜진 PC에서도 `127.0.0.1`은 자동으로 프록시를 우회합니다.

### 7.2 실행 예시

#### (A) macOS — 로컬 Ollama `gemma4:e4b` 테스트
```bash
python elastomeric_vrm/run_llm_assistant.py \
  --horizontal elastomeric_vrm/examples/sample_data/sample_shear_kN.csv \
  --vertical   elastomeric_vrm/examples/sample_data/sample_axial_kN.csv \
  --backend ollama --model gemma4:e4b \
  --prompt "수평/수직 시험데이터를 피팅해서 Workbench Spring(_sid)과 Classic APDL 커맨드 둘 다 만들어줘" \
  --out elastomeric_vrm/examples/llm_output
```

#### (B) 오프라인 Windows 11 — PolyStrata / llama.cpp (`http://127.0.0.1:8080/v1`, Gemma 4 26B 등)
배치 파일 한 줄로 실행할 수 있습니다 (`run_llm_assistant_win.bat` 내부 `BACKEND`/`MODEL`만 환경에 맞게 1회 확인):
```bat
REM 1) 수직 통합 1파일 모드 (기존)
elastomeric_vrm\run_llm_assistant_win.bat data\shear.csv data\axial.csv "CM_ISOLATORS 일괄 치환용 커맨드로 뽑아줘"

REM 2) Case-1 분리 시험 3파일 모드 (인장 단독 + 압축 단독 + 비영점 시작 자동 처리 + 나뭇잎형 VRM)
elastomeric_vrm\run_llm_assistant_win.bat --split data\shear.csv data\tension.csv data\compression.csv "나뭇잎형 VRM 안정 사이클로 피팅해줘"
```

#### (C) macOS — 분리 시험 3파일 모드 `gemma4:e4b` 실행 예시
```bash
python elastomeric_vrm/run_llm_assistant.py \
  --horizontal elastomeric_vrm/examples/sample_data/sample_shear_kN.csv \
  --vertical-tension elastomeric_vrm/examples/sample_data/sample_tens_kN.csv \
  --vertical-compression elastomeric_vrm/examples/sample_data/sample_comp_kN.csv \
  --backend ollama --model gemma4:e4b \
  --prompt "분리된 인장/압축/전단 시험 CSV 3개를 나뭇잎형 VRM 안정 사이클로 피팅해줘" \
  --out elastomeric_vrm/examples/llm_output_split
```

### 7.3 자동 생성되는 출력 파일 (`--out` 폴더)
* `workbench_snippet.inp` — Workbench Mechanical (`Connection > Spring` `_sid` 또는 Named Selection) 복사용 APDL
* `mapdl_standalone.inp` — Classic Mechanical APDL (`/PREP7` ~ `/SOLU`) 독립 실행용 APDL
* `fit_report.json` — LLM 해석 계획, 20개 `RealConst`, `NRMSE`·`$R^2$`·소산에너지 오차·단조성 여유 기록

---

## 8. Workbench 3D 솔리드 기본 물성(`Yeoh` + `Prony`) 자동 산출 (레거시 길 ①)

커스텀 `USER300` 대신 고무 형상을 3D 솔리드로 직접 모델링하고 **Workbench `Engineering Data` 기본 내장 카드(`Yeoh 3rd Order` + `Prony Shear Relaxation` 또는 `Rayleigh/DMPRAT`)**를 입력하고 싶을 때, **[workbench_material_estimator.py](src/workbench_material_estimator.py)**가 피팅된 `Isolator3DParams`와 고무 치수로부터 입력 숫자표를 자동 산출합니다.

### 8.1 지원 형상 (단층 및 다층 적층 지원)
* `cylinder_geometry(diameter, layer_thickness, n_layers)` — 원통형 적층
* `hollow_cylinder_geometry(d_outer, d_inner, layer_thickness, n_layers, inner_bonded)` — 중공/납심 원통형 적층
* `rectangular_geometry(width_a, depth_b, layer_thickness, n_layers)` — 직사각형 적층
* `frustum_geometry(d_top, d_bot, layer_thicknesses, shim_thickness)` — **원뿔대 (단층 또는 2층 이상 적층, 각 층별 지름·경사 측면적·형상계수 $S_i$ 자동 계산)**
* `custom_layers_geometry(name, [(A_top, A_bot, A_free, t), ...])` — CAD 측정 임의 형상

### 8.2 실행 예시 (2층 원뿔대 고무)
```python
from elastomeric_vrm.src.workbench_material_estimator import (
    frustum_geometry,
    estimate_workbench_solid_material,
)

# 윗지름 180 mm, 아랫지름 240 mm, 고무 15 mm x 2층, 중간 철판 3 mm
geom = frustum_geometry(d_top=180.0, d_bot=240.0, layer_thicknesses=[15.0, 15.0], shim_thickness=3.0)

# 관심 주기 T = 2.0 s (0.5 Hz), 기준 전단변형률 100%, Prony 1항 (광대역은 n_prony=3)
est = estimate_workbench_solid_material(params, geom, target_period_sec=2.0, ref_shear_strain=1.0, n_prony=1)
print(est.format_korean_table())           # Workbench Engineering Data 복사용 숫자표
print(est.to_apdl_material_commands())     # APDL TB,HYPER(YEOH) + TB,PRONY 카드
```

