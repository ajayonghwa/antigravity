# Markdown / HTML → HWPX · DOCX · PPTX 통합 오프라인 변환기 (`md_doc_converter`)

마크다운(`.md`) 또는 **정적 HTML(`.html`, `.htm`)** 문서의 **LaTeX/KaTeX 수식, 표(셀 내부 수식·`<caption>` 포함), 그림(PNG/JPG/WebP 및 HTML 내장 base64 이미지), 코드 블록, 인용구/콜아웃, 목록**을 외부 클라우드나 Pandoc 없이 **순수 Python 오프라인 환경**에서 **아래한글(`.hwpx`) · MS Word(`.docx`) · MS PowerPoint(`.pptx`)** 로 변환합니다.

| 출력 포맷 | 수식 처리 방식 | 핵심 기능 |
|---|---|---|
| **HWPX (`.hwpx`)** | 아래한글 **네이티브 수식 개체** (`<hp:equation>`) | 6개 핵심 스타일 + 확장 가능한 `custom_styles` JSON, 한글 `F6` 정식 스타일 등록, 표/그림 레이블 위치 제어, **기준 `.hwpx` 양식 상속(`--template`)** |
| **DOCX (`.docx`)** | MS Word **네이티브 OMML 수식** (`<m:oMath>`) | Word 수식 편집기 직접 수정, 표 셀·제목 내부 수식, 이미지 자동 크기 조절 |
| **PPTX (`.pptx`)** | PowerPoint **네이티브 OMML 수식** (`<a14:m>`) | 16:9 와이드스크린, `##`/`---` 자동 슬라이드 분할, 텍스트+그림 자동 2단 배치 |

---

## 폴더 구조

평소 사용 시 직접 건드리는 파일은 **`style_profile.json`**(스타일 수정)과 **`scripts/`**(실행) 두 곳뿐입니다.

```text
md_doc_converter/
├── README.md                      # 사용 설명서 (현재 문서)
├── style_profile.json             # 한글 6개 스타일 + custom_styles 설정 (메모장으로 바로 수정)
├── requirements.txt               # 오프라인 Python 의존성 목록
├── scripts/
│   ├── run_gui.bat                # Windows 11 브라우저 GUI 더블클릭 실행기 (md_env 자동 탐지)
│   ├── run_gui.sh                 # macOS / Linux 브라우저 GUI 실행기
│   ├── convert.bat                # Windows 11 CLI / 드래그앤드롭 실행기 (md_env 자동 탐지)
│   └── convert.sh                 # macOS / Linux CLI 실행 스크립트
├── examples/
│   ├── sample_engineering_doc.md  # 수식·표·그림·주석 샘플 문서
│   └── figures/sdof_frf.png       # 샘플 그래프 이미지
├── md_doc_converter/              # 핵심 변환 엔진
│   ├── cli.py                     # CLI 진입점
│   ├── web_gui.py                 # 100% 오프라인 로컬 브라우저 GUI 서버
│   ├── ir.py                      # 공통 문서 중간 표현(IR)
│   ├── md_parser.py               # Markdown + LaTeX + 표/그림 캡션 + 스타일 태그 파서
│   ├── html_parser.py             # HTML(.html/.htm) + KaTeX/LaTeX + base64 이미지 파서
│   ├── style_profile.py           # 6개 스타일 · 번호 제목 분류 · custom_styles · 기준 .hwpx 추출기
│   ├── equations/                 # LaTeX 수식 엔진 (AST / 한글 eqedit / OMML / Unicode·PNG)
│   └── exporters/                 # 포맷별 변환기 (hwpx / docx / pptx)
└── tests/
    ├── test_all.py                # 수식 · 파서 · HWPX/DOCX/PPTX 통합 테스트
    ├── test_styles.py             # 스타일 프로필 · 기준 .hwpx 템플릿 상속 테스트
    ├── test_html.py               # HTML(.html/.htm) 변환 테스트
    └── test_web_gui.py            # 로컬 브라우저 GUI 백엔드 테스트
```

---

## 가장 쉬운 실행법: 오프라인 브라우저 GUI (Windows / macOS 공통)

명령어를 칠 필요 없이 브라우저 화면에서 파일을 끌어다 놓고 변환할 수 있습니다 (인터넷 연결 불필요, 추가 설치 0개):

- **Windows 11**: `scripts\run_gui.bat` **더블클릭** (Miniforge `md_env` 자동 탐지 후 브라우저 자동 오픈)
  ```powershell
  # 또는 터미널에서 직접 실행
  conda activate md_env
  python -m md_doc_converter.web_gui
  ```
- **macOS / Linux**:
  ```bash
  ./scripts/run_gui.sh
  ```

---

## 빠른 CLI 사용법

### macOS / Linux
```bash
# 1) HWPX + DOCX + PPTX 동시 변환
./scripts/convert.sh 문서.md -o ./output

# 2) 아래한글(.hwpx)만 스타일 프로필 적용해서 변환
./scripts/convert.sh 문서.md --to hwpx --style style_profile.json -o ./output

# 3) 폴더 내 모든 .md 파일 일괄 변환
./scripts/convert.sh ./문서폴더 --recursive --to hwpx --style style_profile.json -o ./output
```

### 오프라인 Windows 11 PC (PowerShell / CMD)
1. `md_doc_converter\` 폴더 전체를 복사하고 해당 폴더에서 터미널을 엽니다.
2. Python 3.10+ 환경에서 의존성을 설치합니다:
   ```powershell
   pip install -r requirements.txt
   ```
3. 아래 명령 중 원하는 방식으로 실행합니다 (`.md` 파일을 `scripts\convert.bat` 위로 드래그 앤 드롭해도 HWPX+DOCX+PPTX가 바로 생성됩니다):
   ```powershell
   # 1) 기본 변환 (HWPX + DOCX + PPTX 동시 생성)
   python -m md_doc_converter 문서.md -o output

   # 2) 아래한글(.hwpx)만 style_profile.json 적용해서 변환
   python -m md_doc_converter 문서.md --to hwpx --style style_profile.json -o output

   # 3) 참고 한글파일(.hwpx) 양식을 보고 바로 변환 (머리말/꼬리말/여백/스타일 자동 상속)
   python -m md_doc_converter 문서.md --to hwpx --template 회사양식.hwpx -o output

   # 4) 참고 한글파일에서 스타일 추출 → JSON 미세 수정 → 양식+수정 스타일 함께 적용
   python -m md_doc_converter --extract-style 회사양식.hwpx -o 회사스타일.json
   python -m md_doc_converter 문서.md --to hwpx --template 회사양식.hwpx --style 회사스타일.json -o output

   # 5) HTML 파일도 동일한 명령으로 바로 변환 (.html / .htm 자동 인식)
   python -m md_doc_converter 보고서.html --to hwpx --template 회사양식.hwpx -o output

   # 6) 폴더 내 모든 .md / .html 파일 일괄 변환
   python -m md_doc_converter .\문서폴더 --recursive --to hwpx --template 회사양식.hwpx -o output
   ```
   *(CMD나 PowerShell에서 `python -m md_doc_converter` 대신 `.\scripts\convert.bat ...` 를 써도 동일하게 동작합니다.)*

---

## HWPX 스타일 커스터마이징 (1단계: `style_profile.json`)

[style_profile.json](style_profile.json)을 메모장이나 에디터로 열어 글꼴, 크기, 색상, 정렬, 줄간격, 용지 여백, 표/그림 레이블 위치를 바로 수정할 수 있습니다.

### 새 스타일 파일 생성 (내장 프리셋 2종)
```bash
# macOS / Linux
./scripts/convert.sh --init-style my_style.json --preset tech_report
./scripts/convert.sh --init-style my_style.json --preset official_kr
```
```powershell
# Windows (PowerShell / CMD)
python -m md_doc_converter --init-style my_style.json --preset tech_report
python -m md_doc_converter --init-style my_style.json --preset official_kr
```
- `tech_report`: `맑은 고딕` 기반, 기본 표(배경 없음·검정 선·검정 글씨), `표 1.` / `그림 1.`
- `official_kr`: `휴먼명조` + `함초롬바탕` 기반, `<표 1>` / `[그림 1]`

### 주요 설정 요약
- **제목 자동 분류 (`heading_rules.mode = "number_first"`)**:
  - 숫자 1개 (`1. 개요`, `1) 개요`, `제1장`) → **`제목1`**
  - 숫자 2개 (`1.1 배경`, `1-1 배경`) → **`제목2`**
  - 숫자 3개 이상 (`1.1.1 상세`, `1-1-1 상세`) → **`제목3`**
  - 번호 없는 제목(`# 제목`, `## 목차`) → 마크다운 `#` 개수로 자동 폴백
- **표 색상 (`styles.table`)**:
  - `"header_bg"` (헤더 배경, 채우기 없음은 `"none"`), `"header_color"` (헤더 글자색), `"body_color"` (본문 글자색), `"stripe_bg"` (짝수 행 줄무늬, 없음은 `"none"`), `"border_color"` (테두리 선 색)
- **표 · 그림 레이블 위치**:
  - `styles.table.caption_position`: `"top"` (기본) / `"bottom"` / `"none"`
  - `styles.figure.caption_position`: `"bottom"` (기본) / `"top"` / `"none"`
  - 표 바로 위/아래의 `표 1. ...` / `Table 1:` 줄을 자동 인식하며, `caption_auto_number: true`일 때 중복 번호(`표 1. 표 1.`)를 자동 방지합니다.
- **코드 수정 없이 새 스타일 추가 (`custom_styles`)**:
  - `number_depth` (예: `4` → `1.1.1.1`), `heading_level`, `prefix` (예: `["※", "주)"]`), `regex`, 또는 문단 위 주석 `<!-- style: 스타일명 -->` 으로 매칭되며, 추가한 스타일은 모두 한글 `F6` 정식 스타일에 자동 등록됩니다.

---

## 기준 한글파일 양식 상속 (2단계: `--template` & `--extract-style`)

기존 회사/기관의 `.hwpx` 양식 파일이 있으면 **용지 여백, 머리말·꼬리말, 쪽번호, 로고, 글꼴, 표 색상, 제목1~3·본문 스타일**을 그대로 물려받아 마크다운을 변환할 수 있습니다.

**Windows (PowerShell / CMD)**
```powershell
# 방법 A) 참고 .hwpx 양식을 보고 바로 변환 (스타일·여백·머리말/꼬리말/쪽번호 자동 상속)
python -m md_doc_converter 문서.md --to hwpx --template 회사양식.hwpx -o output

# 방법 B) 참고 .hwpx에서 스타일만 JSON으로 추출 → 메모장에서 미세 수정 후 함께 적용
python -m md_doc_converter --extract-style 회사양식.hwpx -o 회사스타일.json
python -m md_doc_converter 문서.md --to hwpx --template 회사양식.hwpx --style 회사스타일.json -o output
```

**macOS / Linux**
```bash
# 방법 A) 참고 .hwpx 양식을 보고 바로 변환
./scripts/convert.sh 문서.md --to hwpx --template 회사양식.hwpx -o ./output

# 방법 B) 참고 .hwpx에서 스타일만 JSON으로 추출 → 미세 수정 후 함께 적용
./scripts/convert.sh --extract-style 회사양식.hwpx -o 회사스타일.json
./scripts/convert.sh 문서.md --to hwpx --template 회사양식.hwpx --style 회사스타일.json -o ./output
```

---

## CLI 옵션 한눈에 보기

| 옵션 | 설명 |
|---|---|
| `--to all\|hwpx,docx,pptx` | 출력 포맷 선택 (기본: `all`) |
| `-o / --output-dir` | 출력 폴더 지정 (기본: 입력 파일 폴더 아래 `converted_docs/`) |
| `-r / --recursive` | 디렉터리 입력 시 하위 폴더 `.md`까지 재귀 변환 |
| `--style <file.json>` | 커스텀 JSON 스타일 프로필 적용 |
| `--preset tech_report\|official_kr` | 내장 프리셋 선택 (기본: `tech_report`) |
| `--init-style <file.json>` | 편집용 기본 JSON 스타일 프로필 생성 후 종료 |
| `--template <ref.hwpx>` | 기준 `.hwpx` 양식(여백·머리말/꼬리말·쪽번호·스타일) 상속 |
| `--extract-style <ref.hwpx>` | 기준 `.hwpx`에서 스타일 JSON 추출 후 종료 |
| `--hwpx-eq-mode native\|image` | HWPX 수식 모드 (기본: `native` 편집 가능 수식) |
| `--pptx-eq-mode omml\|image\|unicode` | PPTX 수식 모드 (기본: `omml`) |
| `--slide-split-level 1\|2\|3` | PPTX 슬라이드 분할 기준 제목 레벨 (기본: `2`) |

## 테스트 실행

```powershell
# Windows (PowerShell / CMD, md_doc_converter 폴더 안에서 실행)
python -m unittest discover -s tests -v
```
```bash
# macOS / Linux
PYTHONPATH=. /opt/homebrew/bin/python3 -m unittest discover -s tests -v
```
