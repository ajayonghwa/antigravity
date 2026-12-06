# Markdown → HWPX · DOCX · PPTX 통합 오프라인 변환기 (`md_doc_converter`)

마크다운(`.md`) 문서에 포함된 **LaTeX 수식, 표(표 셀 내부 수식 포함), 그림(PNG/JPG/WebP), 코드 블록, 인용구/콜아웃, 목록**을 외부 클라우드나 Pandoc 바이너리 없이 **순수 Python 오프라인 환경**에서 **아래한글(`.hwpx`) · MS Word(`.docx`) · MS PowerPoint(`.pptx`)** 3종으로 직접 변환합니다.

| 출력 포맷 | 수식 처리 방식 | 특징 |
|---|---|---|
| **HWPX (`.hwpx`)** | 아래한글 **네이티브 수식 개체** (`<hp:equation>` + 한글 수식 스크립트) | 한글(Windows/Mac)·한컴 뷰어에서 더블클릭 편집 가능. `isEmbeded="1"` 이미지 매니페스트 및 표 셀 수식 100% 지원. `--hwpx-eq-mode image` 선택 가능 |
| **DOCX (`.docx`)** | MS Word **네이티브 OMML 수식** (`<m:oMath>` / `<m:oMathPara>`) | Word에서 수식 편집기로 직접 수정 가능. 표 셀·제목 내부 수식·그림 모두 지원 |
| **PPTX (`.pptx`)** | PowerPoint **네이티브 OMML 수식** (`<mc:AlternateContent>` + `<a14:m>`) | 16:9 와이드스크린, `##`/`---` 기준 자동 슬라이드 분할, 텍스트+그림 자동 2단 배치, 오버플로 자동 분할. `--pptx-eq-mode image` / `unicode` 지원 |

---

## 빠른 사용법 (macOS)

```bash
# 1) 단일 .md 파일 -> HWPX + DOCX + PPTX 한 번에 변환
./scripts/convert.sh ../crash_pad/USER_MANUAL.md -o ./examples/outputs

# 2) 원하는 포맷만 선택 변환
./scripts/convert.sh ../crash_pad/USER_MANUAL.md --to hwpx
./scripts/convert.sh ../crash_pad/USER_MANUAL.md --to hwpx,docx
./scripts/convert.sh ../crash_pad/USER_MANUAL.md --to pptx --pptx-eq-mode image

# 3) 폴더 내 모든 .md 파일 일괄 변환
./scripts/convert.sh ../eq_wave/knowledge --recursive --to all -o ./examples/outputs
```

## 오프라인 Windows 11 PC로 옮겨서 쓰는 방법

1. `md_doc_converter/` 폴더 전체를 복사합니다.
2. Python 3.10+ 환경에서 의존성을 설치합니다:
   ```powershell
   pip install -r requirements.txt
   ```
3. 변환할 `.md` 파일을 `scripts\convert.bat` 위에 **드래그 앤 드롭**하거나 터미널에서 실행합니다:
   ```powershell
   python -m md_doc_converter 문서.md --to all -o 출력폴더
   ```

## 테스트 실행

```bash
PYTHONPATH=. /opt/homebrew/bin/python3 -m unittest discover -s tests -v
```
