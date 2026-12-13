# `fsi_ver0` 통합 실무 사용 설명서 (v1.0 최종판 — SpaceClaim DXF · Python · ANSYS)

> **기본 ANSYS 일관 단위계: `mm, ton(tonne), s, N, MPa`** (`--ansys-unit mm_ton` 기본값)
> 이 문서 하나만 보시면 **형상별 도구 선택 → 통합 런처/JSON 실행 → SpaceClaim DXF(2D/축대칭 3D) 추출 → 자동 진단(PASS/WARN) 확인 → ANSYS 적용 및 트러블슈팅**까지 전 과정을 바로 수행할 수 있습니다.

---

## 1. 내 형상에는 어떤 도구를 쓰면 되는가? (의사결정 플로우차트)

```mermaid
flowchart TD
    A["수중 구조물 FSI 검토 시작"] --> B{"간극비 g/D > 3.0 인가?"}
    B -- "예 (멀리 떨어짐)" --> C["단독 부가질량만 반영<br/>(MASS21 또는 밀도 보정으로 종료)"]
    B -- "아니오 (g/D <= 2.5~3.0)" --> D{"구조물 형상 분류"}
    D -- "길쭉한 관 / 관 다발 / 긴 배플<br/>(L/D >= 8)" --> E["모드 1: 2D 수평 단면 DXF<br/>(examples/01_2d_section_dxf.json)"]
    D -- "원판 / 반구 돔 / 직경 다른 적층판 /<br/>원통+코일 링 (축대칭 3D)" --> F["모드 2: 3D 축대칭 수직 단면 DXF<br/>(examples/02_axi3d_vertical_dxf.json)"]
    D -- "원통을 휘감은 나선형 코일<br/>(3D 회전 MATRIX27)" --> G["모드 3: 나선형 코일 전용<br/>(examples/03_helical_coil.json)"]
    D -- "얇은 사각/원형 평판 면외 굽힘<br/>또는 초협 간극 점성 감쇠" --> H["모드 4: 평판 NAVMI & 점성감쇠<br/>(examples/04_plate_and_damping.json)"]
    D -- "구멍 뚫린 다공판 /<br/>완전 비정형 3D" --> I["ANSYS 3D 정적 열전도 상사<br/>(ansys_templates/thermal_analogy_3d_ma.mac)<br/>또는 MATRIX50 슈퍼엘레먼트"]
```

---

## 2. 가장 쉬운 실행법: 통합 런처 (`scripts/fsi_run.py`)

복잡한 CLI 옵션을 외울 필요 없이 **2가지 방법** 중 편한 것을 쓰세요.

### 방법 A — JSON 설정 파일 수정 후 원클릭 실행 *(실무 가장 추천)*
`examples/` 폴더의 템플릿 4종 중 하나를 복사해 파일 경로·숫자만 바꾼 뒤 한 줄로 실행합니다:

```bash
cd /Users/yonghwaheo/Documents/antigravity/fsi_ver0

# 1) 2D 수평 단면 SpaceClaim DXF -> M_a [ton/mm] & MATRIX27 [mm, ton]
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/01_2d_section_dxf.json

# 2) 3D 축대칭 수직 단면 DXF -> 상하(UZ) & 횡방향(UX,UY) MATRIX27 [mm, ton]
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/02_axi3d_vertical_dxf.json

# 3) 나선형 코일 (원통 주변) -> 3D 회전 MATRIX27
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/03_helical_coil.json

# 4) 수중 평판(NAVMI) 고유진동수 저하 & 좁은 간극 점성 감쇠 MATRIX27(KEYOPT3=5)
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/04_plate_and_damping.json
```

### 방법 B — 대화형 메뉴 실행 *(인자 없이 바로 실행)*
```bash
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py
```
화면에 뜨는 번호(`1~4`)를 고르고 DXF 경로나 물성만 엔터로 입력하면 끝입니다.

---

## 3. SpaceClaim 3D CAD → DXF (`mm`) 추출 체크리스트

* **유체(물) 볼륨을 따로 모델링할 필요 없이**, 원래 가지고 계신 **구조물 3D CAD**에서 단면만 따면 됩니다.
* **레이어 설정 불필요!** 원·사각형으로 단순화할 필요도 없습니다(L자형 배플, 곡면 리브, 끊긴 `ARC` 조각 원 모두 자동 처리).
* 파이프 **내경 원(Inner Bore)**과 외통 **외벽 두께 선**은 자동으로 무시됩니다.

### SpaceClaim 추출 5단계
1. 단위계 `mm` 확인 → `Design` → **`Plane`**으로 단면 평면 생성.
   * **2D 평면 단면**: 대표 높이 $z_k$의 **수평 평면**
   * **3D 축대칭 단면**: 회전축을 지나는 **수직 평면** (전체 좌우 대칭 단면 그대로 내보내도 외통 가로 중심 $X_c$를 회전축 $r=0$으로 자동 인식, 왼쪽 중복 코일 링 자동 제거!)
2. `Section Mode` (`X` 키) 진입 → 교차선 선택 → **`Ctrl+C` → 새 디자인 탭 `Ctrl+V`**.
3. `File` → **`Save As`** → **`AutoCAD DXF (*.dxf)`** (ASCII DXF, `mm`).
4. 실행 후 반드시 **`*_dxf_check.png` (또는 `*_axi_dxf_check.png`) 그림을 열어 3초 확인**:
   * 검은 실선 = 외통 내벽, 파란색 = 타겟 구조물, 회색 = 주변 구조물, 주황 점선 = 자동 무시된 내경/외벽
   * 축대칭 그림의 빨간 중심선 = 자동 인식된 회전축 $r = 0$
   * 만약 관이 아닌 판/브래킷을 타겟으로 지정하려면 그림의 번호(`B1, B2...`)를 보고 JSON의 `"target_bodies": "1,3"`에 기입!

---

## 4. 자동 사후 진단(Auto-Diagnostics) & 단위계 체크리스트

실행 완료 시 JSON 출력 상단에 **`diagnostics`** 블록이 자동으로 찍힙니다.

| 진단 항목 | PASS 기준 | WARN 발생 시 조치 |
| :--- | :--- | :--- |
| **Panel Resolution vs Min Gap** | $L_{\text{panel}} \le g_{\min} / 2$ | 매우 좁은 간극($g < 2\text{ mm}$)이므로 `max_panel_mm`을 간극의 절반 이하로 줄여 재실행 |
| **Matrix Symmetry** | 대칭 오차 `< 1%` | 패널 수 증가(`circle_panels=72~96`) |
| **Positive Definiteness** | 최소 고유치 `> 0` | DXF에 겹친 선이나 닫히지 않은 루프가 없는지 `*_dxf_check.png` 확인 |
| **Fluid Mass Conservation** | 총 유체 질량 오차 `< 1.5%` | 외통/내부 물체 경계가 정상 닫혔는지 확인 |
| **Acoustic Incompressibility** | 관심 주파수 $< 0.5\,f_{\text{cavity}}$ | 고주파 음향 공진 대역이면 `FLUID220` 음향 FSI 검토 |

### 단위계 체크리스트 (가장 중요!)
* 기본 출력(`"ansys_unit": "mm_ton"`): **`mm, ton(tonne), s, N, MPa`**
  * `MATRIX27` 질량: **`ton`** (`1 kg = 1e-3 ton` 자동 환산), 감쇠: **`N·s/mm`**, 좌표·`dz`·`length`: **`mm`**
  * 단, 입력 `"rho"`(`998.2 kg/m³`)와 `"sonc"`(`1482.0 m/s`)는 헷갈리지 않게 **항상 표준 SI 숫자**로 넣으면 내부에서 자동 환산합니다!
* 만약 ANSYS 모델이 SI(`m, kg, s, N, Pa`)라면 JSON에서 `"ansys_unit": "si"`로만 바꾸면 됩니다.

---

## 5. ANSYS 적용법 (`MATRIX27` · 임시노드 · `RBE3`)

```apdl
! 전처리: 자동 생성된 임시노드 + MATRIX27 일괄 삽입 (mm, ton, s, N, MPa)
/PREP7
/INPUT, sample_spaceclaim_L_baffle_matrix27, mac

! 1) 수중(Wet) 모드해석: 주변 구조물 임시노드 전부 고정!
/SOLU
ANTYPE, MODAL
D, FSI_DUMMY_NODES, ALL, 0
MODOPT, LANB, 20
SOLVE

! 2) 글로벌-로컬 동해석: 글로벌 해석에서 뽑은 주변 구조물의 높이별 변위 u_L(z_k, t)를
!    각 높이의 임시노드에 강제변위(D)로 입력 -> -M_a,sL * u_ddot_L 자동 적용!
```
* **3D 쉘/솔리드 작은 구조물**: 축방향 구간별로 외표면을 **Deformable Remote Point (`RBE3`)**로 파일럿 노드에 묶고 `MATRIX27` 연결 (절대 Rigid `RBE2` 쓰지 말 것!).
* **1D 보(`BEAM188`) 작은 구조물**: 보 절점에 `MATRIX27` 직접 연결.

---

## 6. 자주 묻는 질문 & 트러블슈팅 (FAQ)

1. **Q. DXF에서 원이 여러 조각(`ARC`)으로 끊겨 나왔는데 괜찮나요?**
   * **A.** 네! `0.2 mm` 이내 끝점은 자동으로 이어 붙여 닫힌 루프로 만듭니다. 다만 자동 추측에서 `Heavy`로 분류될 수 있으니 그림 번호 보고 `"target_bodies"`로 지정해 주세요.
2. **Q. 타겟 바디가 20~30개로 많아서 `MATRIX27` 개수가 너무 많습니다.**
   * **A.** JSON에 `"prune_tol": 0.01`을 넣으세요. 자기 부가질량의 1% 미만인 약한 교차 쌍만 자동 생략하고, 자기 부가질량은 100% 보존합니다.
3. **Q. 동해석 결과 최대 변위 $A_{\max}$가 간극 $g$의 20%를 넘습니다.**
   * **A.** $A_{\max}/g \lesssim 0.2$는 선형 라플라스 매우 정확, $A_{\max}/g \ge 1.0$은 충돌 발생이므로 `CONTA178` 간극 접촉 + `viscous_damping.py`의 스퀴즈 감쇠(`MATRIX27 KEYOPT(3)=5`)로 전환하세요.
4. **Q. ANSYS Dry 모드를 이미 뽑아놨는데 유체 메쉬 없이 Wet 모드만 1초 만에 보고 싶습니다.**
   * **A.** `src/fsi_ver0/modal_projection.py`의 `project_dry_to_wet_modes(dry_freqs, phi_dry, M_a)`를 쓰면 0.1초 만에 수중 고유진동수를 예측합니다.
5. **Q. 구멍 여러 개 뚫린 다공판이나 완전 비정형 3D 구조물은 어떻게 하나요?**
   * **A.** 2D로 억지 근사하지 마시고 `ansys_templates/thermal_analogy_3d_ma.mac` (`SOLID279` 정적 열전도 $\nabla^2 T = 0$) 또는 `ansys_templates/matrix50_fluid_superelement.mac`을 사용하세요.
