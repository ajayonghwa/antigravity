# 수중 구조물 유체-구조 연성(FSI) 이론 및 ASME Sec. III 적용 가이드

본 문서는 정지 유체(물) 내부에 잠긴 대형 구조물과 소형/세장 구조물(얇은 관, 관 다발 등)의 **모드해석 및 선형 동해석**에서 유체-구조 연성(Fluid-Structure Interaction, FSI)을 부가질량 행렬(Hydrodynamic Added Mass Matrix)로 모델링하는 이론적 근거, 적용 한계, 그리고 ASME BPVC Section III 관점의 실무 적용 기준을 정리합니다.

---

## 1. 지배방정식: 비압축성 포텐셜 유동과 부가질량 행렬

정지 상태의 물속에서 구조물이 작은 진폭($A \ll D, g$)으로 진동하고 음향 파장($\lambda = c/f$)이 구조물 특성 길이보다 충분히 크면, 유체는 **비압축성($\nabla \cdot \mathbf{v} = 0$)** 및 **비점성·비회전($\mathbf{v} = \nabla \phi$)** 포텐셜 유동으로 기술됩니다.

$$\nabla^2 \phi = 0 \quad \text{in } \Omega_f \text{ (유체 영역)}$$

유체 영역 $\Omega_f$는 외통(수조) 내부에서 모든 구조물 단면/체적을 **구멍(빈 공간)**으로 제외한 공간입니다. 각 구조물 경계면 $\Gamma_i$에서의 불투과(노이만) 경계조건은 다음과 같습니다.

$$\frac{\partial \phi}{\partial n} = \mathbf{v}_i \cdot \mathbf{n} \quad \text{on } \Gamma_i$$

여기서 $\mathbf{n}$은 **유체 영역에서 바깥쪽(즉, 구조물 표면 쪽으로 향하는 외향 법선)**으로 정의할 때 부호 규약을 일관되게 유지해야 합니다.

### 1.1 단위 포텐셜 분해와 부가질량 행렬 $\mathbf{M}_a$

총 $N$개의 구조 자유도(예: $K$개 강체/단면의 $x, y$ 병진 자유도 $2K$개)에 대해, 자유도 $j$만 단위 속도($\dot{u}_j = 1$)로 움직이고 나머지 모든 자유도는 정지($\dot{u}_{k \neq j} = 0$)한 상태의 정규화 포텐셜 $\phi_j$를 구하면, 선형 중첩에 의해 전체 포텐셜과 동압력은 다음과 같습니다.

$$\phi(\mathbf{x}, t) = \sum_{j=1}^{N} \phi_j(\mathbf{x})\,\dot{u}_j(t), \qquad p(\mathbf{x}, t) = -\rho_f \frac{\partial \phi}{\partial t} = -\rho_f \sum_{j=1}^{N} \phi_j(\mathbf{x})\,\ddot{u}_j(t)$$

유체가 구조물 자유도 $i$에 가하는 유체력 $F_{f,i}$는 표면 압력 적분으로 주어지며, 이를 정리하면 **유체 부가질량 행렬 $\mathbf{M}_a$**가 도출됩니다.

$$F_{f,i} = -\sum_{j=1}^{N} M_{a,ij}\,\ddot{u}_j, \qquad M_{a,ij} = \rho_f \int_{\Gamma_i} \phi_j \, (\mathbf{n}_i \cdot \mathbf{e}_i)\,d\Gamma$$

그린 제2항등식(Green's second identity)에 의해 $\mathbf{M}_a$는 다음의 핵심 물리 성질을 **반드시** 만족합니다(수치 솔버의 필수 검증 항목):
1. **대칭성 (Symmetry)**: $M_{a,ij} = M_{a,ji}$
2. **양정치성 (Positive Semi-Definiteness)**: 임의의 비영 속도 벡터 $\mathbf{v}$에 대해 유체 운동에너지 $T_f = \frac{1}{2}\mathbf{v}^T \mathbf{M}_a \mathbf{v} \ge 0$
3. **강체 병진 항등식 (Rigid-Body Translation Identity)**: 내부 물체들과 외통이 모두 동일한 가속도 $a$로 병진 운동할 때,
   - 내부 물체 $i$에 작용하는 유체력 합은 부력(압력구배) 힘 $+m_{d,i} a$ ($m_{d,i} = \rho_f V_i$, 배제 유체질량) $\implies \sum_{j} M_{a,ij} = -m_{d,i}$ (내부 물체 행 합)
   - 전체 계의 합력 $\mathbf{1}^T \mathbf{M}_a \mathbf{1} = M_{\text{fluid}}$ (유체 영역 내부에 실제 존재하는 총 물의 질량)

---

## 2. 글로벌–로컬 분리 수식 (얇은 관 생략 문제의 엄밀한 해법)

대형 구조물 내부에 **작은/얇은 관 다발(첨자 $s$)**과 **육중한 주변 구조물/외통(첨자 $L$)**이 공존하는 전체 연성 운동방정식은 다음과 같습니다.

$$\begin{bmatrix} \mathbf{M}_{ss} + \mathbf{M}_{a,ss} & \mathbf{M}_{a,sL} \\ \mathbf{M}_{a,Ls} & \mathbf{M}_{LL} + \mathbf{M}_{a,LL} \end{bmatrix} \begin{bmatrix} \ddot{\mathbf{u}}_s \\ \ddot{\mathbf{u}}_L \end{bmatrix} + \begin{bmatrix} \mathbf{C}_{ss} & \mathbf{C}_{sL} \\ \mathbf{C}_{Ls} & \mathbf{C}_{LL} \end{bmatrix} \begin{bmatrix} \dot{\mathbf{u}}_s \\ \dot{\mathbf{u}}_L \end{bmatrix} + \begin{bmatrix} \mathbf{K}_{ss} & \mathbf{K}_{sL} \\ \mathbf{K}_{Ls} & \mathbf{K}_{LL} \end{bmatrix} \begin{bmatrix} \mathbf{u}_s \\ \mathbf{u}_L \end{bmatrix} = \begin{bmatrix} \mathbf{F}_s \\ \mathbf{F}_L \end{bmatrix}$$

### 2.1 일방향 분리(One-Way Decoupling) 조건과 로컬 방정식

작은 관의 질량 및 연성 관성이 육중한 주변 구조물에 비해 매우 작다면($\|\mathbf{M}_{a,Ls}\| \ll \|\mathbf{M}_{LL} + \mathbf{M}_{a,LL}\|$), 글로벌 해석에서는 작은 관을 생략하고 $\mathbf{u}_L(t), \ddot{\mathbf{u}}_L(t)$를 먼저 구할 수 있습니다.

그러나 **로컬 해석(작은 관 $s$)**의 방정식을 첫 번째 행에서 정확히 분리해 내면 다음과 같습니다.

$$(\mathbf{M}_{ss} + \mathbf{M}_{a,ss})\ddot{\mathbf{u}}_s + \mathbf{C}_{ss}\dot{\mathbf{u}}_s + \mathbf{K}_{ss}\mathbf{u}_s = \mathbf{F}_s(t) \underbrace{- \mathbf{K}_{sL}\mathbf{u}_L(t) - \mathbf{C}_{sL}\dot{\mathbf{u}}_L(t)}_{\text{지지점 기계적 변위/속도 전달}} \underbrace{- \mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L(t)}_{\text{주변 구조물 가속도에 의한 유체 연성 하중}}$$

* **모드해석 영향**: 좌변의 $\mathbf{M}_{a,ss}$는 (1) 관 자체의 배제 질량 효과, (2) 인접 벽/육중한 구조물에 의한 **좁은 간극 구속 증폭**, (3) 관 다발 내 **동위상/역위상 모드 분리**를 모두 포함합니다.
* **동해석 하중 영향**: 우변의 $-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L(t)$는 지지점이 움직이지 않더라도 주변 구조물이 물을 밀어 작은 관에 직접 가하는 **유체 유발 관성 하중**입니다. 이 항을 빠뜨리면 좁은 간극에서 얇은 관의 동응답(변위 및 굽힘응력)이 크게 왜곡될 수 있습니다.

---

## 3. 적용 한계 및 물리적 타당성 점검 기준

| 검토 항목 | 기준식 | 정지 수중 구조물(0~수백 Hz) 판단 기준 |
| :--- | :--- | :--- |
| **비압축성 (음향 한계)** | $\lambda = c/f$, $f_{\text{incomp}} = \frac{c}{8 L_{\text{char}}}$ | 상온수($c \approx 1482\text{ m/s}$), 고온 가압수($c \approx 960\text{ m/s}$). 국부 간극/관경($L_{\text{char}} \lesssim 0.5\text{ m}$)에서는 수백 Hz까지 비압축성 매우 정확. 단, 대형 외통($L_{\text{tank}} \sim 3\text{ m}$)에서 $f \gtrsim c/(2L_{\text{tank}})$ 접근 시 전체 음향 공진 여부 별도 확인 필요. |
| **비점성 (스토크스 경계층)** | $\delta_S = \sqrt{\frac{2\nu}{\omega}}$ | $\delta_S / g \ll 0.1$ 이면 포텐셜 유동(부가질량 지배) 타당. 상온수 10 Hz에서 $\delta_S \approx 0.18\text{ mm}$이므로 간극 $g \gtrsim 2\text{ mm}$ 이상에서는 점성 부가질량 보정이 미미하며 점성 감쇠만 소폭 추가됨. |
| **소진폭 선형성 (KC 수)** | $KC = \frac{2\pi A}{D}$ | $KC \ll 1$ (진폭 $A \ll D, g$)이면 와류 박리 및 비선형 항력 무시 가능. |
| **자유표면 무시 근거** | $\frac{\omega^2 H}{g} \gg 1$ 및 감쇠 $e^{-k d}$ | 수 Hz 이상 구조 모드에서는 슬로싱 무시 가능($\phi=0$ 한계). 자유표면까지 경로가 좁고 길거나 깊이 $d$가 크면 압력 해방이 지수 감쇠하므로 밀폐 영역 가정은 **타당하며 약간 보수적(부가질량 안전측 과대평가)**. |
| **2D 스트립 vs 3D 누설** | 세장비 $L/D$ (Dong 1978) | $L/D \gtrsim 8\sim 10$이면 2D 스트립 이론으로 충분(약간 보수적). 짧은 관/외팔보 끝단($L/D < 5$)은 3D 길이 보정계수 $C_L(L/D)$ 또는 3D 라플라스 검토. |

---

## 4. ASME BPVC Section III 관점의 실무 적용

원자력 기기(ASME Sec. III Subsection NB/NG 및 Nonmandatory Appendix N, NRC SRP 3.9.2 / 3.9.5) 실무에서는 구조물 중요도와 간극비($g/D$)에 따라 다음과 같은 **단계적 스크리닝(Graded Approach)**이 표준적입니다.

1. **Tier 1 (독립/원거리 소형 관, $g/D \gtrsim 3\sim 4$)**: 교차 연성($|M_{12}| / M_{11}$) 및 구속 증폭률이 작음을 정량 확인한 뒤, 단순 자기 부가질량($m_a = \rho_f \frac{\pi D^2}{4}$)만 `MASS21` 또는 밀도 보정으로 반영.
2. **Tier 2 (근접 관/관 다발/좁은 간극, $g/D \lesssim 2\sim 3$)**: 고전 해석해(Fritz, Chung & Chen, Dong) 또는 **임의 단면 2D 라플라스 포텐셜 솔버**로 전체 $\mathbf{M}_a$를 산출하고, ANSYS `MATRIX27` (또는 모달 투영 / `MATRIX50`)으로 로컬 구조 모델에 자기·교차 연성 모두 반영.
3. **Tier 3 (대형 핵심 내부구조물 / 고주파 음향 연성)**: 3D 음향 FSI (`FLUID30`/`FLUID220`) 또는 3D 유체 슈퍼엘레먼트(`MATRIX50`)로 정밀 검증.

---

## 5. 주요 참고 문헌

1. **R. J. Fritz (1972)**, *"The Effect of Liquids on the Dynamic Motions of Immersed Solids"*, ASME J. Eng. Ind., 94(1), 167–173.
2. **S. Levy & J. P. D. Wilkinson (1975)**, *"Calculation of Added Water Mass Effects for Reactor System Components"*, SMiRT-3 / Nuclear Engineering and Design.
3. **S. S. Chen & H. Chung (1976)**, *"Design Guide for Calculating Hydrodynamic Mass, Part I: Circular Cylindrical Structures"*, Argonne National Laboratory, ANL-CT-76-45.
4. **H. Chung & S. S. Chen (1977)**, *"Vibration of a Group of Circular Cylinders in a Confined Fluid"*, ASME J. Appl. Mech., 44(2), 213–217.
5. **R. G. Dong (1978)**, *"Effective Mass and Damping of Submerged Structures"*, Lawrence Livermore Laboratory, UCRL-52342.
6. **R. D. Blevins (1979)**, *"Formulas for Natural Frequency and Mode Shape"*, Van Nostrand Reinhold.
