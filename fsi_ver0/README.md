# fsi_ver0 — 수중 유체-구조 연성(FSI) 부가질량 · 모드 · 글로벌-로컬 동해석 툴킷

정지 유체(물) 내부에 잠긴 대형 구조물과 세장 구조물(얇은 관, 관 다발 등)의 **모드해석 및 글로벌-로컬 동해석**을 위해, 고전 해석해(Fritz, Chung & Chen, Dong, Blevins)부터 임의 형상 2D/3D 라플라스 포텐셜 솔버, 보 동역학, 그리고 ANSYS `MATRIX27` 자동 연동까지 일관되게 구축·검증한 오프라인 Python 엔지니어링 프로젝트입니다.

## 폴더 구성

```text
fsi_ver0/
├── README.md                              # 프로젝트 개요 및 실행 방법
├── report.md                              # Phase 1~5 종합 엔지니어링 결과 리포트 (표·그래프 포함)
├── PROGRESS.md                            # 단계별 완료 체크포인트 및 테스트 기록
├── docs/
│   ├── 01_theory_and_asme_guide.md        # 수중 FSI 이론, 적용 한계, ASME Sec. III 실무 가이드
│   └── 02_ansys_integration_guide.md      # MATRIX27 / MATRIX50 / APDL Math / 비정합 FSI 비교 가이드
├── src/fsi_ver0/
│   ├── analytical.py                      # Phase 1: 고전 해석해 (Blevins, Fritz, Chung & Chen, Dong 3D)
│   ├── laplace_2d.py                      # Phase 2: 임의 형상 2D 라플라스 BEM 솔버 (∇²φ = 0)
│   ├── beam_fsi.py                        # Phase 3: 다관 보(Beam) Dry/Wet 모드 및 글로벌-로컬 과도 동해석
│   ├── ansys_bridge.py                    # Phase 4: ANSYS MATRIX27 APDL 매크로 자동 생성 및 역산 검증
│   └── laplace_3d.py                      # Phase 5: 경량 3D 축대칭 쌍극자 라플라스 FEM (끝단 누설 검증)
├── ansys_templates/                       # Phase 4: ANSYS 실무 참고 APDL 템플릿
│   ├── matrix50_fluid_superelement.mac
│   ├── apdl_math_wet_modal.mac
│   └── nonconformal_fsi_contact.mac
├── scripts/                               # Phase 1~5 재현 및 그래프 생성 스크립트
├── tests/                                 # Phase 1~5 자동 단위·물리 검증 테스트 (21개)
└── outputs/
    ├── figures/                           # 생성된 분석 그래프 (4종)
    ├── ansys/                             # 자동 생성된 ANSYS MATRIX27 매크로 (.mac)
    └── data/                              # JSON 수치 결과 요약
```

## 빠른 실행 방법

외부 패키지 설치 없이 기본 과학 Python 환경(`numpy`, `scipy`, `matplotlib`, `sympy`)만으로 실행됩니다.

```bash
# 전체 단위·물리 검증 테스트 실행 (21/21 PASS)
/opt/homebrew/bin/python3 -m unittest discover -s tests -p "test_phase*.py" -v

# Phase 1~5 결과 및 그래프 전체 재생성
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase1_screening.py
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase2_benchmark_and_demo.py
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase3_beam_dynamics.py
/opt/homebrew/bin/python3 scripts/run_phase4_ansys_export.py
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/run_phase5_3d_end_leakage.py
```

상세한 수치 결과, 그래프 해석 및 실무 결론은 [report.md](report.md)를 참고하세요.
