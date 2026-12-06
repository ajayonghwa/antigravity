# eq_wave — Structural Elastic Waves, Acoustic Black Hole & Vibro-Acoustics Workbench

Gemini 및 Antigravity가 **구조 탄성파(금속 충돌 응력파/헤르츠 충격), Acoustic Black Hole(ABH), 구조소음(진동-음향 방사/STL)** 문제를 해석역학·PDE 기반으로 정식화하고, Python(`SymPy` + `SciPy` + `NumPy` + 2D-FFT)으로 수치 검증 및 **9단계 공학 보고서 + FEM 연계 CSV**까지 자동 생성하는 파동 해석 워크벤치입니다.

---

## 1. 폴더 구조

- `knowledge/` — 파동·음향 해석 지식베이스 (Antigravity 및 Gemini 스킬 공용)
  - `00_wave_decision_tree.md`: 파동 PDE·분산·솔버·Cut-on/Coincidence 판별 의사결정 트리
  - `01_elastic_impact_rules.md`: 두 금속 충돌 St. Venant 응력파, 계면 반사·투과, Virieux FDTD, 헤르츠-보 Zener 충격
  - `02_abh_theory_rules.md`: Acoustic Black Hole 멱법칙 테이퍼, Krylov WKB 반사계수, Ross-Kerwin-Ungar 점탄성 감쇠, Hermite $C^1$ 가변두께 FEM
  - `03_vibro_acoustics_rules.md`: Kirchhoff 판 모드, 일치주파수 $f_c$, Rayleigh 적분 음향저항 행렬 $R_{ij}$, 방사효율 $\sigma_{\text{rad}}$, Cremer STL 일치딥
- `core/` — 재사용 파동·신호처리·검증·보고서 엔진
  - `materials.py`: 표준 공학 금속(강철, Al6061, 티타늄, 황동, 구리), 점탄성 부틸고무, 공기 물성치
  - `signal_tools.py`: 1D FFT, 2D-FFT ($k$-$f$) 분산선도 추출, Hilbert 포락선 군속도(ToF), $L_w$/$L_p$/A-가중 dBA
  - `verifier.py`: 파동 전용 자동 물리 검증기 (기호 PDE 잔차=0, 에너지 플럭스 유니타리티 $|R|^2+(Z_1/Z_2)|T|^2=1$, 에너지 보존/수동 감쇠 $dE/dt \le 0$, CFL & 파장당 격자수 PPW, 분산/고유진동수/방사효율 이론 교차검증, 5초 파동 요약 카드)
  - `reporter.py`: 9단계 한국어 공학 보고서 (`주어진 조건 → 얻고자 하는 것 → 경계/초기조건 → 가정 → 핵심 수식 → 중간 결과 → 최종 결과 → 검증 → 시도 및 실패 이력/한계점`)
- `benchmarks/` — 해석해로 교차검증된 기준 문제 3종 + 불량 모델 적발 테스트
  - `metal_impact_waves.py`: 강철–알루미늄 1D 축방향 충돌 응력파(FDTD + 자유단 인장 반사파) & 강철 구체–보 헤르츠 충격 + 2D-FFT 분산선도
  - `acoustic_black_hole.py`: ABH 테이퍼 보 Krylov WKB/RKU 설계곡선 + 4점 가우스 적분 Hermite FEM 웨이브패킷 감속·압축·에너지 포집(89.6% 흡수) 및 끝단 모드 국소화
  - `structure_borne_noise.py`: 배플 패널 Kirchhoff 모드 + Rayleigh 적분 방사효율/음향파워($L_w, L_{wA}$) + Cremer STL 일치딥 + 초음속 마하각 지향성
  - `verify_wave_faults.py`: 불량 파동 모델 5종(오류 분산식, 비유니타리 $R/T$, CFL/PPW 위반, 음의 감쇠, 비물리 $|R|>1$) 자동 적발 검증
- `eq-wave-gemini-skill.zip` — 웹/모바일 제미나이(`gemini.google.com` → 맞춤 설정 → 스킬 → 업로드)용 독립 스킬 패키지

---

## 2. 실행 방법

```bash
# 기준 벤치마크 실행 (각 outputs/<이름>/report.md, PNG, CSV 자동 생성)
python benchmarks/metal_impact_waves.py
python benchmarks/acoustic_black_hole.py
python benchmarks/structure_borne_noise.py

# 파동 물리 검증기 불량 모델 적발 테스트
python benchmarks/verify_wave_faults.py
```

---

## 3. Antigravity & 웹/폰 제미나이 스킬 적용
- **Antigravity (로컬)**: `~/.gemini/config/skills/eq-wave/SKILL.md`에 글로벌 스킬로 자동 등록되어 있습니다.
- **웹/폰 제미나이**: `gemini.google.com` → **맞춤 설정(Customize) → 스킬(Skills) → 만들기(Create) → 업로드(Upload)**에서 `eq-wave-gemini-skill.zip`을 올리면 `@eq-wave`로 바로 사용 가능합니다.
