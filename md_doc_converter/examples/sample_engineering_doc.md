---
title: 단자유도 진동계 및 확관 에너지 흡수장치 해석 샘플 보고서
---

# 단자유도 진동계 및 확관 에너지 흡수장치 해석 샘플

본 문서는 마크다운(`.md`)의 **LaTeX 수식, 표(셀 내부 수식 포함), 그래프 그림, 행렬, 조건식, 코드 블록, 콜아웃**이 아래한글(`.hwpx`), 워드(`.docx`), 파워포인트(`.pptx`)로 네이티브 변환되는지 검증하기 위한 샘플 문서입니다.

---

## 1. 지배 미분방정식 및 주요 파라미터

### 1.1 단자유도 감쇠 진동계 모델

감쇠가 존재하는 단자유도(SDOF) 진동계의 조화 가진 운동방정식은 다음과 같습니다:

$$
m \ddot{u}(t) + c \dot{u}(t) + k u(t) = F_0 \sin(\omega t)
$$

고유진동수 $\omega_n = \sqrt{k/m}$, 감쇠비 $\zeta = \frac{c}{2\sqrt{km}}$, 주파수비 $r = \omega / \omega_n$ 을 도입하면 정상상태 전달함수 크기 $|H(\omega)|$ 는 다음과 같이 정리됩니다:

$$
|H(\omega)| = \frac{1}{\sqrt{(1 - r^2)^2 + (2\zeta r)^2}}, \qquad \phi = \arctan\!\left(\frac{2\zeta r}{1 - r^2}\right)
$$

### 1.1.1 핵심 물리량 정리

표 1. 단자유도 진동계 및 확관 튜브 핵심 물리량

| 물리량 | 기호 | 정의 수식 | 비고 |
|---|---|---|---|
| 고유진동수 | $\omega_n$ | $\sqrt{\frac{k}{m}}$ | 비감쇠 자유진동 기준 |
| 감쇠비 | $\zeta$ | $\frac{c}{2\sqrt{km}}$ | $\zeta < 1$ 저감쇠 조건 |
| 공진 증폭비 | $Q$ | $\frac{1}{2\zeta}$ | $r = 1$ 근방 최대 증폭 |
| 확관 원주 변형률 | $\varepsilon_\theta$ | $\ln(R_1 / R_0)$ | 박벽 튜브 소성 팽창 |

---

## 2. 주파수 응답 함수(FRF) 시각화

![단자유도 진동계 주파수 응답 곡선 (감쇠비별 증폭계수)](figures/sdof_frf.png)

- **저감쇠($\zeta = 0.1$)**: 공진점($\omega / \omega_n \approx 1$)에서 증폭계수가 **5배 이상** 급증합니다.
- **최적 감쇠($\zeta = 0.707$)**: 모든 주파수 대역에서 $|H(\omega)| \le 1$ 을 유지하여 공진 피크를 억제합니다.
- **절연 영역($\omega / \omega_n > \sqrt{2}$)**: 감쇠가 작을수록 고주파 진동 절연 성능이 우수합니다.

> [!IMPORTANT]
> 구조 설계 시 주요 운전 주파수 $\omega$ 는 공진 회피 구간($0.8 \le \omega/\omega_n \le 1.2$)을 반드시 벗어나도록 강성 $k$ 또는 질량 $m$ 을 조정해야 합니다.

※ 참고: 본 주석 문단은 `style_profile.json`의 `custom_styles.remark` 규칙(`※` 접두어)으로 자동 스타일링됩니다.

---

## 3. 다자유도 행렬식 및 비선형 복원력 모델

2자유도 연성 시스템의 행렬 운동방정식은 다음과 같습니다:

$$
\begin{bmatrix} m_1 & 0 \\ 0 & m_2 \end{bmatrix} \begin{bmatrix} \ddot{u}_1 \\ \ddot{u}_2 \end{bmatrix} + \begin{bmatrix} k_1 + k_2 & -k_2 \\ -k_2 & k_2 \end{bmatrix} \begin{bmatrix} u_1 \\ u_2 \end{bmatrix} = \begin{bmatrix} F_1(t) \\ F_2(t) \end{bmatrix}
$$

압축 전용 확관형 크래시패드의 구간별 복원력 $F(s)$ 는 조건식으로 정의됩니다:

$$
F(s) = \begin{cases} k_e s & 0 \le s < s_y \\ F_{\text{ss}} \cdot \left[1 + \left(\frac{\dot{\varepsilon}_\theta}{D}\right)^{1/q}\right] & s \ge s_y \\ 0 & s < 0 \end{cases}
$$

```python
import numpy as np

def sdof_amplification(r: np.ndarray, zeta: float) -> np.ndarray:
    """Compute steady-state harmonic amplification factor |H(r)|."""
    return 1.0 / np.sqrt((1.0 - r**2)**2 + (2.0 * zeta * r)**2)
```
