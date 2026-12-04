# ANSYS 모드해석용 6종 Contact · Pilot Node · RBE3 실전 가이드

> **문서 목적:** Workbench가 자동 생성하는 `CONTA174/175/177` + `TARGE170` (`TSHAP,PILO`) + `RBE3` APDL 명령의 `KEYOPT` 의미를 해독하고, **모드해석 고유진동수가 옵션 때문에 튀는 현상**을 원천 차단하며, `scripts/run_contact_builder.py`로 검증된 APDL을 바로 생성하기 위한 실전 가이드입니다.

---

## 1. 왜 Contact 옵션에 따라 모드해석 고유진동수가 크게 바뀔까?

| 원인 | 증상 (모드해석 결과 변화) | 해결 방법 |
|---|---|---|
| **① `KEYOPT(2)` Formulation**<br/>Penalty(`0`, `1`) vs MPC(`2`) | Penalty/AL은 가상 접촉 강성 `FKN`에 따라 접합부가 물렁하거나 딱딱해져 주파수가 크게 변동 | 모드해석 Bonded는 **`KEYOPT(2)=2` (MPC)** 고정 |
| **② Pilot Node `KEYOPT(4)`**<br/>Rigid vs Force-Distributed | **Rigid** 선택 시 빔 끝단이 붙은 쉘/솔리드 면 전체가 무한 강성 강체판으로 굳어 **고유진동수가 비정상적으로 상승** | 쉘/솔리드 면의 국부 변형을 허용하는 **Force-Distributed (Deformable, RBE3 성격)** 권장 |
| **③ Pinball 반경 (`R`의 6번 필드 `PINB`)** | 너무 작으면 접촉 미인식(0 Hz 강체모드), **너무 크면 먼 쉘 노드까지 싹 다 묶여 강성 폭등** | 음수 값으로 **절대 반경(mm)** 지정 (예: `R,101,,,,,-15.0` → 15 mm) |
| **④ 6-DOF(빔/쉘) ↔ 3-DOF(솔리드)** | 솔리드 노드에 회전 자유도가 없어 점 1개만 묶으면 힌지처럼 꺾여 주파수 하락 | 반드시 **`KEYOPT(2)=2` (MPC)** + 면 접촉(`TARGE170`/`CONTA174`/`175`) 또는 **Pilot Node**로 회전을 변위 구배로 전달 |

---

## 2. 6가지 조합별 추천 요소 쌍 & CLI 생성 명령

| 조합 | Contact | Target | 핵심 포인트 | CLI 생성 예시 |
|---|---|---|---|---|
| **1. 빔–빔** | `CONTA177` (선) / `CONTA175` (점) | `TARGE170` | 6-DOF 간 결합. 일치 절점은 `CP`, 원거리는 `MPC184`, 교차선은 `CONTA177` | `python scripts/run_contact_builder.py pair --type beam_beam --contact-cm CM_B1 --target-cm CM_B2 --pinball 10` |
| **2. 빔–쉘** | `CONTA175` (끝단) / `CONTA177` (선) | `TARGE170` (쉘 면) | 쉘 두께 오프셋 필요 시 `--shell-thickness` (`KEYOPT(11)=1`). **단, 빔 끝단↔쉘 면은 아래 Pilot Node (`deformable`)가 가장 깔끔!** | `python scripts/run_contact_builder.py pair --type beam_shell --contact-cm CM_BEAM --target-cm CM_SHELL --pinball 15 --shell-thickness` |
| **3. 빔–솔리드** | `CONTA175` / `CONTA177` | `TARGE170` (솔리드 면) | 솔리드 3-DOF 회전 전달을 위해 **`KEYOPT(2)=2` (MPC)** 필수 (또는 Pilot Node 사용) | `python scripts/run_contact_builder.py pair --type beam_solid --contact-cm CM_BEAM --target-cm CM_SOLID --pinball 15` |
| **4. 쉘–쉘** | `CONTA174` (면) / `CONTA175` (엣지) | `TARGE170` (쉘 면) | T-조인트(엣지↔면)는 `KEYOPT(2)=2` MPC, 두께 오프셋 시 `KEYOPT(11)=1` | `python scripts/run_contact_builder.py pair --type shell_shell --contact-cm CM_S1 --target-cm CM_S2 --pinball 10 --shell-thickness` |
| **5. 쉘–솔리드** | `CONTA174` (쉘 면/엣지) | `TARGE170` (솔리드 면) | 쉘 회전 자유도를 솔리드 면에 전달하기 위해 **`KEYOPT(2)=2` (MPC)** 필수 | `python scripts/run_contact_builder.py pair --type shell_solid --contact-cm CM_SHELL --target-cm CM_SOLID --pinball 15` |
| **6. 솔리드–솔리드** | `CONTA174` (면) | `TARGE170` (면) | 모드해석 표준: `KEYOPT(2)=2` (MPC) + `KEYOPT(12)=5` (Bonded Always) | `python scripts/run_contact_builder.py pair --type solid_solid --contact-cm CM_V1 --target-cm CM_V2 --pinball 10` |

---

## 3. Pilot Node (`TARGE170` + `TSHAP,PILO`) 공식 `KEYOPT(4)` 주의표

Workbench에서 Remote Point / 빔–쉘 / 빔–솔리드 결합 시 생성되는 **Surface-Based Constraint**는 **`CONTA174`와 `CONTA175`/`177`의 `KEYOPT(4)` 번호가 다릅니다!** (공식 ANSYS Mechanical APDL Element Reference 기준)

| 동작 모드 (Workbench 용어) | 물리적 성격 | `CONTA174` (면 접촉) | `CONTA175` / `CONTA177` (점/선 접촉) | 모드해석 영향 |
|---|---|---|---|---|
| **Deformable (Force-Distributed)** | `RBE3` 성격 (접촉면 변형 허용) | **`KEYOPT(4) = 1`** | **`KEYOPT(4) = 1`** | **모드해석 권장** (국부 강체화 없음) |
| **Rigid (Rigid Surface)** | `CERIG` / `RBE2` 성격 (접촉면 전체 강체화) | **`KEYOPT(4) = 2`** | **`KEYOPT(4) = 0`** | 접촉면이 무한 강성 철판이 되어 **고유진동수 상승** |
| **Coupled** | `CP` 성격 (동일 DOF 커플링) | **`KEYOPT(4) = 3`** | **`KEYOPT(4) = 3`** | 회전/모멘트 팔 전달 없이 동일 DOF만 결합 |

- **`TARGE170` (Pilot Node 측) 필수 `KEYOPT`:**
  - `KEYOPT(2) = 1` → Pilot Node의 경계조건·빔 연결을 사용자가 직접 제어 *(0으로 두면 ANSYS가 자동 구속을 걸 수 있음!)*
  - `KEYOPT(4) = 111111` → 6-DOF 활성 마스크 (`ROTZ, ROTY, ROTX, UZ, UY, UX` 순). 병진 3자유도만 묶고 회전을 풀려면 `111` (`000111`).

#### Pilot Node APDL 생성 CLI 예시 (빔 끝단 ↔ 쉘 면)
```bash
# Deformable (RBE3 성격 — 모드해석 권장)
python scripts/run_contact_builder.py pilot \
  --contact-cm CM_SHELL_FACE \
  --pilot-xyz 0 0 400 \
  --behavior deformable \
  --contact-elem CONTA174 \
  --output output/beam_shell_pilot_deformable.inp

# Rigid (강체화 비교용) & 병진 3자유도만 활성 (핀 조인트)
python scripts/run_contact_builder.py pilot \
  --contact-cm CM_SHELL_FACE \
  --pilot-xyz 0 0 400 \
  --behavior rigid \
  --dofs UX UY UZ \
  --output output/beam_shell_pilot_rigid_pinned.inp
```

---

## 4. Classic `RBE3` (1 Master ↔ N Slave 가중 보간)

쉘 원판의 구멍 테두리나 원주 노드들(`CM_SHELL_RING`)을 빔 끝단 노드(`CM_BEAM_END`)에 강체화 없이 깔끔하게 엮을 때 사용합니다.

```bash
python scripts/run_contact_builder.py rbe3 \
  --master-cm CM_BEAM_END \
  --slave-cm CM_SHELL_RING \
  --dofs ALL \
  --output output/beam_shell_rbe3.inp
```
- **주의:** `RBE3`의 Master 노드에 `D` 구속이나 다른 `CE`/`CP`를 중복으로 걸면 ANSYS 과구속(Over-constraint) 경고가 뜹니다. 경계조건(`D`)이나 빔 연결을 자유롭게 걸어야 할 때는 위 **3절의 Pilot Node (`CONTA174 KEYOPT(4)=1` + `TARGE170 KEYOPT(2)=1`)**를 쓰는 것이 훨씬 안전합니다.
