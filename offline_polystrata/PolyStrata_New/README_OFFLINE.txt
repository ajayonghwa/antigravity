====================================================================
  PolyStrata 오프라인 Windows 11 반입 패키지 (Qwen4-35B & Inkling 2 Mini)
  엔진: PolyStrata v0.2.20-poly.10 (strata-poly.exe, CUDA 13.0, sm_86 지원)
  ★ 상세 매뉴얼 (사람 + 오프라인 Gemma 4 공용): OFFLINE_SETUP_GUIDE.md
====================================================================

[1] 오프라인 PC 복사 방법 (기존 C:\PolyStrata 와 완전 격리)
--------------------------------------------------------------------
1. 이 폴더(PolyStrata_New) 전체를 오프라인 Windows 11 PC의 C 드라이브 루트에 복사합니다.
   최종 경로: C:\PolyStrata_New
   (주의: 폴더 이름이나 드라이브를 바꾸면 strata-*.json 및 Start_*.bat 경로 수정 필요)

2. 기존 C:\PolyStrata (Gemma 4 26B) 폴더는 건드리지 않습니다.


[2] 모델 실행 및 전환 방법 (포트 8080 공용 — Continue / ansys_ai.py 설정 수정 불필요)
--------------------------------------------------------------------
1. 기존 Gemma 4 서버 창이 켜져 있다면 먼저 닫아 포트 8080을 비워줍니다.
2. 원하는 모델의 실행 파일을 더블클릭합니다.
   - Qwen4-35B-A3B (UD-Q4_K_XL, 내장 MTP 활성):
       C:\PolyStrata_New\Start_Qwen4.bat
   - Inkling 2 Mini (UD-Q4_K_XL, 고품질 모드):
       C:\PolyStrata_New\Start_Inkling.bat

3. 최초 로딩은 모델(16~34 GiB)이 256GB RAM / 10GB VRAM에 매핑되는 동안 30~90초 소요됩니다.
4. 준비 완료 후 아래 주소로 기존과 동일하게 연결됩니다.
   - OpenAI 호환 API : http://127.0.0.1:8080/v1
   - 웹 모니터 UI    : http://127.0.0.1:8080
   (VS Code Continue / ansys_ai.py 는 주소 변경 없이 바로 사용 가능)


[3] 오프라인 추가 패키지 설치 (필요 시 1회 실행)
--------------------------------------------------------------------
1. PPT / 엑셀 자동화 패키지 (python-pptx, openpyxl — Win x64 Python 3.11)
   - 더블클릭: C:\PolyStrata_New\extras\Install_Extras_Wheels.bat
   - 또는 수동 명령(polystrata 환경 활성화 후):
     pip install --no-index --find-links="C:\PolyStrata_New\extras\wheels" python-pptx openpyxl

2. (실행 시 Python 모듈 누락 오류가 날 때만) PolyStrata 런타임 의존성 보강
   - 더블클릭: C:\PolyStrata_New\extras\Install_PolyStrata_Deps.bat

3. (실행 시 cublas64_13.dll 누락 오류가 날 때만) NVIDIA CUDA 13 DLL 설치
   - 더블클릭: C:\PolyStrata_New\extras\Install_CUDA13_Wheels.bat
   - 참고: RTX 3080 드라이버는 CUDA 13 지원 버전(580 이상)이 필요합니다.

4. VS Code 오프라인 에이전트 확장 설치 (선택)
   - VS Code 실행 -> Extensions(Ctrl+Shift+X) -> 우측 상단 "..." -> "Install from VSIX..."
   - C:\PolyStrata_New\extras\vsix\saoudrizwan.claude-dev-4.1.28.vsix (Cline)
   - C:\PolyStrata_New\extras\vsix\RooVeterinaryInc.roo-cline-3.54.0.vsix (Roo Code)
   - 설치 후 Provider: "OpenAI Compatible", Base URL: "http://127.0.0.1:8080/v1", API Key: 임의 문자열


[4] 포함된 파일 구성 및 검증 내역
--------------------------------------------------------------------
- app\terminal\engine-poly\strata-poly.exe   : PolyStrata v0.2.20-poly.10 Win x64 (CUDA 13)
- app\terminal\strata-qwen4.json             : Qwen4 설정 (--max-context 32768, --kv q8_0, MTP 내장)
- app\terminal\strata-inkling.json           : Inkling 설정 (--max-context 32768, --kv q8_0, 고정밀)
- models\qwen4\                              : Qwen4-35B-A3B-UD-Q4_K_XL (2-shard, 한자혼입 방지 LoRA v2.0 output.weight 병합 + 원본 백업/1초 복원 .bat 포함)
- models\inkling\                            : Inkling-2-Mini-UD-Q4_K_XL (SHA-256 검증 완료) + expert-profile
- tokenizer_qwen4\                           : GGUF 직접 추출 완료 (vocab 248,320 + chat_template.jinja)
- tokenizer_inkling\                         : GGUF 직접 추출 완료 (vocab 200,058 + chat_template.jinja)
- extras\wheels\                             : python-pptx, openpyxl (win_amd64 cp311 전용)
- extras\wheels_polystrata\                  : PolyStrata v0.2.20-poly.10 Python 의존성 (win_amd64 cp311)
- extras\wheels_cuda13\                      : nvidia-cublas 13.0.2.14, nvidia-cuda-runtime 13.0.96
- extras\vsix\                               : Cline 4.1.28, Roo Code 3.54.0


[5] 문제 해결 팁
--------------------------------------------------------------------
- "Port 8080 is already in use": 기존 Gemma 4 실행 창을 닫고 다시 실행하세요.
- Miniforge 경로를 못 찾는 경우: Start_Qwen4.bat / Start_Inkling.bat 을 메모장으로 열어
  conda.bat 탐색 목록에 설치된 Miniforge 경로를 1줄 추가하세요.
- 로그 확인:
  - Qwen4   : C:\PolyStrata_New\app\terminal\strata-qwen4.log
  - Inkling : C:\PolyStrata_New\app\terminal\strata-inkling.log
- Qwen4에서 64K~128K 이상 초장문 컨텍스트가 필요할 때:
  strata-qwen4.json의 "--kv", "q8_0" 대신 "--basinkv"를 넣으면 10GB VRAM에서도 OOM 없이 동작합니다.
====================================================================
