# 3D Elastomeric Isolator — Vaiana–Rosati (VRM) + MSEM Toolkit & ANSYS `USER300` UPF

3자유도(수평 2축 연성 전단 + 수직 1축 인장/압축 비대칭) 고무 면진요소의 **이론 구현, 시험데이터 자동 파라미터 피팅, ANSYS `USER300` UPF Fortran 요소화, Workbench Command Snippet 생성**을 일괄 처리하는 워크벤치입니다.

> 📘 **상세 사용 설명서:** 이론 수식, CSV 시험데이터 피팅 방법, Windows 11 UPF DLL 빌드, Workbench Command Snippet 적용 및 트러블슈팅 전체 가이드는 **[USER_MANUAL.md](USER_MANUAL.md)**를 참고하세요.

## 핵심 모델 구조

1. **수평 2축 전단 (X, Y): MSEM + 등방성 방사 경화 (Vaiana, Losanno & Ravichandran, 2021)**
   - 수평면에 $N$개(기본 12개)의 1D 대칭 Vaiana–Rosati 전단 스프링을 방사형 각도 $\theta_m = \frac{(m-1)\pi}{N}$로 배치.
   - S자 대변형 경화($\beta_{1h}, \beta_{2h}$)는 방사 변위 $r=\sqrt{u_x^2+u_y^2}$에 직접 작용시켜 대변형 구간에서도 **완전 등방성(0% 방향 편차)**과 정확한 대칭 $2\times 2$ 일관 접선강성을 확보.
   - ODE 수치적분 없이 해석적(Closed-form) 반력 및 접선강성 계산.
2. **수직 1축 인장/압축 (Z): Asymmetric / Leaf-Shaped VRM (Vaiana, Sessa & Rosati, 2021 / Vaiana & Rosati, 2023)**
   - 인장($u_z > 0$)과 압축($u_z < 0$)의 점근 강성($k_{bt}, k_{bc}$), 원점 잔류 루프 반폭($f_{0t}, f_{0c}$), **나뭇잎형 변위 비례 루프 성장 기울기($\eta_t, \eta_c$, 기본 `0`으로 기존 상수폭과 100% 하위 호환)**, 로딩/언로딩 전이율($\alpha^+, \alpha^-$), 대변형 경화를 독립 제어.
   - **통합 수직 CSV(1파일)** 및 **Case-1 분리 시험(인장 단독 CSV + 압축 단독 CSV, 비영점 시작 $F_0 \neq 0$ 그대로 `stabilized` 모드)** 동시 지원.
3. **단위계 (기본):** `mm-tonne-s-N-MPa` (강성: `N/mm`, 힘: `N`, 변위: `mm`).

## 디렉터리 구성

```
elastomeric_vrm/
├── config.py                         # 18개 RealConst 및 36개 saveVars 단일 진실 공급원
├── src/
│   ├── vrm_1d.py                     # 1D 대칭/비대칭 Vaiana–Rosati 폐형식 엔진
│   ├── msem_2d.py                    # 수평 2축 방사형 MSEM 엔진
│   ├── isolator_3d.py                # ANSYS USER300 1:1 Python 트윈 (6-DOF, KeyOpt(1)=0/1)
│   ├── fitter.py                     # 시험 CSV -> 파라미터 자동 피팅 (DE + TRF 하이브리드)
│   ├── apdl_export.py                # Workbench + Classic MAPDL Command Snippet 자동 생성기
│   ├── workbench_material_estimator.py # Workbench 3D 솔리드 기본물성(Yeoh+Prony) 자동 산출기 (원통/중공/사각/적층 원뿔대)
│   └── llm_assistant.py              # 오프라인 Local LLM (Ollama gemma4:e4b / PolyStrata :8080/v1) 파이프라인
├── run_llm_assistant.py              # Local LLM CLI 실행기
├── run_llm_assistant_win.bat         # 오프라인 Windows 11 원클릭 실행 배치파일
├── upf/
│   ├── userelem.F                    # ANSYS USER300 고정형식(<=72열) Fortran 서브루틴
│   ├── build_upf_win_v261.bat        # 오프라인 Windows 11 (ANSYS 2026 R1 v261) DLL 빌드 스크립트
│   └── workbench_snippet.inp         # Workbench 삽입용 Command Snippet 템플릿
├── tests/
│   ├── test_physics_and_tangent.py   # 접선강성(FD<1e-7), Semigroup, 등방성, 3D NR 수렴 테스트
│   ├── test_fitter.py                # 잡음 시험데이터 파라미터 역추정 및 CSV->APDL 테스트
│   └── test_fortran_upf_audit.py     # Fortran 72열/60인자/RealConst/saveVars 정합성 감사
└── examples/
    └── run_demo_and_plots.py         # 피팅 및 2축 궤적 검증 플롯 생성 데모
```

## 실행 방법 (macOS 개발/검증)

```bash
# 1) 전체 단위 테스트
PYTHONPATH=. .unified_venv/bin/python -m unittest discover -s elastomeric_vrm/tests -v

# 2) 피팅 데모 + 검증 그래프 + Workbench Snippet 생성
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. /opt/homebrew/bin/python3 elastomeric_vrm/examples/run_demo_and_plots.py
```

## Windows 11 오프라인 ANSYS 배포 (2026 R1 `v261` / 2024 R2 `v242`)

1. Windows PC에 **Visual Studio 2022 (C++ 데스크톱 개발)** + **Intel oneAPI Base & HPC Toolkit** 설치.
2. `upf\build_upf_win_v261.bat` 실행 → `upf\build_dll\` 안에 UPF `.dll` 생성.
   - *(주의: oneAPI 2025+ 환경에서 `ANSUSERSHARED.bat`이 `ifort`를 호출하면 `ifx`로 수정)*
3. 환경변수 등록: `setx ANS_USER_PATH_261 "<경로>\upf\build_dll"` 후 Workbench 재시작.
4. `fitter.py`로 피팅한 파라미터를 `apdl_export.py`로 내보내 Workbench Command Snippet에 붙여넣기.
