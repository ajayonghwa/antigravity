# fsi_ver0 종합 엔지니어링 리포트: 수중 구조물 유체-구조 연성(FSI) 모드·동해석 및 ANSYS 연동

---

## 1. 연구 배경 및 핵심 결론 요약

대형 수중 구조물 내부의 **얇은 관(또는 관 다발)**을 글로벌 단순화 모델에서 생략한 뒤 로컬 모델로 재해석할 때 발생하는 **"주변 구조물과의 유체 연성 누락 문제"**를 이론·수치해석·ANSYS 실무 연동 관점에서 정량 규명하고 해결 파이프라인을 구축했습니다.

### 핵심 요약 (Executive Findings)
1. **고전 해석해 기반 스크리닝 기준 (Phase 1)**:
   - 동심원 구속 효과($\alpha = M_{11}/M_1$)가 5% 이내로 줄어드는 간극비는 **$g/D \approx 2.79$**, 인접 2관 교차 연성($|M_{12}|/M_{11}$)이 5% 이내로 줄어드는 간극비는 **$g/D \approx 2.39$**입니다.
   - 따라서 **$g/D \lesssim 2.5\sim 3.0$** 구간에서는 단순 독립 자기 부가질량만으로 부족하며, 주변 구조물과의 유체 연성 행렬 $\mathbf{M}_a$를 반드시 검토해야 합니다.
2. **임의 형상 2D 라플라스 BEM 솔버 검증 (Phase 2)**:
   - 구멍 뚫린 임의 2D 유체 단면에서 $\nabla^2\phi = 0$을 푸는 해석적 패널 적분 BEM 솔버를 구현하여, **Fritz(1972) 동심원 대비 최대 오차 `0.0386%`**, **Chung & Chen(1977) 3관 배열 대비 최대 오차 `0.1238%`**(목표 `< 1%` 대비 8~25배 정밀)로 검증 완료했습니다.
   - 외통 내 육중한 사각 블록(`HeavyBlock`) 옆에 배치된 얇은 관(`Tube2`)에서, 블록–관 교차 부가질량이 **$M_{2,\text{Block}}/M_1 = -1.4438$**에 달해, 블록이 가속할 때 관의 배제 유체질량의 **1.44배에 해당하는 유체 압력 하중**이 관에 직접 전달됨을 확인했습니다.
3. **글로벌–로컬 동해석에서 $-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L$의 이중 물리 효과 (Phase 3)**:
   - 4관 다발(OD 24 mm, t 1.5 mm, L 1.2 m, SUS304)의 수중 1차 고유진동수는 건조(Dry) 대비 **약 `18.7%` 저하**되고, 관–관 유체 연성으로 인해 단일 주파수가 8개의 클러스터 모드로 분리됩니다.
   - 글로벌 가속도 입력 시 $-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L$를 생략하면 두 가지 상반된 오차가 발생합니다:
     - **육중한 블록 바로 옆 관(`Tube2`)**: 블록의 상대 증폭 가속도가 물을 밀어 추가 하중을 가하므로, 양단지지 조건에서 교차항 생략 시 **최대 굽힘응력이 `13.15%` 과소평가**되었습니다(`8.60 MPa → 9.90 MPa`).
     - **블록에서 먼 관(`Tube4`)**: 외통과 함께 물이 강체 이동할 때 발생하는 아르키메데스 부력 상쇄 효과가 빠져, 오히려 교차항 생략 시 응력이 과대평가되었습니다(`15.43 MPa → 7.85 MPa`).
4. **ANSYS `MATRIX27` 자동 연동 및 무오차 역산 검증 (Phase 4)**:
   - 6개 물체 × 17개 축방향 절점의 조밀한 부가질량 행렬을 **255개 `MATRIX27` 요소**(`outputs/ansys/matrix27_asymmetric_4tubes.mac`)로 자동 출력하고, 78개 실수 상수($C_1 \dots C_{78}$)를 역조립해 **상대 오차 `1.36e-16`**, **대칭 오차 `0.0`**, **양정치성(`min eig > 0`)**을 자동 검증했습니다.
5. **3D 끝단 누설 효과 검증 (Phase 5)**:
   - 경량 3D 축대칭 쌍극자 라플라스 FEM 솔버를 구축해 3D 엄밀 Bessel–Fourier 해석해와 **최대 오차 `0.264%`**로 일치함을 검증했습니다.
   - **$L/D \ge 10$**인 세장 관(양단지지 $C_L = 0.964$, 외팔보 $C_L = 0.853$)에서는 **2D 스트립 이론만으로 충분히 정확하고 안전측(보수적)**이며, **$L/D < 5$**인 짧은 관에서는 Dong(1978) 또는 3D 보정계수 $C_L$ 적용이 효과적입니다.

---

## 2. Phase 1: 고전 해석해 및 스크리닝 차트

상세 이론 및 ASME Sec. III 적용 기준은 [docs/01_theory_and_asme_guide.md](docs/01_theory_and_asme_guide.md)에 정리되어 있습니다.

### 2.1 동심 원통(Fritz 1972) 구속 계수 및 7관 다발(Chung & Chen 1977) 기준치

| 동심 간극비 $g/D$ | 구속 증폭률 $\alpha = M_{11}/M_1$ | 교차비 $|M_{12}|/M_{11}$ | 비고 |
| :---: | :---: | :---: | :--- |
| 0.10 | 5.5455 | 1.1803 | 극협 간극 — 부가질량 5.5배 급증 |
| 0.25 | 2.6000 | 1.3846 | 좁은 간극 — 모드 급락 |
| 0.50 | 1.6667 | 1.6000 | 중협 간극 |
| 1.00 | 1.2500 | 1.8000 | 구속 효과 25% 잔존 |
| 2.00 | 1.0833 | 1.9231 | 구속 효과 8.3% |
| 3.00 | 1.0417 | 1.9600 | 구속 효과 5% 미만 (스크리닝 임계 $g/D \approx 2.79$) |

* **7관 육각 다발 검증 (Chung & Chen 1977, $P/D = 1.25$, $R_{\text{vessel}}/r_{\text{tube}} = 5.0$)**:
  - 중심관 자기 부가질량 $M_{11}/M_1 = 1.7122$, 외곽관 $M_{xx}/M_1 = 1.5020$, 중심관–외통 교차항 $M_{1,\text{outer}}/M_1 = -2.9860$, 행렬 대칭 오차 **`1.57e-15`**.

![Phase 1 Screening Charts](outputs/figures/phase1_screening_charts.png)

---

## 3. Phase 2: 임의 형상 2D 라플라스 BEM 솔버 검증 및 비대칭 데모

### 3.1 해석해 대비 정확도 검증 (목표: `< 1.0%`)

| 벤치마크 케이스 | 기준해 (Reference) | 2D BEM 최대 상대 오차 | 판정 |
| :--- | :--- | :---: | :---: |
| 동심 원통 ($R_1=25\text{ mm}, R_2=40\text{ mm}$) | Fritz (1972) 해석해 | **0.0386%** | PASS |
| 원통 내부 3관 배열 (전체 행렬) | Chung & Chen (1977) | **0.0112%** | PASS |
| 원통 내부 3관 배열 (내부 관 블록) | Chung & Chen (1977) | **0.1238%** | PASS |

### 3.2 비대칭 단면 데모 (외통 $R=200\text{ mm}$ + 육중한 사각 블록 + 얇은 관 4개)

| 관 이름 | 위치 특징 | 자기 부가질량 $M_{ii,x}/M_1$ | 블록 교차 연성 $M_{i,\text{Block},x}/M_1$ | 외통 교차 연성 $M_{i,\text{Vessel},x}/M_1$ |
| :--- | :--- | :---: | :---: | :---: |
| **Tube1** | 블록 우측 상단 근접 | +1.0814 | **-0.9763** | -1.1066 |
| **Tube2** | 블록 우측 정중앙 초근접 | +1.1058 | **-1.4438** | -0.8407 |
| **Tube3** | 블록 우측 하단 근접 | +1.0814 | **-0.9763** | -1.1066 |
| **Tube4** | 2열 (Tube2 뒤쪽) | +1.0249 | **-0.4806** | -1.5313 |

![Phase 2 Asymmetric 2D BEM](outputs/figures/phase2_asymmetric_2d_bem.png)

---

## 4. Phase 3: 양단지지·외팔보 수중 모드 및 글로벌–로컬 동해석 비교

대상 구조물: SUS304 얇은 관 4개 다발 ($OD = 24\text{ mm}$, $t = 1.5\text{ mm}$, $L = 1.20\text{ m}$, 관 내부 물 포함), Phase 2 비대칭 단면의 $\mathbf{m}_{a,ss}$ 및 $\mathbf{m}_{a,sL}$ 적용.

### 4.1 Dry vs Wet 모드해석 및 최대 굽힘응력 비교

| 지지 조건 | Dry 1차 $f_n$ [Hz] | Wet 1차 클러스터 [Hz] | 주파수 저하율 | Tube2 최대 응력 (Dry) [MPa] | Tube2 최대 응력 (Wet 자기질량만) [MPa] | Tube2 최대 응력 (Full 연성) [MPa] |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Cantilever (외팔보)** | 12.950 | 10.519 ~ 11.296 | **-18.78%** | 25.77 | 37.32 | **37.79** |
| **Pinned-Pinned (양단지지)** | 36.352 | 29.545 ~ 31.723 | **-18.73%** | 4.25 | 8.60 | **9.90 (+13.15%)** |

![Phase 3 Beam Global-Local FSI](outputs/figures/phase3_beam_global_local_fsi.png)

---

## 5. Phase 4: ANSYS 실무 연동 (`MATRIX27` 자동 생성 & 템플릿)

상세 가이드는 [docs/02_ansys_integration_guide.md](docs/02_ansys_integration_guide.md)를 참고하세요.

* **자동 생성 매크로**: [outputs/ansys/matrix27_asymmetric_4tubes.mac](outputs/ansys/matrix27_asymmetric_4tubes.mac)
  - 17개 축방향 절점 × 6개 물체($\binom{6}{2}=15$쌍/절점) = **총 255개 `MATRIX27` 요소** 생성.
  - 78개 상삼각 실수 상수($C_1 \dots C_{78}$) 역조립 검증 오차: **`1.36e-16`**, 대칭 오차: **`0.0`**, 최소 고유치: **`+0.0135 kg > 0`**.
* **추가 실무 참고 APDL 템플릿 (`ansys_templates/`)**:
  - `matrix50_fluid_superelement.mac` (3D 유체 슈퍼엘레먼트 Generation/Use Pass)
  - `apdl_math_wet_modal.mac` (`*SMAT`/`*DMAT`/`*EIGEN` 외부 부가질량 합산 수중 모드해석)
  - `nonconformal_fsi_contact.mac` (`CONTA174`/`TARGE170` 비정합 3D 음향 FSI 벤치마크)

---

## 6. Phase 5: 경량 3D 라플라스 끝단 누설 검증 (2D vs Dong vs 3D FEM)

축대칭 $m=1$ 쌍극자 3D 라플라스 FEM 솔버로 3D 엄밀 Bessel–Fourier 해석해와 교차 검증한 결과, 전 $L/D$ 구간에서 **최대 상대 오차 `0.2640%`**를 달성했습니다.

| 세장비 $L/D$ | 2D 스트립 이론 | Dong (1978) 단독 원통 $C_L$ | 3D FEM 외팔보 (수조, 모드1) | 3D 엄밀 Bessel (협간극 $g/D=0.3$) | 3D FEM (협간극 $g/D=0.3$) | 3D FEM 외팔보 (협간극, 모드1) | 3D FEM 양단지지 (협간극, 모드1) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1.0** | 1.000 | 0.620 | 0.476 | 0.221 | 0.221 | 0.361 | 0.259 |
| **2.0** | 1.000 | 0.760 | 0.618 | 0.455 | 0.454 | 0.510 | 0.535 |
| **5.0** | 1.000 | 0.900 | 0.785 | 0.762 | 0.761 | 0.732 | 0.871 |
| **10.0** | 1.000 | 0.950 | 0.872 | 0.881 | 0.879 | 0.853 | 0.964 |
| **20.0** | 1.000 | 0.975 | 0.928 | 0.940 | 0.938 | 0.922 | 0.991 |

![Phase 5 3D End-Leakage](outputs/figures/phase5_3d_end_leakage.png)

---

## 7. 확장 실무 예제 (SpaceClaim DXF `mm-ton` · 나선형 코일 · 축대칭 3D 원판/돔)

### 7.1 SpaceClaim DXF (`mm, ton, s, N, MPa`) 자동 인식 & `MATRIX27`
* 입력: L자형 배플 + 중공관 4개(OD 24 mm, ID 21 mm) + 두께 있는 외통(OD 440 mm, ID 400 mm), `--dz 100.0 --prune-tol 0.01`
* 자동 판별: 타겟 4개, 주변 구조물 1개, 외통 내벽 1개 인식 / **외통 외벽 + 중공관 내경 총 5개 자동 무시**
* 비압축성 유효 주파수 (`SONC = 1482 m/s`): 국부 `7718.8 Hz`, 외통 공동 `1852.5 Hz`
* 출력: `outputs/dxf_demo/sample_spaceclaim_L_baffle_Ma_per_mm.csv` (`[ton/mm]`), `sample_spaceclaim_L_baffle_matrix27.mac` (`[mm, ton]`, 역산 오차 `1.81e-16`)

![SpaceClaim DXF Check](outputs/dxf_demo/sample_spaceclaim_L_baffle_dxf_check.png)

### 7.2 나선형 코일 (원통 휘감은 관) 2D 자오면 BEM + 3D 회전 `MATRIX27`
* 형상: $R_{\text{cyl}}=200\text{ mm}$, $D=20\text{ mm}$, $g/D=0.5$, $P/D=2.0$, 피치각 $1.66^\circ$
* 반경 자기 부가질량 $m_{a,r}/M_1 = 1.128$, 축(턴 간) $m_{a,b}/M_1 = 1.185$, **원통→코일 교차연성 $m_{a,r,\text{cyl}}/M_1 = -2.055$**
* 3D 회전 `MATRIX27` (`outputs/ansys/matrix27_helical_coil.mac`) 역산 오차: **`6.23e-17`**

![Helical Coil FSI](outputs/figures/example_helical_coil_fsi.png)

### 7.3 축대칭 3D 라플라스 BEM — 직경 다른 적층 원판 + 반구형 돔 (상하 `UZ` & 횡방향 `UX/UY`)
* **상하($Z$, $m=0$)**: `DiskLo` `20.78 kg`, `DiskHi` `9.90 kg`, `Dome` `5.14 kg` / 수직 교차연성 `DiskLo↔DiskHi` **`-3.43 kg`**, `DiskHi↔Dome` **`-1.73 kg`**
* **횡방향($X/Y$, $m=1$)**: 얇은 원판 `0.21 kg`/`0.15 kg`, 반구 `Dome` `1.48 kg`
* 3D (`UX, UY, UZ`) `MATRIX27` (`outputs/ansys/matrix27_axisymmetric_disks_dome.mac`) 역산 오차: **`0.0`**

![Axisymmetric 3D Disks and Dome](outputs/figures/example_axisymmetric_3d_disks_dome.png)

---

### 7.4 v1.0 실무 고도화 기능 (축대칭 3D DXF · 점성 감쇠 · 수중 평판 NAVMI · 모달 투영 · 통합 런처)
* **축대칭 3D DXF 자동 파서 & CLI (`scripts/fsi_axi_from_dxf.py`)**: SpaceClaim 수직 전체 단면 DXF에서 외통 가로 중심($X_c = 50.0\text{ mm}$)을 회전축($r=0$)으로 자동 인식, 왼쪽 중복 코일 링 자동 제거, 3D 유체 총질량 보존 오차 상하 **`0.0908%`** · 횡방향 **`0.0430%`**, `mm-ton` 3D `MATRIX27` 역산 오차 **`0.0`**.
* **좁은 간극 점성 감쇠 (`viscous_damping.py`)**: Chen–Wambsganss(1976) / Dong(1978) 스토크스·스퀴즈 감쇠 및 `MATRIX27`(`KEYOPT(3)=5`, `N·s/mm`) 출력 검증 완료.
* **수중 평판 NAVMI (`submerged_plate.py`)**: 원형 고정판($R=200\text{ mm}, h=5\text{ mm}$, 벽 간극 $20\text{ mm}$) 수중 고유진동수 `305.6 Hz → 78.9 Hz` (`-74.2%`), 사각 단순지지판 `246.0 Hz → 123.6 Hz` (`-49.7%`).
* **Dry→Wet 모달 투영 (`modal_projection.py`)**: 2관 다발 직접 Wet FEM 대비 오차 `< 0.5%` (0.1초 예측).
* **통합 런처 (`scripts/fsi_run.py`) + 자동 사후 진단 (`diagnostics.py`) + JSON 템플릿 4종 (`examples/`)** 완비.

![Axisymmetric 3D DXF Auto-Check](outputs/axi_dxf_demo/sample_axi_vessel_disk_coil_axi_dxf_check.png)

---

## 8. 전체 자동 검증 테스트 요약

```text
tests/test_phase1_analytical.py          : 7/7 PASS (Fritz, Bipolar, Chung-Chen, Dong 3D, Validity)
tests/test_phase2_laplace2d.py           : 4/4 PASS (Circle, Square, Fritz <0.04%, Chung-Chen <0.13%)
tests/test_phase3_beam_fsi.py            : 3/3 PASS (Euler-Bernoulli exact, Mode splitting, Cross-load)
tests/test_phase4_ansys_bridge.py        : 5/5 PASS (MATRIX27 78-index, Roundtrip, Multibody, Pruning)
tests/test_phase5_laplace3d.py           : 3/3 PASS (2D closed-lid limit, 3D Bessel <0.3%, Cantilever)
tests/test_helical_coil.py               : 3/3 PASS (Frenet frame, 3D rotation, Meridional BEM)
tests/test_dxf_pipeline.py               : 2/2 PASS (SpaceClaim 2D DXF mm-ton/SI, --target-bodies)
tests/test_axisymmetric_3d.py            : 4/4 PASS (Sphere m=0/m=1, Disk, Concentric spheres, Dome)
tests/test_axi_dxf.py                    : 2/2 PASS (Auto-axis X_c=50mm, Mirror dedup, 3D mass <0.1%)
tests/test_v1_modules.py                 : 3/3 PASS (Viscous damping, Plate NAVMI, Modal projection)
tests/test_launcher_and_diagnostics.py   : 2/2 PASS (Auto-Diagnostics WARN/PASS, 4 JSON templates)
---------------------------------------------------------------------------------------------------
TOTAL                                    : 38/38 PASS
```
