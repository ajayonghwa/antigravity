# fsi_ver0 (v1.0) — 수중 유체-구조 연성(FSI) 부가질량 · 모드 · 동해석 · ANSYS 연동 툴킷

정지 유체(물) 내부에 잠긴 대형 구조물, 얇은 관 다발, 나선형 코일, 원판/반구형 돔, 수중 평판의 **모드해석 및 글로벌-로컬 동해석**을 오프라인 Python(`numpy / scipy / matplotlib / sympy`, 외부 패키지 불필요)만으로 수행하고, **ANSYS (`mm, ton, s, N, MPa`) `MATRIX27`**으로 자동 연동하는 실무 엔지니어링 툴킷입니다.

## 가장 빠른 시작 방법 (통합 런처 & JSON 템플릿)

```bash
cd /Users/yonghwaheo/Documents/antigravity/fsi_ver0

# 1) 대화형 메뉴 실행 (옵션 외울 필요 없음!)
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py

# 2) JSON 설정 파일 원클릭 실행 (examples/ 폴더 4종 템플릿 제공)
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/01_2d_section_dxf.json
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/02_axi3d_vertical_dxf.json
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/03_helical_coil.json
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 scripts/fsi_run.py examples/04_plate_and_damping.json

# 3) 전체 자동 단위·물리 검증 테스트 실행 (38/38 PASS)
MPLCONFIGDIR=/tmp/matplotlib_fsi /opt/homebrew/bin/python3 -m unittest discover -s tests -p "test_*.py" -v
```

## 핵심 문서 안내
* **통합 실무 사용 설명서 (의사결정 플로우차트 · SpaceClaim DXF · ANSYS FAQ)**: [docs/03_user_manual_spaceclaim_ansys.md](docs/03_user_manual_spaceclaim_ansys.md)
* **기술 검토용 이론·수식 설명 자료 (무점프 유도 + 직관 해설 + 예시 2종)**: [docs/04_technical_review_note.md](docs/04_technical_review_note.md)
* **종합 실행 결과 리포트 (표 · 그래프)**: [report.md](report.md)
* **ANSYS 고급 연동 가이드 (`MATRIX27`/`MATRIX50`/`APDL Math`/열전도 상사/비정합 FSI)**: [docs/02_ansys_integration_guide.md](docs/02_ansys_integration_guide.md)
* **수중 FSI 기초 이론 & ASME Sec. III 가이드**: [docs/01_theory_and_asme_guide.md](docs/01_theory_and_asme_guide.md)
