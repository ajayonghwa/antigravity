# eq_static — Structural Statics & Mechanics of Materials Workbench

Gemini 및 Antigravity가 **재료역학·구조 정해석(부정정 보·프레임, 축 3D 조합응력·피로, 기둥 좌굴, Lamé 압입, 헤르츠 접촉, 원판 굽힘, 볼트 체결)** 문제를 해석역학·변분/에너지법 기반으로 정식화하고, Python(`SymPy` + `SciPy` + `NumPy`)으로 자동 물리 검증 및 **9단계 한국어 공학 보고서 + FEM 비교용 CSV**까지 생성하는 구조 정해석 워크벤치입니다.

---

## 1. 폴더 구조

- `knowledge/` — 정해석 지식베이스 (Antigravity 및 Gemini 스킬 공용)
  - `00_static_decision_tree.md`: **Step 0 임의 3D 형상 단순화 프로토콜**, 무차원 유효성 검사, 정식화 선택표, 검증 체크리스트
  - `01_beam_frame_castigliano.md`: Euler-Bernoulli / Timoshenko 보, Castigliano 제2정리, 2D 프레임 강성행렬($6\times 6$)
  - `02_shaft_stress_buckling.md`: 3D 조합응력·주응력·von Mises/Tresca·DE-Goodman 피로, Euler/J.B. Johnson/Secant/고유치 좌굴
  - `03_contact_pressfit_plate_bolt.md`: Lamé 압입·열박음, 헤르츠 3D 접촉, 원판·사각판(Roark/Timoshenko), Shigley 볼트 예압·분리
- `core/` — 재사용 재료·단면·검증·보고서 엔진
  - `materials.py`: 항복강도($\sigma_y$)·인장강도($\sigma_u$)·피로한도($\sigma_e$) 포함 금속 물성 DB + 3D 주응력·von Mises/Tresca 안전율
  - `sections.py`: 사각·원형·중공축·I-형강 단면 계수 ($A, I, J, S, r_{\min}, \kappa$)
  - `verifier.py`: 정해석 자동 물리 검증기 ($\sum F=0, \sum M=0$, 기호 BVP 잔차=0, 경계조건 만족, 강성행렬 $K=K^T \succ 0$, Clapeyron 변형에너지 $U=W$, 해석해 교차검증, 안전율 판정, 5초 정해석 요약 카드)
  - `reporter.py`: 9단계 한국어 공학 보고서 자동 생성기
- `benchmarks/` — 교차검증 완료된 기준 문제 3종 + 불량 모델 적발 테스트
  - `indeterminate_beam_frame.py`: 부정정 단차 보(SymPy Castigliano vs 40요소 FEM `1e-13` 일치) + 2D 포탈 프레임
  - `shaft_and_buckling.py`: AISI 4140 동력전달축 3D 조합응력·DE-Goodman 피로 + 중공 기둥 Euler/Johnson/Secant/Hermite 고유치 좌굴
  - `contact_pressfit_plate.py`: Lamé 압입·헤르츠 3D 구-평면 접촉·원판 굽힘(고정 vs 단순지지)·M12 Class 10.9 볼트 예압·분리
  - `verify_static_faults.py`: 불량 정해석 모델 5종(평형 위배, 오류 BVP, 기구 특이 $K$, Clapeyron 위배, 경계조건 위배) 자동 적발
- `eq-static-gemini-skill.zip` — 웹/모바일 제미나이(`gemini.google.com` → 맞춤 설정 → 스킬 → 업로드)용 독립 스킬 패키지

---

## 2. 실행 방법

```bash
python benchmarks/indeterminate_beam_frame.py
python benchmarks/shaft_and_buckling.py
python benchmarks/contact_pressfit_plate.py
python benchmarks/verify_static_faults.py
```

---

## 3. 3종 기계공학 스킬 스위트 (Antigravity + 웹/폰 제미나이)
- **`eq-static`** (`~/.gemini/config/skills/eq-static/SKILL.md` / `eq-static-gemini-skill.zip`): 재료·구조 정해석
- **`eq-dynamic`** (`~/.gemini/config/skills/eq-dynamic/SKILL.md` / `eq-dynamic-gemini-skill.zip`): 다물체 동역학·기구 정역학·진동
- **`eq-wave`** (`~/.gemini/config/skills/eq-wave/SKILL.md` / `eq-wave-gemini-skill.zip`): 구조 탄성파·금속 충돌·ABH·구조소음
