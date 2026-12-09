# Markdown → HWPX · DOCX · PPTX 통합 오프라인 변환기 (`md_doc_converter`)

마크다운(`.md`) 문서에 포함된 **LaTeX 수식, 표(표 셀 내부 수식 포함), 그림(PNG/JPG/WebP), 코드 블록, 인용구/콜아웃, 목록**을 외부 클라우드나 Pandoc 바이너리 없이 **순수 Python 오프라인 환경**에서 **아래한글(`.hwpx`) · MS Word(`.docx`) · MS PowerPoint(`.pptx`)** 3종으로 직접 변환합니다.

| 출력 포맷 | 수식 처리 방식 | 특징 |
|---|---|---|
| **HWPX (`.hwpx`)** | 아래한글 **네이티브 수식 개체** (`<hp:equation>` + 한글 수식 스크립트) | **6개 핵심 스타일(`제목1`·`제목2`·`제목3`·`본문`·`표`·`그림`) + 확장 가능한 `custom_styles`** JSON 설정 지원, 한글 `F6` 정식 스타일 등록, 표/그림 레이블 위치·자동번호 제어 |
| **DOCX (`.docx`)** | MS Word **네이티브 OMML 수식** (`<m:oMath>` / `<m:oMathPara>`) | Word에서 수식 편집기로 직접 수정 가능. 표 셀·제목 내부 수식·그림 모두 지원 |
| **PPTX (`.pptx`)** | PowerPoint **네이티브 OMML 수식** (`<mc:AlternateContent>` + `<a14:m>`) | 16:9 와이드스크린, `##`/`---` 기준 자동 슬라이드 분할, 텍스트+그림 자동 2단 배치, 오버플로 자동 분할 |

---

## HWPX 스타일 커스터마이징 (1단계: `style_profile.json`)

기본 제공되는 [style_profile.json](style_profile.json)을 메모장이나 에디터로 열어서 글꼴, 크기, 색상, 정렬, 줄간격, 문단 간격, 용지 여백, 표/그림 레이블 위치를 자유롭게 수정할 수 있습니다.

### 1) 새 스타일 설정 파일 생성
```bash
# 모던 기술보고서 프리셋 (맑은 고딕)
./scripts/convert.sh --init-style my_style.json --preset tech_report

# 한국 보고서/공문서 프리셋 (휴먼명조 + 함초롬바탕)
./scripts/convert.sh --init-style my_style.json --preset official_kr
```

### 2) 스타일 적용해서 HWPX 변환
```bash
./scripts/convert.sh input.md --to hwpx --style my_style.json -o ./output
```

### 3) 제목 자동 분류 규칙 (`heading_rules.mode = "number_first"`)
- **숫자 1개** (`1. 개요`, `1) 개요`, `제1장 서론`) → **`제목1`**
- **숫자 2개** (`1.1 배경`, `1-1 배경`) → **`제목2`**
- **숫자 3개 이상** (`1.1.1 상세`, `1-1-1 상세`) → **`제목3`**
- 번호가 없는 제목(`# 보고서 제목`, `## 목차`) → 마크다운 `#` 개수(`#`→`제목1`, `##`→`제목2`, `###+`→`제목3`)로 자동 폴백

### 4) 표 · 그림 레이블(캡션) 위치 지정
- `styles.table.caption_position`: `"top"` (기본, 표 위) / `"bottom"` (표 아래) / `"none"` (생략)
- `styles.figure.caption_position`: `"bottom"` (기본, 그림 아래) / `"top"` (그림 위) / `"none"` (생략)
- 표 바로 위/아래에 `표 1. ...` 또는 `Table 1: ...` 줄이 있으면 자동으로 캡션으로 인식해 중복 번호 없이 지정 위치에 배치합니다.

### 5) 코드 수정 없이 새 스타일 추가 (`custom_styles`)
`style_profile.json`의 `custom_styles`에 블록을 추가하면 **자동으로 한글 `F6` 스타일에 등록**되며 4가지 방식으로 적용됩니다:
- `number_depth`: 숫자 깊이 (예: `4` → `1.1.1.1`을 `제목4`로 자동 적용)
- `heading_level`: 마크다운 `#` 레벨
- `prefix`: 특정 문자로 시작하는 문단 (예: `["※", "주)"]`)
- `regex`: 정규식 패턴 (예: `"^(부록|Appendix)\\s+"`)
- 마크다운 주석 태그: 문단 바로 위에 `<!-- style: 스타일명 -->` 작성

---

## 기준 한글파일 양식 상속 (2단계: `--template` & `--extract-style`)

기존에 쓰시던 **회사/기관 `.hwpx` 양식 파일**이 있다면 그 양식의 **용지 여백, 머리말·꼬리말, 쪽번호, 글꼴, 표 색상, 제목1~3·본문 스타일**을 그대로 물려받아 마크다운을 변환할 수 있습니다.

```bash
# 방법 A) 기준 .hwpx 양식을 그대로 상속해서 바로 변환 (머리말/꼬리말/여백/스타일 자동 유지)
./scripts/convert.sh input.md --to hwpx --template 회사양식.hwpx -o ./output

# 방법 B) 기준 .hwpx에서 스타일 설정만 JSON으로 추출해 미세 조정 후 적용
./scripts/convert.sh --extract-style 회사양식.hwpx -o 회사스타일.json
# (회사스타일.json을 메모장으로 편집한 뒤)
./scripts/convert.sh input.md --to hwpx --template 회사양식.hwpx --style 회사스타일.json -o ./output
```

---

## 빠른 사용법 (macOS / 오프라인 Windows 11)

```bash
# macOS: HWPX + DOCX + PPTX 동시 변환
./scripts/convert.sh ../crash_pad/USER_MANUAL.md --style style_profile.json -o ./examples/outputs

# 폴더 내 모든 .md 파일 일괄 변환
./scripts/convert.sh ../eq_wave/knowledge --recursive --to hwpx --style style_profile.json -o ./examples/outputs
```

Windows 11 오프라인 PC에서는 `md_doc_converter/` 폴더 복사 후:
```powershell
pip install -r requirements.txt
python -m md_doc_converter 문서.md --to hwpx --style style_profile.json -o 출력폴더
```

## 테스트 실행

```bash
PYTHONPATH=. /opt/homebrew/bin/python3 -m unittest discover -s tests -v
```
