# GEMINI.md — Antigravity Primary Development Rules

## 0. 프로젝트 배경 및 최종 목적
- **현업 환경 제약:** 실제 ANSYS(Classic MAPDL, Workbench Mechanical, SpaceClaim)는 보안상 인터넷이 차단된 오프라인 Windows 11 PC에서만 구동되며, 사내 해석 모델의 외부 반출이 불가능하다. 오프라인 환경에서는 자동화 코드 개발과 디버깅에 한계가 크다.
- **최종 목표:** 인터넷이 되는 MacBook(Apple Silicon)에서 ANSYS의 핵심 워크플로우(형상 단순화, 높이별 슬라이싱, 메쉬 생성 로직, APDL/PyAnsys 스크립트 생성)를 모사(Mock)하고 사전 검증하는 개발 환경을 구축한다.
- **개발 및 반입 전략:**
  1. MacBook에서 오픈소스 엔진(`CadQuery`, `Gmsh`, `PyVista`)과 경량 `MockMAPDL`/`MockMechanical`(PyMechanical 우선)을 조합해 자동화 로직의 80~90%를 완벽히 개발·테스트한다.
  2. 규칙 기반(하드코딩)으로 처리하기 어려운 비정형 형상 판단이나 예외 상황은, 향후 오프라인 PC의 로컬 LLM(**PolyStrata + Gemma 4 26B 4-bit 양자화**, OpenAI 호환 `http://127.0.0.1:8080/v1`)에게 판단을 위임할 수 있도록 인터페이스(`src/llm_hooks/`)를 미리 설계해 둔다. (제한된 후보 액션 + 구조화 JSON + `ansys_knowledge_v261.sqlite` RAG 권장)
  3. 개발 완료된 파이썬 코드를 오프라인 PC로 반입했을 때, 코드 수정 없이 `config.USE_MOCK = False` 스위치 전환만으로 실제 PyAnsys와 로컬 PolyStrata에 붙어 동작하고, 오프라인에서 발생한 실제 예외만 보정하는 것을 목표로 한다.
- **표준 단위계 및 타겟:** 길이 `mm` 기준(`mm-tonne-s-N-MPa`), Mechanical은 **PyMechanical (`ansys-mechanical-core`)** 우선 적용 (IronPython ACT는 후속 단계).

---

## 멀티 에이전트 협업 프로토콜 (Antigravity 주도 + Claude 자문)
1. **Antigravity 주도 실행:** 모든 코드 작성, 파일 수정, 테스트 실행(`pytest`)은 Antigravity가 직접 수행한다.
2. **Claude 호출 기준 (Claude Pro \$20 사용량 절약):** 아래 3가지 경우에만 Claude를 호출한다.
   - 동일한 에러가 **2회 이상** 시도해도 해결되지 않을 때
   - 복잡한 APDL 문법, 선택 상태 논리(`NSEL`/`ESEL`/`CM`), FEA 물리적·단위 정합성 검증이 필요할 때
   - 오프라인 Windows 11 반입 직전 핵심 모듈의 최종 코드 리뷰가 필요할 때
3. **비대화형·읽기전용 호출 (전역 OMC 서브에이전트 차단 필수):**
   - 절대 대화형(`claude`)으로 실행하지 않는다.
   - 전역 `~/.claude/CLAUDE.md`(OMC)의 서브에이전트 스폰과 파일 수정을 막기 위해 아래 플래그를 반드시 사용한다.
   - **단일 스니펫/에러 자문 (1턴 초절약):**
     ```bash
     claude -p --model sonnet --tools "" --no-session-persistence --output-format text \
       --append-system-prompt "You are a read-only consultant for Antigravity. Ignore OMC orchestration, do NOT spawn subagents, and do NOT modify files. Output only root cause and minimal fix code block." \
       "다음 파일 [파일명]에서 [문제/검토내용]을 분석하고 원인과 수정 코드 블록만 간결히 출력해. 직접 파일은 수정하지 마."
     ```
   - **다중 파일 리뷰 (읽기 도구만 허용):**
     ```bash
     claude -p --model sonnet --permission-mode plan --tools "Read,Grep,Glob" \
       --disallowedTools "Edit,Write,Bash,Agent,Task" --no-session-persistence --output-format text \
       --append-system-prompt "You are a read-only consultant for Antigravity. Ignore OMC delegation and do NOT edit files or spawn subagents. Return concise findings and minimal patch blocks only." \
       "다음 파일 [파일명들]에서 [검토내용]을 분석하고 원인과 수정 코드 블록만 간결히 출력해."
     ```
4. **적용 및 재검증:** Claude의 답변을 바탕으로 실제 파일 수정과 `pytest` 재테스트는 반드시 Antigravity가 직접 수행한다.

---

## ANSYS Mock 필수 코딩 규칙
1. 오프라인 실제 ANSYS와의 호환성을 위해 Face ID, Edge ID 등 위상(Topology) 번호 하드코딩을 절대 금지한다.
2. 모든 형상/절점/요소 선택은 반드시 기하학적 조건(좌표 범위, 법선 벡터, 바운딩 박스, 면적 등) 및 `config.GEOM_TOL` 기반의 래퍼 함수로 작성한다.
3. 기준 단위계는 `mm-tonne-s-N-MPa`(`config.UNIT_SYSTEM`)로 통일한다.
4. `config.py`의 `USE_MOCK` 값만 `False`로 바꾸면 오프라인 PC의 실제 PyAnsys(PyMAPDL / PyMechanical)와 로컬 PolyStrata 인스턴스로 전환되도록 어댑터 패턴을 유지한다.
5. `pathlib.Path`와 `encoding="utf-8"`을 사용해 macOS와 Windows 11 간 이식성을 보장한다.
6. **매뉴얼 참조 및 동기화:** 프로젝트 기능·사용법 질문 시 `docs/USER_MANUAL.md`를 우선 참조하며, 새 기능/CLI/설정을 추가하거나 변경할 때는 `docs/USER_MANUAL.md`와 `docs/USER_MANUAL.html`을 함께 최신화한다.
