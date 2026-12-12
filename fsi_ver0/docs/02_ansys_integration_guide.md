# ANSYS 실무 연동 가이드: MATRIX27 · MATRIX50 · APDL Math · 비정합 FSI

본 가이드는 Python(`fsi_ver0`)에서 산출한 유체 부가질량 행렬 $\mathbf{M}_a$를 **ANSYS MAPDL / Mechanical** 구조 모드해석 및 동해석에 반영하는 4가지 실무 기법을 비교하고, 각 기법의 적용 템플릿(`ansys_templates/`) 사용법을 정리합니다.

---

## 1. 4가지 ANSYS FSI 구현 기법 비교

| 기법 | 유체 메쉬 필요 여부 | 계산 속도 | 추천 적용 대상 | 핵심 장단점 |
| :--- | :---: | :---: | :--- | :--- |
| **① `MATRIX27` (본 프로젝트 자동 생성)** | **불필요** | 매우 빠름 | 얇은 관(Beam) + 주변 구조물/외통 연성 (ASME Sec. III 표준) | 유체 메쉬 없이 모드·조화·과도·응답스펙트럼 전부 지원. 쌍이 많아지면 APDL 매크로 자동 생성 필수. |
| **② `APDL Math` / 모달 투영** | **불필요** | 매우 빠름 | 관 다발(수십 개) 또는 3D Dry 모드에 외부 $\mathbf{M}_a$ 직접 합산 | `*SMAT`/`*DMAT`/`*EIGEN`으로 조밀한 $\mathbf{M}_a$를 구조 질량행렬에 직접 더해 수중 모드 계산. |
| **③ `MATRIX50` (Fluid Superelement)** | 1회만 생성 후 제거 | 빠름 (Use Pass) | 복잡한 3D 유체 공간을 축소해 반복 구조 설계변경에 재사용 | 3D 유체 내부 자유도를 정적 축소(Guyan)해 `.SUB` 1개 요소로 압축. 초기 Generation Pass 세팅 필요. |
| **④ 비정합 3D 음향 FSI (`CONTA174`/`TARGE170` + `FLUID220`)** | 필요 (비정합 허용) | 느림 | 소형 벤치마크 검증, 음향 압축성이 중요한 고주파/LOCA | 구조–유체 절점 일치(Conformal mesh) 부담을 접촉으로 해소. 단, 3D 유체 자유도 및 연성 고유치 해석 비용이 큼. |

---

## 2. `MATRIX27` 자동 생성 규약 (`src/fsi_ver0/ansys_bridge.py`)

ANSYS `MATRIX27`은 2개 절점($I, J$, 각 6자유도 = 총 $12 \times 12$) 사이의 대칭 질량 행렬을 상삼각 78개 실수 상수($C_1 \dots C_{78}$)로 입력합니다.

* `KEYOPT(2) = 0`: 대칭 행렬
* `KEYOPT(3) = 2`: 질량 행렬 (Mass matrix)
* `KEYOPT(4) = 0`: 상삼각 78개 실수 상수 입력
* 주요 자유도 매핑 (1-based index):
  * `UX_I–UX_I`: $C_1$, `UX_I–UY_I`: $C_2$, `UX_I–UX_J`: $C_7$, `UX_I–UY_J`: $C_8$
  * `UY_I–UY_I`: $C_{13}$, `UY_I–UX_J`: $C_{18}$, `UY_I–UY_J`: $C_{19}$
  * `UX_J–UX_J`: $C_{58}$, `UX_J–UY_J`: $C_{59}$, `UY_J–UY_J`: $C_{64}$

### 다중 물체($N \ge 3$) 중복 방지 규칙
한 높이 단면에 $N$개의 물체(예: 관 4개 + 육중한 블록 1개 + 외통 1개 = 6개)가 있을 때, $\binom{N}{2}$개의 `MATRIX27` 쌍을 생성하면서 각 물체의 대각(자기 부가질량) 블록 $\mathbf{M}_{pp}$를 $\frac{1}{N-1}\mathbf{M}_{pp}$씩 나누어 배분합니다. 그러면 ANSYS가 전체 요소를 조립(Assembly)했을 때 **단 한 치의 중복 없이 원래의 $2N \times 2N$ 행렬 $\mathbf{M}_a$와 기계 정밀도($< 10^{-15}$)로 일치**합니다.

---

## 3. 참고 APDL 템플릿 안내 (`ansys_templates/`)

1. **`outputs/ansys/matrix27_asymmetric_4tubes.mac`**: Phase 2 비대칭 단면(4개 관 + HeavyBlock + Vessel)을 17개 축방향 절점에 매핑해 자동 생성한 실행 가능 매크로.
2. **`ansys_templates/matrix50_fluid_superelement.mac`**: 3D 유체 도메인을 Generation Pass에서 `.SUB` 파일로 축소하고 Use Pass에서 `MATRIX50`으로 부착하는 표준 절차.
3. **`ansys_templates/apdl_math_wet_modal.mac`**: Dry 구조 `.FULL` 파일에서 $\mathbf{K}_s, \mathbf{M}_s$를 `*SMAT`으로 읽고 외부 부가질량 행렬을 더해 `*EIGEN`으로 수중 고유진동수를 푸는 절차.
4. **`ansys_templates/nonconformal_fsi_contact.mac`**: 구조(`SOLID186`)와 유체(`FLUID220`) 메쉬가 일치하지 않을 때 `CONTA174`/`TARGE170` 접촉으로 음향 FSI 인터페이스를 연결하는 템플릿.
