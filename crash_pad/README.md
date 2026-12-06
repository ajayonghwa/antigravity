# Crash Pad Pre-FEM Design, Dynamics & Optimization Workbench

비선형 대변형 FEM 해석 이전에 충돌 에너지 흡수장치(Crash Pad)의 **이론 수식화, 실시간 단면 시각화, 정적 하중 검증, 외부 충격·지반 가속도 동역학 응답 계산, 공간 제약 자동 최적화, 3축 직교 6패드 + 구면 조인트 3D 해석**을 밀리초(ms) 단위로 수행하는 오프라인 호환 엔지니어링 워크벤치입니다.

> 📘 **상세 사용자 매뉴얼:** 변수–수식 1:1 매핑, 1축/3축 HTML 스튜디오 사용법, Python API 예시, **오프라인 Windows 11 PC 이식 절차(wheelhouse 생성 및 설치)** 전체 가이드는 **[USER_MANUAL.md](USER_MANUAL.md)**를 참고하세요.

> 현재 1차 모듈로 철도차량 CEM(Crash Energy Management)에 널리 쓰이는 **확관형 튜브(Expansion-Type Tube Absorber)**가 구현되어 있으며, `BaseEnergyAbsorber` 인터페이스를 통해 추후 허니콤(Honeycomb), 축방향 주름 튜브(Axial Crushing Tube), 와이어로프 아이솔레이터를 동일 동역학·최적화 파이프라인에 확장할 수 있습니다.

---

## 1. 확관형 튜브 핵심 이론 수식

초기 내반경 $r_{i0}$, 벽두께 $t_0$, 초기 평균반경 $R_0 = r_{i0} + t_0/2$인 연성 튜브에 반각 $\alpha$, 최종 외반경 $r_m > r_{i0}$인 강체 테이퍼 맨드렐을 축방향으로 밀어 넣을 때의 정상 확관력 $F_{\text{ss}}$는 3가지 물리 소산 항의 합으로 구성됩니다.

$$F_{\text{ss}} = F_{\text{hoop}} + F_{\text{fric}} + F_{\text{bend}}$$

1. **원주 방향 소성 팽창 + 테이퍼 콘 마찰 (박벽 슬랩 평형 미분방정식 엄밀해)**
   - 법선 평형: $p r = \sigma_\theta t_0 \cos\alpha$
   - 자오선 평형: $-d(r t_0 \sigma_s) = \sigma_\theta t_0 (1 + B)\,dr$, 여기서 $B = \mu \cot\alpha$
   - 항복 조건($\sigma_\theta + \sigma_s = \lambda_y \sigma_0$) 및 출구 자유단 경계조건($\sigma_s(R_1) = 0$) 적용:
     $$F_{\text{hoop+fric}} = \lambda_y (2\pi R_0 t_0) \sigma_0 \cdot \frac{1 + B}{B}\left[1 - \left(\frac{R_0}{R_1}\right)^B\right]$$
   - 무마찰 극한($B \to 0$)에서 순수 원주 소성 일 $F_{\text{hoop}} = \lambda_y (2\pi R_0 t_0) \sigma_0 \ln(R_1/R_0)$으로 정확히 환원됩니다.
2. **진입·이탈부 자오선 굽힘/펴짐 저항 ($F_{\text{bend}}$)**
   - 단위 원주당 전소성 모멘트 $M_p = \lambda_y \sigma_0 t_0^2 / 4$, 셸 소성 굽힘 특성길이 $\ell_b = \sqrt{R_m t_0}$에 대해 $\alpha \to 0$, $\Delta R \to 0$ 극한에서 0으로 수렴하고 $\alpha \to 180^\circ$ 극한에서 Guist–Marble(1966) 튜브 반전 공식과 일치합니다.
3. **고속 충돌 변형률 속도 효과 (Cowper–Symonds)**
   - $\dot{\varepsilon}_\theta = \dot{x}\tan\alpha \cdot \frac{\ln(R_1/R_0)}{R_1 - R_0}$, $\text{DAF}(\dot{x}) = 1 + (\dot{\varepsilon}_\theta / D)^{1/q}$
4. **구조 건전성(좌굴·파단 방지) 4대 안전율**
   - 비확관부 축방향 항복(`SF_yield`), 오일러 기둥 좌굴(`SF_euler`), 국부 셸 주름 좌굴(`SF_local_buckle`), 원주 연성 파단(`SF_ductility`)

---

## 2. 동역학 응답 & 목표 기반 최적화

- **지반/기저 가속도 입력** $a_g(t)$ (압축 스트로크 $z = u_g - x > 0$):
  $$m \ddot{z} + c_d \dot{z} + F_{\text{pad}}(z, \dot{z}, x_{\text{pl}}) = m a_g(t), \qquad a_{\text{mass}} = \frac{F_{\text{pad}} + c_d \dot{z}}{m}$$
- **외부 충돌** (초기속도 $v_0$ 및/또는 외력 펄스 $F_{\text{ext}}(t)$):
  $$m \ddot{z} + c_d \dot{z} + F_{\text{pad}}(z, \dot{z}, x_{\text{pl}}) = F_{\text{ext}}(t)$$
- 비가역 소성 변위 $x_{\text{pl}}$ 추적 + 탄성 제하(unloading) + 바닥 치기(bottoming-out) 감지 + RK4 에너지 보존 자동 검증(상대오차 $< 10^{-5}$).
- **자동 최적화(`optimizer.py`)**: 목표 최대 가속도(G), 허용 스트로크, 4대 안전율 제약을 만족하면서 질량·스트로크·전달 가속도를 최소화하는 최적 치수($D_{i0}, t_0, D_m, \alpha$)를 Differential Evolution + Nelder-Mead 하이브리드로 자동 탐색합니다.

---

## 3. 디렉터리 구성

```text
crash_pad/
├── core/
│   ├── materials.py          # 재료 물성(가공경화 + Cowper-Symonds) 및 프리셋
│   ├── base_absorber.py      # 추후 허니콤/주름튜브/와이어로프 확장용 공통 인터페이스
│   ├── expansion_tube.py     # 확관형 튜브 이론 수식, 안전율, 최적 콘 각도 해석
│   ├── dynamics.py           # 외부 충격·지반 가속도 RK4 비선형 동역학 적분기
│   └── optimizer.py          # 목표 조건 기반 자동 치수 최적화기
├── viz/
│   └── plotting.py           # 실축적 2D 단면도 + 특성/동역학 대시보드 (Matplotlib)
├── upf/
│   ├── userelem.F            # ANSYS USER300 고정형식(<=72열) 3D 확관 패드 Fortran UPF
│   ├── upf_config.py         # RealConst(1..14) / saveVars(1..8) / RsltVar(1..8) 규격
│   ├── element_twin.py       # USER300 1:1 Python 디지털 트윈 (접선강성/NR 검증용)
│   ├── apdl_export.py        # Workbench USER300 & 무빌드 COMBIN39 Snippet 자동 생성기
│   └── build_upf_win_v261.bat # 오프라인 Windows 11 (ANSYS 2026 R1) UPF DLL 빌드 스크립트
├── web_app/
│   ├── crash_pad_offline.html    # 1축 오프라인 단일 HTML 스튜디오
│   └── crash_pad_3d_offline.html # 3축 6패드 오프라인 단일 HTML 스튜디오
├── tests/
│   ├── test_expansion_physics.py  # SymPy ODE 검증, 극한식, 병렬 스케일링 테스트
│   ├── test_dynamics_and_opt.py   # 10g 50ms 펄스, 외부충돌, 바닥치기, 최적화 테스트
│   └── test_visualization.py      # 헤드리스 도면·플롯 렌더링 검증
└── examples/
    ├── run_demo_10g_pulse.py      # 1000kg + 10g 50ms 펄스 자동 최적화 데모
    ├── run_demo_3d_method1.py     # 방법 ① 3축 6패드 동시 충격 데모
    └── export_ansys_snippets.py   # Workbench USER300 / COMBIN39 Snippet 생성기
```

---

## 4. 지원 파형 · 사용자 정의 재질 · 오프라인 설치 안내

- **지원 지반 가속도 파형 (`PulseSpec` + `PulseLobe`)**: `rect`, `half_sine`, `haversine`, `triangle`, `double_sine`, `double_triangle`, `triple_triangle` (각 로브별 부호 포함 피크 크기 $A_k$, 지속시간 $\Delta t_k$, 삼각파 정점비 $r_k$ 개별 설정 및 양방향 대향 패드 지원), `custom`
- **정적 하중 지지 검토 (`evaluate_static_load`)**: 자중($m g$) 또는 운전 정하중 $F_{\text{static}}$에 대해 확관 미발동 여유율($F_{\text{ss}} / F_{\text{static}}$), 정적 항복·좌굴 안전율, 탄성 처짐량 $\delta_{\text{static}}$을 실시간 검증하고 추천 설계 제약조건에 반영합니다.
- **임의 재질 입력 (`create_custom_material`)**:
  - 필수 5개: 탄성계수 `E` [GPa], 포아송비 `nu`, 밀도 `rho` [kg/m³], 항복강도 `sigma_y` [MPa], 원주 파단 변형률 한계 `eps_fracture`
  - 선택 4개: 가공경화(`K`, `n`), Cowper–Symonds 속도경화(`cs_D`, `cs_q`)
- **제한 공간 기반 3종 추천 설계 (`recommend_designs`)**: 허용 외경($D_{\max}$), 허용 길이($L_{\max}$), 목표 가속도($a_{\max}$)를 입력하면 **최소 질량형 / 최소 스트로크형 / 최소 가속도형** 3개 후보를 자동 비교·제시합니다.

- **방법 ①: 3축 직교 6패드 + 양끝 구면 조인트 어셈블리 (`OrthogonalAssembly3D` + `optimize_assembly_3d`)**:
  - 6개 압축 전용 확관 패드(`+X, -X, +Y, -Y, +Z, -Z`) 양끝에 ISO 12240-1 구면 플레인 베어링(`GEH` 시리즈)을 결합한 3차원 대변형 2력 부재(Two-Force Member) 동역학 엔진.
  - 질량·3축 개별 로브 입력 파형·패드 공간 제약(`SpaceEnvelope3D`)·목표 출력 가속도 및 최대 틸트각(`Goals3D`)만으로 3축 치수를 자동 최적화하며, 조건 충족 불가 시 정량적 조건 완화 가이드(`diagnose_3d_relaxations`)를 제시합니다.
  - 오프라인 3D 스튜디오: [web_app/crash_pad_3d_offline.html](web_app/crash_pad_3d_offline.html) / 데모: `examples/run_demo_3d_method1.py`

### 실행 및 오프라인 PC 라이브러리 안내

- **HTML 스튜디오만 사용 ([web_app/crash_pad_offline.html](web_app/crash_pad_offline.html))**: **설치 라이브러리 0개** (Python·인터넷 불필요, Windows 11 Edge/Chrome에서 더블클릭 실행).
- **Python 엔진·SciPy 최적화·Matplotlib PNG 출력 사용 시**:
  - 필수 라이브러리 3개: `numpy`, `scipy`, `matplotlib`
  - 선택 1개: `sympy` (단위 테스트의 기호 미분방정식 검증 실행 시에만 필요)

```bash
# 1) 전체 단위 테스트 (30개: SymPy ODE, 1D/3D 동역학·최적화, ANSYS UPF 접선·NR·Fortran 감사)
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 -m unittest discover -s crash_pad/tests -v

# 2) 1000 kg / 10g 50ms 지반 펄스 최적화 데모 + PNG 대시보드 생성
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. python3 crash_pad/examples/run_demo_10g_pulse.py
# 3) ANSYS Workbench Command Snippet 생성 (USER300 UPF & COMBIN39)
PYTHONPATH=. python3 crash_pad/examples/export_ansys_snippets.py
```
