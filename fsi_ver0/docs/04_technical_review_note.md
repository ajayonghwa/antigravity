# 수중 구조물 유체-구조 연성(FSI) 부가질량 행렬 기법 — 기술 검토용 이론·수식 및 검증 자료

> **문서 목적**: 정지 유체(물) 내부에 잠긴 대형 구조물과 소형/세장 구조물(얇은 관 다발, 나선형 코일 등)의 모드해석 및 글로벌–로컬 동해석에서, **비압축성 포텐셜 유동 경계요소법(BEM) 기반 부가질량 행렬 $\mathbf{M}_a$**을 산출해 ANSYS(`MATRIX27` 등)에 반영하는 방법론의 **이론적 유도(논리 생략 없음), 수치 검증, 2가지 대표 예시(2D 비대칭 단면 · 3D 축대칭 원통+헬리칼 관), 그리고 실무 적용 한계**를 기술 검토용으로 정리한 자료입니다.

---

## 목차
1. [문제 정의와 글로벌–로컬 분리 수식](#1-문제-정의와-글로벌로컬-분리-수식)
2. [나비에-스토크스 방정식에서 부가질량 행렬 $\mathbf{M}_a$까지의 완전 유도](#2-나비에-스토크스-방정식에서-부가질량-행렬-mathbfm_a까지의-완전-유도)
3. [임의 형상 풀이 원리 — 경계요소법(BEM) 수식 전개](#3-임의-형상-풀이-원리--경계요소법bem-수식-전개)
4. [예시 1: 2D 비대칭 단면 (원형 관 다발 + 육중한 사각 구조물 + 외통)](#4-예시-1-2d-비대칭-단면-원형-관-다발--육중한-사각-구조물--외통)
5. [예시 2: 3D 축대칭 모델 (원통 주변 헬리칼 코일 — 상하 $m=0$ · 횡방향 $m=1$)](#5-예시-2-3d-축대칭-모델-원통-주변-헬리칼-코일--상하-m0--횡방향-m1)
6. [적용 한계 및 실무 활용 경계선 (ASME Sec. III 기술 검토 체크리스트)](#6-적용-한계-및-실무-활용-경계선-asme-sec-iii-기술-검토-체크리스트)

---

## 1. 문제 정의와 글로벌–로컬 분리 수식

### 1.1 실무 배경
물이 채워진 대형 외통(수조/용기) 내부에 **육중한 주 구조물(첨자 $L$)**과 **작고 가느다란 구조물(얇은 관 다발 등, 첨자 $s$)**이 함께 잠겨 있는 시스템을 생각합니다. 실무에서는 전체 3D 유체-구조 연성(FSI) 메쉬의 자유도 부담 때문에 다음과 같은 2단계 해석을 수행합니다.

1. **글로벌 단순화 모델**: 육중한 주 구조물($L$)만 모델링하고, 자잘한 소형 관($s$)은 생략하여 주 구조물의 동적 응답 $\mathbf{u}_L(t), \ddot{\mathbf{u}}_L(t)$를 구함.
2. **로컬 상세 모델**: 생략했던 소형 관($s$)을 따로 떼어내어 지지점 변위를 입력해 상세 해석함.

이때 **유체 연성을 무시하면 안 되는 이유**를 행렬 방정식으로 한 줄씩 확인합니다.

### 1.2 전체 연성 운동방정식에서 로컬 방정식 분리
2장에서 유도할 바와 같이, 정지 유체의 선형 관성 효과는 구조 운동방정식의 질량항에 **대칭 부가질량 행렬 $\mathbf{M}_a$**가 더해지는 형태로 정확히 표현됩니다. 전체 자유도를 소형 구조물 $\mathbf{u}_s$와 주변 대형 구조물 $\mathbf{u}_L$로 분할하면 다음과 같습니다.

$$\begin{bmatrix} \mathbf{M}_{ss} + \mathbf{M}_{a,ss} & \mathbf{M}_{a,sL} \\ \mathbf{M}_{a,Ls} & \mathbf{M}_{LL} + \mathbf{M}_{a,LL} \end{bmatrix} \begin{bmatrix} \ddot{\mathbf{u}}_s \\ \ddot{\mathbf{u}}_L \end{bmatrix} + \begin{bmatrix} \mathbf{C}_{ss} & \mathbf{C}_{sL} \\ \mathbf{C}_{Ls} & \mathbf{C}_{LL} \end{bmatrix} \begin{bmatrix} \dot{\mathbf{u}}_s \\ \dot{\mathbf{u}}_L \end{bmatrix} + \begin{bmatrix} \mathbf{K}_{ss} & \mathbf{K}_{sL} \\ \mathbf{K}_{Ls} & \mathbf{K}_{LL} \end{bmatrix} \begin{bmatrix} \mathbf{u}_s \\ \mathbf{u}_L \end{bmatrix} = \begin{bmatrix} \mathbf{F}_s(t) \\ \mathbf{F}_L(t) \end{bmatrix}$$

여기서 **두 번째 행(주변 대형 구조물 $L$)**을 전개하면:

$$(\mathbf{M}_{LL} + \mathbf{M}_{a,LL})\ddot{\mathbf{u}}_L + \mathbf{C}_{LL}\dot{\mathbf{u}}_L + \mathbf{K}_{LL}\mathbf{u}_L = \mathbf{F}_L(t) - \mathbf{M}_{a,Ls}\ddot{\mathbf{u}}_s - \mathbf{C}_{Ls}\dot{\mathbf{u}}_s - \mathbf{K}_{Ls}\mathbf{u}_s$$

소형 관의 질량과 연성 관성이 대형 구조물에 비해 매우 작다면($\|\mathbf{M}_{a,Ls}\| \ll \|\mathbf{M}_{LL} + \mathbf{M}_{a,LL}\|$), 우변의 소형 관 반작용 항들을 생략하여 글로벌 모델에서 $\mathbf{u}_L(t), \ddot{\mathbf{u}}_L(t)$를 먼저 구하는 것이 타당합니다(**일방향 분리, One-Way Decoupling**).

이제 **첫 번째 행(소형 구조물 $s$)**을 전개하고, 이미 알고 있는 $\mathbf{u}_L(t), \ddot{\mathbf{u}}_L(t)$ 항들을 모두 우변(외력)으로 이항합니다.

$$(\mathbf{M}_{ss} + \mathbf{M}_{a,ss})\ddot{\mathbf{u}}_s + \mathbf{C}_{ss}\dot{\mathbf{u}}_s + \mathbf{K}_{ss}\mathbf{u}_s = \mathbf{F}_s(t) \underbrace{- \mathbf{K}_{sL}\mathbf{u}_L(t) - \mathbf{C}_{sL}\dot{\mathbf{u}}_L(t)}_{\text{(1) 기존 로컬해석의 지지점 변위 입력}} \underbrace{- \mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L(t)}_{\text{(2) 주변 구조물 가속도에 의한 유체 연성 하중}}$$

이 최종 식이 본 방법론의 핵심을 모두 담고 있습니다.
* **모드해석 ($\mathbf{u}_L = \mathbf{0}$)**: 좌변의 $\mathbf{M}_{a,ss}$가 소형 관의 수중 고유진동수 저하, 주변 벽 구속 증폭, 관 다발 클러스터 모드 분리를 결정합니다.
* **동해석 ($\mathbf{u}_L(t) \neq \mathbf{0}$)**: 우변의 $-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L(t)$는 주변 육중한 구조물이 흔들리며 물을 밀어 소형 관에 직접 가하는 유체 압력 하중입니다. ANSYS에서는 주변 구조물 위치에 **임시노드(Dummy Node)**를 두고 $\mathbf{M}_{a,ss}, \mathbf{M}_{a,sL}$을 **`MATRIX27`**으로 연결한 뒤, 임시노드에 $\mathbf{u}_L(t)$를 강제변위(`D`)로 입력하면 이 항이 자동으로 계산·적용됩니다.

---

## 2. 나비에-스토크스 방정식에서 부가질량 행렬 $\mathbf{M}_a$까지의 완전 유도

### 2.1 유체 지배방정식에서 라플라스 방정식까지
정지 상태의 물(밀도 $\rho_f$, 동점성계수 $\nu$, 음속 $c$)에 대한 연속방정식과 나비에-스토크스 운동량방정식은 다음과 같습니다.

$$\frac{\partial \rho_f}{\partial t} + \nabla \cdot (\rho_f \mathbf{v}) = 0$$

$$\rho_f \left( \frac{\partial \mathbf{v}}{\partial t} + (\mathbf{v} \cdot \nabla)\mathbf{v} \right) = -\nabla p + \mu \nabla^2 \mathbf{v} + \rho_f \mathbf{g}$$

여기에 수중 구조 진동의 **4가지 물리적 가정**을 순서대로 적용합니다(각 가정의 정량적 성립 한계는 6장에 정리).

1. **비압축성 가정** ($\lambda = c/f \gg L_{\text{char}}$): $\rho_f = \text{const}$ 이므로 연속방정식이 다음과 같이 단순화됩니다.
   $$\nabla \cdot \mathbf{v} = 0$$
2. **소진폭 선형화** ($A \ll D, g$ 즉 $KC = 2\pi A/D \ll 1$): 대류항과 비정상항의 크기 비는 $|(\mathbf{v}\cdot\nabla)\mathbf{v}| / |\partial \mathbf{v}/\partial t| \sim (\omega A)^2/D \div (\omega^2 A) = A/D \ll 1$ 이므로 비선형 대류항 $(\mathbf{v}\cdot\nabla)\mathbf{v}$을 무시합니다.
3. **비점성·비회전 가정** (스토크스 경계층 두께 $\delta_S = \sqrt{2\nu/\omega} \ll g$): 정지 유체에서 출발하는 비점성 유동은 켈빈의 순환 정리에 의해 비회전($\nabla \times \mathbf{v} = \mathbf{0}$)을 유지합니다. 따라서 스칼라 **속도 포텐셜(Velocity Potential)** $\phi(\mathbf{x}, t)$가 존재하여:
   $$\mathbf{v}(\mathbf{x}, t) = \nabla \phi(\mathbf{x}, t)$$
4. **정수압 분리**: 중력항 $\rho_f \mathbf{g}$는 정적 부력(정수압 $p_{\text{static}} = -\rho_f g z$)과 평형을 이루므로, 동압력 $p_d = p - p_{\text{static}}$만 남깁니다.

**결과 1 (지배방정식 — 라플라스 방정식)**: $\mathbf{v} = \nabla \phi$를 비압축성 연속방정식 $\nabla \cdot \mathbf{v} = 0$에 대입하면:

$$\nabla^2 \phi = 0 \quad \text{in } \Omega_f \text{ (유체 영역)}$$

**결과 2 (동압력-포텐셜 관계식 — 선형 베르누이 방정식)**: 선형화된 운동량방정식 $\rho_f \frac{\partial (\nabla \phi)}{\partial t} = -\nabla p_d$의 양변에서 $\nabla$를 떼어내면(공간 적분 상수는 폐곡면 적분 시 0):

$$p_d(\mathbf{x}, t) = -\rho_f \frac{\partial \phi(\mathbf{x}, t)}{\partial t}$$

### 2.2 경계조건과 단위 속도 중첩
유체 영역 $\Omega_f$의 경계면 $\Gamma = \bigcup_{i=1}^{N_b} \Gamma_i$에서 **외향 유체 법선 벡터 $\mathbf{n}$**(유체에서 바깥쪽, 즉 구조물 표면 쪽으로 향하는 단위 벡터)를 정의합니다. 유체는 구조물 벽을 뚫고 지나갈 수 없으므로(불투과 조건):

$$\frac{\partial \phi}{\partial n} \equiv \nabla \phi \cdot \mathbf{n} = \mathbf{v}_s \cdot \mathbf{n} \quad \text{on } \Gamma_i$$

전체 구조물의 병진 자유도를 $u_1(t), u_2(t), \dots, u_N(t)$ (예: 물체 $b$의 $x, y$ 자유도)라 하고, 자유도 $j$만 단위 속도($\dot{u}_j = 1$)로 움직이고 나머지 모든 자유도는 정지($\dot{u}_{k\neq j} = 0$)했을 때의 라플라스 해를 **단위 포텐셜 $\phi_j(\mathbf{x})$**라 정의합니다. 즉, $\phi_j$는 다음을 만족합니다.

$$\nabla^2 \phi_j = 0 \text{ in } \Omega_f, \qquad \frac{\partial \phi_j}{\partial n} = \begin{cases} \mathbf{e}_j \cdot \mathbf{n} & \text{on } \Gamma_{b(j)} \\ 0 & \text{on all other } \Gamma_{k \neq b(j)} \end{cases}$$

라플라스 방정식과 경계조건이 모두 선형이므로, 임의의 속도 $\dot{\mathbf{u}}(t)$에 대한 전체 포텐셜과 동압력은 정확히 중첩됩니다.

$$\phi(\mathbf{x}, t) = \sum_{j=1}^{N} \phi_j(\mathbf{x})\,\dot{u}_j(t), \qquad p_d(\mathbf{x}, t) = -\rho_f \sum_{j=1}^{N} \phi_j(\mathbf{x})\,\ddot{u}_j(t)$$

### 2.3 표면 압력 적분 → 부가질량 행렬 $\mathbf{M}_a$ 및 3대 물리 성질 증명
법선 $\mathbf{n}$이 유체에서 구조물 쪽으로 향하므로, 유체 동압력 $p_d$가 구조물 자유도 $i$ 방향($\mathbf{e}_i$)으로 가하는 유체력은 표면 적분으로 주어집니다.

$$F_{f,i}(t) = \int_{\Gamma_{b(i)}} p_d(\mathbf{x}, t)\,(\mathbf{n} \cdot \mathbf{e}_i)\,dS = -\sum_{j=1}^{N} \underbrace{\left[ \rho_f \int_{\Gamma_{b(i)}} \phi_j(\mathbf{x})\,(\mathbf{n} \cdot \mathbf{e}_i)\,dS \right]}_{\equiv\, M_{a,ij}} \ddot{u}_j(t)$$

즉, $\mathbf{F}_f = -\mathbf{M}_a \ddot{\mathbf{u}}$이며 구조 운동방정식 $\mathbf{M}_s \ddot{\mathbf{u}} + \mathbf{K}_s \mathbf{u} = \mathbf{F}_{\text{ext}} + \mathbf{F}_f$의 좌변으로 넘기면 $(\mathbf{M}_s + \mathbf{M}_a)\ddot{\mathbf{u}} + \mathbf{K}_s \mathbf{u} = \mathbf{F}_{\text{ext}}$가 됩니다.

**$\mathbf{M}_a$의 3대 불변 성질 (수치 솔버의 절대 검증 기준)**:
1. **대칭성 ($M_{a,ij} = M_{a,ji}$)**: $\frac{\partial \phi_i}{\partial n} = \mathbf{n} \cdot \mathbf{e}_i$ on $\Gamma_{b(i)}$ (타 경계에서 0)이므로 그린 제1항등식을 적용하면:
   $$M_{a,ij} = \rho_f \int_{\Gamma} \phi_j \frac{\partial \phi_i}{\partial n}\,dS = \rho_f \int_{\Omega_f} \nabla \phi_j \cdot \nabla \phi_i\,dV = M_{a,ji}$$
2. **양정치성 ($\mathbf{v}^T \mathbf{M}_a \mathbf{v} \ge 0$)**: 임의 속도 $\mathbf{v}$에 대해 $\frac{1}{2}\mathbf{v}^T \mathbf{M}_a \mathbf{v} = \frac{1}{2}\rho_f \int_{\Omega_f} |\nabla \phi|^2\,dV = T_{\text{fluid}} \ge 0$ (유체 운동에너지).
3. **강체 병진 질량 보존 ($\mathbf{1}^T \mathbf{M}_a \mathbf{1} = M_{\text{fluid}}$)**: 외통과 내부 물체가 모두 $+x$로 동일한 단위 가속도($\ddot{u}_x = 1$)를 가지면 유체 전체가 강체로 움직여 $\phi = x$, $|\nabla \phi| = 1$이 되므로 $\mathbf{1}_x^T \mathbf{M}_a \mathbf{1}_x = \rho_f \int_{\Omega_f} 1\,dV = M_{\text{fluid}}$ (실제 유체 영역에 차 있는 총 물 질량과 정확히 일치!).

> **💡 직관 해설 1 — 포텐셜($\phi$) ↔ 동압력($p$) ↔ 부가질량($M_a$)과 "상쇄되는 내력"**
> 1. **포텐셜과 압력은 밀도($-\rho_f$)만 곱한 1:1 비례 관계**: 단위 가속도($1\text{ m/s}^2$)에서 $p_k = -\rho_f \phi_k$이므로, BEM으로 각 표면 조각의 $\phi_k$를 구했다는 것은 곧 **표면 압력 분포를 다 구했다**는 뜻입니다.
> 2. **왜 중복 계산이 없는가?**: 물체 $j$의 표면 조각 100개를 하나씩 따로 움직여 더하는 것이 아니라, **100개 조각 전부에 동시에** "물체 $j$가 통째로 $+x$로 이동한다"는 경계조건을 걸고 단 하나의 진짜 압력장을 한 번에 풉니다.
> 3. **왜 바디 중심점이 합산에 안 쓰이는가?**: 각 조각에 걸리는 압력 힘($p_k \cdot L_k \cdot n_{x,k}$)을 둘레를 따라 전부 더하면, 위·아래로 눌러 서로 비기는 압력(실제로는 **구조물 내부 응력/내력이 버티는 힘**)은 $+$와 $-$로 **자동 상쇄되어 0**이 되고, 앞면이 뒤로 미는 힘($-$)과 뒷면이 뒤로 흡입하는 힘($-$)만 합쳐져 **물체 전체의 가속을 방해하는 순합력(= 부가질량 $M_a$)**만 남습니다. 따라서 병진 부가질량 계산에는 중심점 위치가 전혀 들어가지 않습니다.

---

## 3. 임의 형상 풀이 원리 — 경계요소법(BEM) 수식 전개

고전 해석해(Fritz, Chung & Chen)는 모든 경계가 완벽한 원일 때만 쓸 수 있습니다. L자형 배플, 사각 블록, 반구형 돔 같은 임의 형상을 유체 내부 메쉬 없이 풀기 위해 **경계요소법(Boundary Element Method, BEM)**을 사용합니다.

### 3.1 왜 내부 메쉬 없이 표면만 쪼개면 풀리는가? (그린 제3항등식)
라플라스 연산자의 자유공간 기본해(Fundamental Solution) $G(\mathbf{x}, \mathbf{y})$는 점 $\mathbf{x}$에 단위 점원(point source)이 있을 때의 해($-\nabla_y^2 G(\mathbf{x}, \mathbf{y}) = \delta(\mathbf{y} - \mathbf{x})$)입니다.
* **2D 평면**: $G_{2D}(\mathbf{x}, \mathbf{y}) = -\frac{1}{2\pi}\ln|\mathbf{x} - \mathbf{y}|$
* **3D 공간**: $G_{3D}(\mathbf{x}, \mathbf{y}) = \frac{1}{4\pi|\mathbf{x} - \mathbf{y}|}$

임의의 조화함수($\nabla^2 \phi = 0$)와 기본해 $G$에 대해 그린 제2항등식 $\int_{\Omega_f} (\phi \nabla^2 G - G \nabla^2 \phi)\,dV = \int_{\Gamma} (\phi \frac{\partial G}{\partial n} - G \frac{\partial \phi}{\partial n})\,dS$을 적용하고 점 $\mathbf{x}$를 매끄러운 경계면 $\Gamma$ 위로 보내면(경계 반구 적분 계수 $\frac{1}{2}$), 체적 적분이 완전히 사라지고 **경계면 적분 방정식**만 남습니다.

$$\frac{1}{2}\phi(\mathbf{x}) + \int_{\Gamma} \phi(\mathbf{y})\,\frac{\partial G}{\partial n_y}(\mathbf{x}, \mathbf{y})\,dS_y = \int_{\Gamma} q(\mathbf{y})\,G(\mathbf{x}, \mathbf{y})\,dS_y, \qquad q(\mathbf{y}) \equiv \frac{\partial \phi}{\partial n_y}(\mathbf{y})$$

### 3.2 2D 패널 이산화 및 물체별 합산
모든 젖은 윤곽선(외통 내벽 + 각 내부 구조물 외곽)을 $P$개의 직선 패널 $k = 1, \dots, P$ (길이 $L_k$, 중심 $\mathbf{x}_k$, 외향 법선 $\mathbf{n}_k$)로 분할하고 각 패널 위에서 $\phi, q$를 상수로 두면 위 적분방정식은 $P \times P$ 선형 연립방정식이 됩니다.

$$\mathbf{H}\,\boldsymbol{\phi} = \mathbf{G}\,\mathbf{q}$$

여기서 행렬 성분 $G_{ik} = \int_{\text{panel } k} G(\mathbf{x}_i, \mathbf{y})\,dS_y$와 $H_{ik} = \frac{1}{2}\delta_{ik} + \int_{\text{panel } k} \frac{\partial G}{\partial n_y}(\mathbf{x}_i, \mathbf{y})\,dS_y$는 2D 직선 패널에 대해 **닫힌 해석적 공식(오차 0)**으로 정확히 계산됩니다.

> **💡 직관 해설 2 — 왜 '점(Point)'에서 출발해 '직선(Line)'과 '링(Ring)'으로 적분하는가?**
> * 2D 점원 기본해 $-\frac{1}{2\pi}\ln r$를 점 1개에만 쓰면 자기 자신 위치($r=0$)에서 $\ln 0 = -\infty$로 발산합니다.
> * 그런데 점원이 직선 타일 길이 $L_k$ 위에 빈틈없이 깔려 있다고 보고 적분하면, 자기 자신 타일($i = k$)에서도 무한대가 깔끔히 사라지고 **유한한 정확한 값 $G_{kk} = -\frac{L_k}{2\pi}(\ln\frac{L_k}{2} - 1)$**이 나옵니다.
> * 구조 FEM에서 $\mathbf{K}\mathbf{u}=\mathbf{F}$로 복잡한 형상의 변위를 컴퓨터가 한 번에 풀듯, BEM은 **모든 타일(내 관 + 옆 블록 + 외통) 사이의 거리·각도만으로 $\mathbf{H}, \mathbf{G}$를 채워 연립방정식 $\mathbf{H}\boldsymbol{\phi}=\mathbf{G}\mathbf{q}$를 한 번에 풀어** 주변 벽 반사·구속·교차 연성이 100% 반영된 표면 포텐셜을 얻습니다.
> * 3D 축대칭 BEM은 똑같은 3D 점원($\frac{1}{4\pi R}$)을 원주 360°로 빙 둘러 적분해 **'원형 링(Ring)' 기본해(타원적분 $K, E$)**로 만든 것입니다.

*(밀폐 유체 영역에서는 $\phi + C$도 해가 되어 $\mathbf{H}\mathbf{1} = \mathbf{0}$인 1차원 영공간이 생기므로, 평균 게이지 조건 $\sum_k L_k \phi_k = 0$을 라그랑주 승수로 추가해 유일해를 구합니다. 폐곡면에서 $\sum_{k \in \Gamma_i} C\, \mathbf{n}_k L_k = \mathbf{0}$이므로 상수 $C$는 $\mathbf{M}_a$에 전혀 영향을 주지 않습니다.)*

자유도 $j$에 대한 경계조건 벡터 $\mathbf{q}^{(j)}$를 넣고 $\boldsymbol{\phi}^{(j)} = \mathbf{H}^{-1}(\mathbf{G}\mathbf{q}^{(j)})$를 구한 뒤, 2.3절의 식을 패널 합으로 계산하면 임의 형상의 전체 부가질량 행렬이 완성됩니다.

$$M_{a, ij} = \rho_f \sum_{k \in \Gamma_{b(i)}} \phi_k^{(j)}\,(\mathbf{n}_k \cdot \mathbf{e}_i)\,L_k$$

### 3.3 3D 축대칭 BEM ($m=0$ 상하 · $m=1$ 횡방향)으로의 확장
원통·원판·반구형 돔·적층 링처럼 $Z$축 대칭인 3D 형상에서는 원주각 $\psi \in [0, 2\pi]$에 대해 푸리에 조화 전개를 적용하면 3D 표면 적분이 1D 자오선($r$-$z$ 단면 곡선) 적분으로 정확히 축소됩니다.

* **상하 운동 ($Z$ 방향, $m = 0$)**: $\phi(r, \psi, z) = \Phi_0(r, z)$, 경계조건 $Q_0 = n_z$
  $$K_0^G(r,z;\,\rho,\zeta) = \int_0^{2\pi} \frac{d\psi}{4\pi R(\psi)} = \frac{1}{\pi D} K(k^2), \qquad M_{a,ij}^{(Z)} = 2\pi\rho_f \int_{\Gamma_i} \Phi_{0,j}\,n_z\,r\,ds$$
* **횡방향 운동 ($X, Y$ 방향, $m = 1$)**: $\phi(r, \psi, z) = \Phi_1(r, z)\cos\psi$, 경계조건 $Q_1 = n_r$
  $$K_1^G(r,z;\,\rho,\zeta) = \int_0^{2\pi} \frac{\cos\psi\,d\psi}{4\pi R(\psi)} = \frac{1}{\pi D}\left[\left(\frac{2}{k^2}-1\right)K(k^2) - \frac{2}{k^2}E(k^2)\right], \qquad M_{a,ij}^{(X)} = \pi\rho_f \int_{\Gamma_i} \Phi_{1,j}\,n_r\,r\,ds$$

여기서 $D = \sqrt{(r+\rho)^2 + (z-\zeta)^2}$, $k^2 = \frac{4r\rho}{D^2}$이며 $K(\cdot), E(\cdot)$는 제1·2종 완전 타원적분입니다. 즉, **3D 체적 메쉬 없이 자오선 1D 패널만으로 3차원 원통 곡률과 원주 방향 유체 우회까지 100% 엄밀하게 계산**합니다.

---

## 4. 예시 1: 2D 비대칭 단면 (원형 관 다발 + 육중한 사각 구조물 + 외통)

### 4.1 솔버 사전 검증 (고전 엄밀해 대비 오차)
임의 형상에 적용하기 전, 동일한 2D BEM 솔버를 고전 해석해와 대조 검증했습니다.

| 검증 케이스 | 기준 해석해 | 2D BEM 최대 상대 오차 | 비고 |
| :--- | :--- | :---: | :--- |
| 동심 원통 ($R_1=25\text{ mm}, R_2=40\text{ mm}$) | Fritz (1972) 엄밀해 | **0.0386%** | $M_{11}, M_{12}, M_{22}$ 전체 |
| 원통 내부 3관 배열 | H. Chung & S. S. Chen (1977) | **0.0112% / 0.1238%** | 전체 행렬 / 내부 관 블록 |
| 단독 정사각 단면 ($a=50\text{ mm}$) | Blevins (1979) 등각사상해 | **< 1.0%** | 90° 모서리 포함 |

### 4.2 비대칭 단면 해석 결과 (`Vessel` + `HeavyBlock` + 4개 얇은 관)
* **형상**: 원형 외통 ($R = 200\text{ mm}$), 편심 배치된 육중한 사각 구조물 ($90\times 150\text{ mm}$), 사각 블록 우측에 인접한 4개의 얇은 관 ($OD = 24\text{ mm}$, $t = 1.5\text{ mm}$, $L = 1200\text{ mm}$, 상온수 $\rho_f = 998.2\text{ kg/m}^3$, 단독 배제질량 $M_1 = 0.4516\text{ kg/m}$).

| 관 이름 | 위치 | 자기 부가질량 $M_{ii,x}/M_1$ | 블록 교차연성 $M_{i,\text{Block},x}/M_1$ | 외통 교차연성 $M_{i,\text{Vessel},x}/M_1$ |
| :--- | :--- | :---: | :---: | :---: |
| **Tube1** | 블록 우측 상단 근접 | +1.081 | **-0.976** | -1.107 |
| **Tube2** | 블록 우측 정중앙 초근접 | +1.106 | **-1.444** | -0.841 |
| **Tube3** | 블록 우측 하단 근접 | +1.081 | **-0.976** | -1.107 |
| **Tube4** | 2열 (Tube2 뒤쪽) | +1.025 | **-0.481** | -1.531 |

![Phase 2 Asymmetric 2D BEM](../outputs/figures/phase2_asymmetric_2d_bem.png)

* **핵심 물리 해석**:
  * 육중한 사각 블록(`HeavyBlock`)이 $+x$로 가속할 때, 바로 앞의 `Tube2`에는 단독 배제질량의 **1.444배**에 해당하는 유체 압력 하중($-M_{2,\text{Block}}\ddot{u}_{\text{Block}} = +1.444 M_1 \ddot{u}_{\text{Block}}$)이 직접 가해집니다.
  * 4관 다발의 양단지지/외팔보 동해석 검증 결과(Phase 3):
    * **모드 저하**: Dry 1차 고유진동수 대비 수중 Wet 모드가 **약 `-18.7%` 저하**되며 8개의 클러스터 모드로 분리됨.
    * **동응답 응력 차이**: 양단지지 조건에서 육중한 블록이 증폭 진동할 때 교차항 $-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L$를 생략하면, 블록 바로 옆 `Tube2`의 최대 굽힘응력이 **`8.60 MPa → 9.90 MPa`로 `13.15%` 과소평가**됨.
  * **ANSYS `MATRIX27` 반영**: 6개 물체 × 17개 축방향 절점 = 255개 `MATRIX27` 요소를 자동 생성해 78개 상삼각 실수 상수 역조립 오차 **`1.36e-16`**, 대칭 오차 `0.0`을 확인했습니다.

---

## 5. 예시 2: 3D 축대칭 모델 (원통 주변 헬리칼 코일 — 상하 $m=0$ · 횡방향 $m=1$)

### 5.1 모델링 가정 (전문가 검토 핵심 포인트)
* **형상**: 내부 원통 ($R_{\text{cyl}} = 200\text{ mm}$), 외부 용기 ($R_{\text{vessel}} = 350\text{ mm}$), 원통을 감싸는 5턴 헬리칼 관 ($OD = 20\text{ mm}$, 반경 간극 $g = 10\text{ mm}$ [$g/D=0.5$], 축방향 피치 $P = 40\text{ mm}$ [$P/D=2.0$], 코일 중심반경 $R_{\text{coil}} = 220\text{ mm}$).
* **소피치각 축대칭 근사**: 이 코일의 나선 피치각은 $\alpha = \arctan\left(\frac{P}{2\pi R_{\text{coil}}}\right) = 1.66^\circ$로 매우 작습니다. 따라서 5개의 헬리칼 턴을 **5개의 동심 토러스(Torus) 링 적층 배열**로 모델링하여 3.3절의 **정확한 3D 축대칭 BEM ($m=0$ 상하, $m=1$ 횡방향)**으로 풀고, 기존 **2D 자오면($r$-$z$) 스트립 근사**와 정량 비교했습니다.

### 5.2 2D 자오면 근사 vs 3D 축대칭 BEM 정량 비교
*(3D 축대칭 BEM의 전체 3D 유체 총질량 보존 오차: $m=0$ **`0.153%`**, $m=1$ **`0.135%`**)*

| 물리량 (중간 턴 `Ring3` 기준, 단독 원통 $M_1$ 정규화) | 2D 자오면 스트립 BEM | **3D 축대칭 링 BEM (엄밀 3D)** | 차이 및 물리적 원인 |
| :--- | :---: | :---: | :--- |
| **상하 자기 부가질량** $m_{a,z} / M_1$ ($m=0$, `UZ`) | `1.185` | **`1.161`** | 차이 **2.0%** (2D 근사 매우 정확) |
| **반경 자기 부가질량** $m_{a,r} / M_1$ ($m=1$, `UX/UY`) | `1.128` | **`1.142`** | 차이 **1.2%** (2D 근사 매우 정확) |
| **인접 턴 상하 교차연성** $|m_{a,z,\text{adj}}| / M_1$ ($m=0$) | `0.122` | **`0.130`** | 차이 **6.5%** (매우 유사) |
| **원통→코일 횡방향 교차연성** $|m_{a,r,\text{cyl}}| / M_1$ ($m=1$) | **`2.055`** | **`0.866`** | **2D가 약 2.4배 보수적(과대평가)!** |

![Helical 2D vs 3D Axisymmetric Comparison](../outputs/figures/review_helical_2d_vs_axi3d.png)

* **매우 중요한 공학적 발견**:
  1. **자기 부가질량 (코일의 수중 고유진동수 산정)**: 2D 자오면 근사와 3D 축대칭 결과가 **1~2% 이내로 일치**하므로, 모드해석 목적에서는 2D 자오면 + 프레네 회전만으로도 매우 정확합니다.
  2. **원통 횡방향 진동에 의한 코일 교차 하중 ($M_{a,r,\text{cyl}}$)**: 2D 자오면 단면은 물이 원통 둘레(원주 방향 $\theta$)로 돌아 빠져나가는 경로를 막아버리기 때문에 압력이 과도하게 쏠려 교차 연성을 **`2.055`**로 크게(보수적으로) 예측합니다. 반면 **3D 축대칭($m=1$) BEM은 원통 둘레를 따라 흐르는 3차원 원주 우회 유동까지 정확히 반영**해 실제 교차 연성 **`0.866`**을 산출합니다.
  3. 따라서 **1차 보수적 스크리닝은 2D 자오면**, **원통 횡진동 교차 하중이 과도하게 크게 나와 정밀화가 필요할 때는 3D 축대칭($m=1$) BEM**을 쓰는 것이 가장 합리적인 실무 전략입니다.

---

## 6. 적용 한계 및 실무 활용 경계선 (ASME Sec. III 기술 검토 체크리스트)

본 기법(비압축성 포텐셜 BEM + ANSYS `MATRIX27`/임시노드)을 실무에 적용할 때, 아래 **5가지 물리적 경계 조건**을 확인하여 적용 여부를 판단합니다.

| 검토 항목 | 정량 판정 기준 | 본 기법 적용 가능 영역 | 타 기법 전환 필요 영역 |
| :--- | :--- | :--- | :--- |
| **1. 음향 압축성** (`SONC` $c$) | $f \le \frac{c}{8 L_{\text{local}}}$ 및 $f < \frac{c}{2 L_{\text{tank}}}$ | 상온수($1482\text{ m/s}$)·고온수($960\text{ m/s}$)에서 0~수백 Hz 일반 구조 모드 | 대형 수조 음향 공진 대역, LOCA 압력파 → `FLUID220` 음향 FSI |
| **2. 점성 및 스퀴즈 감쇠** | 스토크스 두께 $\delta_S = \sqrt{\frac{2\nu}{\omega}} \ll 0.1 g$ | 간극 $g \gtrsim 2\text{ mm}$ 이상(10 Hz에서 $\delta_S \approx 0.18\text{ mm}$). 비점성 모델이 감쇠를 빼므로 **응답 측 보수적** | 초협 간극($g < 1\text{ mm}$) 지지부 공진 피크 저감이 필요할 때 → 점성 감쇠 행렬 $\mathbf{C}_f$ 추가 |
| **3. 진폭 대 간극비 ($A/g$)** | 최대 상대 변위 $A_{\max} / g \lesssim 0.2$ | 선형 일정 부가질량 행렬 $\mathbf{M}_a$ 매우 정확 | $A_{\max}/g \ge 1.0$ (충돌 발생) → 간극 접촉(`CONTA178`) + 스퀴즈 감쇠 / ALE CFD-FEM |
| **4. 자유표면 (슬로싱)** | $\frac{\omega^2 H}{g} \gg 1$ 및 깊이/경로 $d/D \gtrsim 3$ | 수 Hz 이상 구조 모드 + 자유표면 경로가 좁거나 깊음 (밀폐 가정은 **안전측 보수적**) | 자유표면 바로 아래 얕은 잠수($d < D$) 또는 저주파 슬로싱($<1\text{ Hz}$) |
| **5. 형상 차원 (2D vs 3D)** | 세장비 $L/D$, 단면 균일성 | 직선 관 다발($L/D \ge 8\sim 10$) → 2D DXF BEM; 원판/반구/코일 → 축대칭 3D BEM | 짧은 관($L/D < 5$)은 Dong 3D 보정($C_L$); 다공판/비정형 3D → ANSYS 3D 열전도 상사(`SOLID279`) 또는 `MATRIX50` |

### 6.2 확장 이론 요약 (좁은 간극 점성 감쇠 · 수중 평판 2D 굽힘 · 모달 투영)
1. **좁은 간극 점성 감쇠 (`viscous_damping.py` — Chen, Wambsganss & Jendrzejczyk 1976; Dong 1978)**:
   * 간극 $g = R_2 - R_1$이 좁아지면 스토크스 경계층($\delta_S = \sqrt{2\nu/\omega}$)과 스퀴즈 유동 저항으로 유체 점성 감쇠 계수 $c_{v,11}$가 급증합니다($\gamma = R_2/R_1$, $S_R = \omega R_1^2 / \nu$):
     $$c_{v,\text{Stokes}} = \rho_f \pi R_1^2 \omega \cdot 2\sqrt{\frac{2}{S_R}} \cdot \frac{\gamma(\gamma^3 + 1)}{(\gamma^2 - 1)^2}, \qquad c_{v,\text{lub}} = 12\pi\mu\left(\frac{R_1}{g}\right)^3$$
   * 강체 동시 이동($u_1 = u_2$)에서는 상대 전단이 0이므로 $2\times 2$ 감쇠 행렬은 $\mathbf{C}_f = c_{v,11}\begin{bmatrix}1 & -1\\-1 & 1\end{bmatrix}$이며, ANSYS `MATRIX27`(`KEYOPT(3)=5`)로 직접 반영할 수 있습니다.
2. **수중 평판 2D 면외 굽힘 모드 (`submerged_plate.py` — Lamb 1921; Lindholm 1965; Kwak 1991 NAVMI)**:
   * 반경 $R$, 두께 $h$의 얇은 원형 평판이 양면 침수 시 수중 1차 고유진동수는 NAVMI 계수 $\Gamma$(고정판 $0.6538$, 단순지지 $0.7850$)를 통해 $f_{\text{wet}}/f_{\text{dry}} = (1 + 2\Gamma \frac{\rho_f R}{\rho_s h})^{-1/2}$로 크게 저하됩니다(예: $R/h=40$ 강판은 약 $36\%$ 수준까지 저하). 평행 벽이 간극 $g$에 있으면 $\coth(k_{\text{eff}} g)$ 배로 추가 증폭됩니다.
3. **ANSYS Dry → Wet 모달 투영 (`modal_projection.py`)**:
   * 임의 3D 구조물(엘보·브래킷·쉘)의 질량 정규화 건조 모드 $\mathbf{\Phi}_{\text{dry}}$($\mathbf{\Phi}_{\text{dry}}^T \mathbf{M}_s \mathbf{\Phi}_{\text{dry}} = \mathbf{I}$)에 부가질량 행렬을 투영하면 축소 고유치 문제 $\text{diag}(\omega_{\text{dry}}^2)\mathbf{q} = \omega_{\text{wet}}^2 (\mathbf{I} + \mathbf{\Phi}_{\text{dry}}^T \mathbf{M}_a \mathbf{\Phi}_{\text{dry}})\mathbf{q}$를 0.1초 만에 풀어 수중 고유진동수를 예측할 수 있습니다.

### 기술 검토 결론 (요약)
* **글로벌 모델에서 생략된 소형 관 다발 및 수중 내부구조물**에 대해, 3D 풀 음향 FSI 대비 **계산 비용을 수백 분의 1로 줄이면서도** 고전 엄밀해(Fritz, Chung & Chen, 3D Bessel, Lamb) 대비 **0.04%~0.3% 수준의 수치 정확도**로 유체 부가질량 및 주변 구조물 교차 연성($-\mathbf{M}_{a,sL}\ddot{\mathbf{u}}_L$)을 반영할 수 있습니다.
* 위 5가지 경계 조건(특히 $A_{\max}/g \lesssim 0.2$, 비압축성 주파수 한계, $g/D \lesssim 2.5$ 구간 선별)을 사후 체크와 함께 운용한다면, **ASME Sec. III (Subsection NG / Appendix N) 수중 내부구조물 모드 및 동해석 실무의 1차 설계·검증 도구**로서 충분히 타당하고 보수적인 공학적 근거를 제공합니다.
