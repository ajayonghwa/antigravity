# elastomeric_split_research — 분리된 인장/압축 시험 기반 면진요소 연구

실제 시험실의 **Case 1(인장 단독 반복 + 압축 단독 반복 분리 시험, 재시험 전 휴식으로 인한 비영점 초기힘 $F_0 \neq 0$, 나뭇잎형 루프)** 환경에서 VRM·Leaf-VRM·Song & Der Kiureghian(2006)의 동시 피팅 정확도와 미관측 지진 교차 외삽 성능을 검증한 독립 연구 프로젝트입니다.

> 📘 상세 분석 및 정량 결과는 **[RESEARCH_REPORT.md](RESEARCH_REPORT.md)**를 참고하세요.

## 파일 구성
- `models.py` — Baseline VRM, Leaf-VRM (`f0 + eta*|u|`, signed gap, 격자 단조성·밴드 불변성 검증), Original SDK(2006) & Fair SDK+ Bouc–Wen
- `virtual_rig.py` — 독립 물리 가상 시험기 (비대칭 초탄성 + 힘공간 3-branch Prony 점탄성 + 독립 Mullins + 6-슬라이더 Iwan 마찰 뱅크)
- `joint_fitter.py` — 인장 CSV + 압축 CSV 동시 피팅기 (`all` vs `stabilized` 손실 모드 지원, 영점 조작 없이 `(u[0], F[0])` 그대로 시작)
- `run_research_study.py` — 실험 1(4종 모델 비교·지진 외삽) & 실험 2(휴식시간 0s/30s/300s 강건성) 실행 및 그래프 생성
- `test_research_models.py` — 접선강성 수치미분(<1e-7), Semigroup 불변(<1e-12), 휴식 완화 물리 검증 단위 테스트
- `results/` — `fig1_model_comparison_extrapolation.png`, `fig2_pause_robustness.png`, `benchmark_summary.json`

## 실행 방법
```bash
# 단위 테스트
PYTHONPATH=. .unified_venv/bin/python -m unittest elastomeric_split_research/test_research_models.py -v

# 전체 연구 벤치마크 및 그래프 재생성
MPLCONFIGDIR=/tmp/mpl PYTHONPATH=. /opt/homebrew/bin/python3 elastomeric_split_research/run_research_study.py
```
