# 오프라인 Windows 11 반입 및 실행 가이드 (`C:\PolyStrata_New`)

> **이 문서의 용도:**
> 1. **사용자(사람)**가 오프라인 Windows 11 PC에서 **1차 Inkling 2 Mini 테스트 → 2차 Qwen4-35B-A3B 추가**까지 그대로 따라 할 수 있는 실행 매뉴얼입니다.
> 2. **오프라인 PC의 로컬 AI (Gemma 4 26B / Continue 등)**가 이 문서를 읽고 오류 진단·경로 수정·설정을 정확히 도울 수 있도록 **실제 검증된 경로·플래그·금지사항**을 함께 정리했습니다.

---

## 0. 로컬 AI(Gemma 4 26B) 필독 — 절대 규칙 (환각 방지)

이 문서를 참고해 사용자를 도울 때 아래 6가지 사실을 **절대 어기지 마세요**:

1. **기존 `C:\PolyStrata` (Gemma 4) 폴더는 절대 수정·삭제하지 마세요.** 새 패키지는 `C:\PolyStrata_New`에 완전히 격리되어 있습니다.
2. **토크나이저 폴더(`tokenizer_inkling\`, `tokenizer_qwen4\`)를 Hugging Face 파일로 덮어쓰지 마세요.**
   - PolyStrata는 HF `tokenizer_config.json`이 아니라 `strata_tokenizer.py`가 GGUF 헤더에서 직접 추출한 5개 파일(`vocab.json`, `merges.txt`, `token_type.json`, `tokenizer.json`, `chat_template.jinja`)을 사용합니다.
   - 두 폴더 모두 맥북에서 추출 및 round-trip 검증을 100% 마쳤습니다.
3. **잘못된 CLI 플래그를 `strata-*.json`에 넣지 마세요.**
   - `strata-poly.exe`에서 KV 캐시 양자화 플래그는 `--kv int8`이 **아니라** `--kv q8_0` (또는 `--kv fp8`)입니다.
   - `--family inkling`, `--family qwen4`는 `setup.py`용 플래그이며 `strata-poly.exe`의 `"args"`에 넣으면 오류가 납니다(엔진이 GGUF 헤더에서 아키텍처를 자동 판별합니다).
   - `strata-poly.exe`는 런타임 `--lora`와 `logit_bias`를 **지원하지 않습니다.** (단, Qwen4의 한자 혼입 방지용 **`LPFchan Multilingual-Fix LoRA v2.0`**은 이미 `00001-of-00002.gguf`의 `output.weight`에 직접 병합되어 있으므로 별도 `--lora` 옵션이 필요 없습니다.)
   - Qwen4에서 64K~256K 초장문 컨텍스트가 필요할 때는 `--kv q8_0`을 빼고 `--basinkv`를 넣습니다.
4. **1차 반입 시 `models\qwen4\`가 없는 것은 정상입니다.**
   - 사용자는 Inkling(16.4 GiB)을 먼저 반입해 검증한 뒤 Qwen4(33.8 GiB)를 나중에 추가할 예정입니다.
   - `models\qwen4\`가 없어도 `Start_Inkling.bat`은 100% 정상 동작합니다.
5. **완전 오프라인 + 레지스트리 수정 불가 환경입니다.**
   - `pip install`이나 모델 다운로드 등 인터넷 접속 명령을 제안하지 마세요.
   - 파이썬 패키지 설치는 반드시 `C:\PolyStrata_New\extras\` 안의 로컬 `.whl` 파일(`--no-index --find-links=...`)만 사용합니다.
6. **타겟 하드웨어 스펙:**
   - Windows 11 x64 / Intel CPU / **NVIDIA RTX 3080 (VRAM 10GB, Ampere `sm_86`)** / **RAM 256GB**
   - Python 환경: Miniforge의 기존 `polystrata` 가상환경 (Python 3.11, `win_amd64`)
   - 공용 API 포트: `http://127.0.0.1:8080/v1` (Gemma 4 서버를 끄고 새 `.bat` 실행)

---

## 1. 패키지 구조 (반입 기준: `C:\PolyStrata_New`)

```text
C:\PolyStrata_New\
├── app\terminal\
│   ├── engine-poly\strata-poly.exe        # PolyStrata v0.2.20-poly.10 Win x64 (CUDA 13.0, sm_86 지원)
│   ├── serve\server.py                    # OpenAI / Anthropic 호환 API 서버
│   ├── strata-inkling.json                # Inkling 2 Mini 실행 설정 (32K, --kv q8_0, 고정밀)
│   └── strata-qwen4.json                  # Qwen4-35B-A3B 실행 설정 (32K, --kv q8_0, 내장 MTP)
├── models\
│   ├── inkling\                           # [1차 반입 - 16.4 GiB]
│   │   ├── Inkling-2-Mini-UD-Q4_K_XL.gguf
│   │   └── expert-profile-inkling-mini.txt
│   └── qwen4\                             # [2차 반입 - 34.2 GiB, 2개 GGUF 모두 필수]
│       ├── Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf  (본체 + 내장 MTP + 한자방지 LoRA v2.0 병합, 23.02 GiB)
│       ├── Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf  (PLE 테이블, 10.73 GiB)
│       └── backup_output_weight\                          (원본 output.weight 398 MiB 백업 + 1초 복원 .bat)
├── tokenizer_inkling\                     # GGUF 직접 추출 완료 (vocab 200,058 + chat_template.jinja)
├── tokenizer_qwen4\                       # GGUF 직접 추출 완료 (vocab 248,320 + chat_template.jinja)
├── Start_Inkling.bat                      # Inkling 원클릭 실행 (포트 8080, --offline)
├── Start_Qwen4.bat                        # Qwen4 원클릭 실행 (포트 8080, --offline)
├── extras\
│   ├── wheels\                            # python-pptx, openpyxl (win_amd64 cp311)
│   ├── wheels_polystrata\                 # PolyStrata v0.2.20-poly.10 Python 의존성 (15개 whl)
│   ├── wheels_cuda13\                     # nvidia-cublas 13.0.2.14, nvidia-cuda-runtime 13.0.96
│   ├── Install_Extras_Wheels.bat          # PPT/엑셀 패키지 1클릭 오프라인 설치
│   ├── Install_PolyStrata_Deps.bat        # PolyStrata 런타임 보강 1클릭 설치 (필요 시)
│   ├── Install_CUDA13_Wheels.bat          # CUDA 13 DLL 1클릭 설치 (필요 시)
│   └── vsix\
│       ├── saoudrizwan.claude-dev-4.1.28.vsix       # Cline 4.1.28
│       └── RooVeterinaryInc.roo-cline-3.54.0.vsix   # Roo Code 3.54.0
├── OFFLINE_SETUP_GUIDE.md                 # 이 설명서
└── README_OFFLINE.txt                     # 초간단 요약본
```

---

## 2. [1단계] Inkling 2 Mini 먼저 반입 및 실행하기 (약 17.1 GiB)

### 2-1. 폴더 복사
1. 반입 매체에서 **`models\qwen4\` 폴더만 제외하고** 나머지를 `C:\PolyStrata_New`로 복사합니다.
   - 필수 복사: `app\`, `models\inkling\`, `tokenizer_inkling\`, `tokenizer_qwen4\`, `extras\`, `Start_Inkling.bat`, `Start_Qwen4.bat`, `OFFLINE_SETUP_GUIDE.md`, `README_OFFLINE.txt`
2. 최종 경로가 정확히 `C:\PolyStrata_New\Start_Inkling.bat`인지 확인합니다.

### 2-2. 사전 환경 점검 (PowerShell에서 1회 확인 권장)
오프라인 PC에서 PowerShell을 열고 아래 명령으로 드라이버와 기존 `polystrata` 환경을 확인합니다.

```powershell
# 1) NVIDIA 드라이버 버전 확인 (CUDA 13 엔진은 580 이상 권장)
nvidia-smi

# 2) 포트 8080 점유 여부 확인 (결과가 나오면 기존 Gemma 4 창이 켜져 있는 것)
netstat -ano | findstr ":8080"
```

### 2-3. Inkling 2 Mini 실행
1. **기존 Gemma 4 실행 창(포트 8080)을 닫습니다.**
   *(이 설명서를 Gemma 4에게 먼저 물어볼 일이 있다면 질문 끝난 뒤 Gemma 4 창을 닫고 실행하세요.)*
2. `C:\PolyStrata_New\Start_Inkling.bat` 을 **더블클릭**합니다.
3. 콘솔 창에 아래 순서로 진행됩니다:
   - `polystrata` Miniforge 가상환경 자동 활성화
   - CUDA 13 DLL 경로(`nvidia\cu13\bin\x86_64`) 자동 탐색 및 `PATH` 추가
   - 모델(16.4 GiB)을 256GB RAM / 10GB VRAM에 로딩 (**최초 30~90초 소요**, 창을 닫지 말고 대기)
   - `http://127.0.0.1:8080` 준비 완료 메시지 출력

### 2-4. 정상 작동 확인 (테스트 명령)
새 PowerShell 창을 열고 아래 명령을 실행합니다.

```powershell
# 1) 서버 상태 확인
Invoke-RestMethod http://127.0.0.1:8080/health

# 2) 로드된 모델 목록 확인
Invoke-RestMethod http://127.0.0.1:8080/v1/models | ConvertTo-Json -Depth 5

# 3) 한국어 응답 테스트 (토크나이저 정상 여부 최종 확인)
$body = @{
    model = "inkling-2-mini-ud-q4_k_xl"
    messages = @(@{ role = "user"; content = "안녕하세요. ANSYS 해석 자동화 준비 완료 여부를 한 줄로 답해줘." })
    max_tokens = 128
} | ConvertTo-Json -Depth 5

Invoke-RestMethod -Uri "http://127.0.0.1:8080/v1/chat/completions" `
    -Method Post -ContentType "application/json; charset=utf-8" `
    -Body ([System.Text.Encoding]::UTF8.GetBytes($body)) | ConvertTo-Json -Depth 6
```

- 브라우저에서 `http://127.0.0.1:8080` 을 열면 실시간 **GPU/RAM 모니터 및 토큰 속도(tok/s)**를 볼 수 있습니다.
- **VS Code Continue / `ansys_ai.py`**: 기존 주소(`http://127.0.0.1:8080/v1`) 그대로 연결하면 됩니다. PolyStrata는 기본 설정에서 요청의 `model` 이름이 기존 Gemma 4 이름으로 들어와도 현재 떠 있는 모델로 자동 응답합니다.

---

## 3. [2단계] Inkling 확인 후 Qwen4-35B-A3B 추가하기 (34.2 GiB)

1. `models\qwen4\` 안의 **2개 GGUF 파일 모두**를 `C:\PolyStrata_New\models\qwen4\`로 복사합니다(백업 복원이 필요하면 `backup_output_weight\` 폴더도 함께 복사):
   - `Qwen4-35B-A3B-UD-Q4_K_XL-00001-of-00002.gguf` (23.02 GiB — 본체 + 내장 MTP + **LPFchan Multilingual-Fix LoRA v2.0 한자 혼입 방지 병합 완료**)
   - `Qwen4-35B-A3B-UD-Q4_K_XL-00002-of-00002.gguf` (10.73 GiB — PLE n-gram 테이블, **없으면 실행 불가**)
2. 실행 중인 Inkling(또는 Gemma 4) 서버 창을 닫아 포트 8080을 비웁니다.
3. `C:\PolyStrata_New\Start_Qwen4.bat` 을 **더블클릭**합니다.
   - `tokenizer_qwen4\`와 `strata-qwen4.json`은 이미 준비되어 있으므로 별도 설정 없이 바로 실행됩니다.
   - 최초 로딩은 34 GiB 매핑 때문에 1~2분 정도 걸릴 수 있습니다.
4. *(참고 — 원본 가중치 복원 방법)*
   - 한자 혼입 방지 LoRA 병합 전의 순정 Unsloth 가중치로 되돌리고 싶다면 `Start_Qwen4.bat` 창을 닫은 뒤 `C:\PolyStrata_New\models\qwen4\backup_output_weight\Restore_Qwen4_Original_Weight.bat` 을 실행하면 1초 만에 100% 비트 단위로 원복됩니다.

---

## 4. [선택] 오프라인 추가 패키지 & VS Code 에이전트 설치

### 4-1. PPT / 엑셀 자동화 패키지 (`python-pptx`, `openpyxl`)
- **간편 설치:** `C:\PolyStrata_New\extras\Install_Extras_Wheels.bat` 더블클릭
- **수동 설치** (`polystrata` 가상환경 활성화 후):
  ```cmd
  pip install --no-index --find-links="C:\PolyStrata_New\extras\wheels" python-pptx openpyxl
  ```
- **설치 확인:**
  ```cmd
  python -c "import pptx, openpyxl; print('OK:', pptx.__version__, openpyxl.__version__)"
  ```

### 4-2. VS Code 오프라인 에이전트 (Cline / Roo Code)
1. VS Code 실행 → 좌측 Extensions(`Ctrl+Shift+X`) → 우측 상단 `...` 클릭 → **Install from VSIX...**
2. 아래 파일 중 원하는 확장 선택:
   - `C:\PolyStrata_New\extras\vsix\saoudrizwan.claude-dev-4.1.28.vsix` (Cline 4.1.28)
   - `C:\PolyStrata_New\extras\vsix\RooVeterinaryInc.roo-cline-3.54.0.vsix` (Roo Code 3.54.0)
3. 확장 설정:
   - API Provider: **OpenAI Compatible**
   - Base URL: `http://127.0.0.1:8080/v1`
   - API Key: `polystrata-local` (임의 문자열)
   - Model ID: `inkling-2-mini-ud-q4_k_xl` 또는 `qwen4-35b-a3b-ud-q4_k_xl`

---

## 5. 오류 발생 시 진단 & 해결 가이드 (사람 + Gemma 4 공용)

문제가 생기면 먼저 아래 로그 파일의 마지막 50줄을 확인(또는 Gemma 4에게 붙여넣기)하세요:
- Inkling 로그: `C:\PolyStrata_New\app\terminal\strata-inkling.log`
- Qwen4 로그: `C:\PolyStrata_New\app\terminal\strata-qwen4.log`

```powershell
Get-Content C:\PolyStrata_New\app\terminal\strata-inkling.log -Tail 50
```

| 증상 / 에러 메시지 | 원인 | 즉시 해결 방법 |
| :--- | :--- | :--- |
| **`Port 8080 is already in use`** | 기존 Gemma 4 또는 다른 서버가 8080 포트 점유 중 | 기존 PolyStrata 콘솔 창을 닫고 다시 실행 |
| **`Could not find Miniforge/Conda (conda.bat)`** | Miniforge가 비표준 폴더에 설치됨 | PowerShell에서 `where.exe conda`로 경로 확인 후, `Start_*.bat`의 `for %%D in (...)` 목록에 해당 Miniforge 루트 폴더 1줄 추가 |
| **`Missing Python dependency` / `ModuleNotFoundError`** | 기존 `polystrata` 환경에 최신 PolyStrata 의존성 일부 누락 | `C:\PolyStrata_New\extras\Install_PolyStrata_Deps.bat` 1회 실행 |
| **`cublas64_13.dll` 또는 `cudart64_13.dll` 못 찾음 (`0xC0000135`)** | `polystrata` 환경에 CUDA 13 DLL 휠 미설치 | `C:\PolyStrata_New\extras\Install_CUDA13_Wheels.bat` 1회 실행 후 재시도 |
| **`CUDA driver version is insufficient`** | NVIDIA 드라이버가 580 미만 (CUDA 13 미지원) | `nvidia-smi`로 드라이버 버전 확인. 사내 IT를 통해 NVIDIA 드라이버 580+ 업데이트 필요 |
| **로딩 중 10GB VRAM OOM 발생** | 다른 앱(브라우저, ANSYS GUI 등)이 VRAM 점유 중 | 1) 다른 GPU 앱 종료, 또는<br>2) `strata-*.json`의 `"--max-context", "32768"`을 `"16384"`로 낮추기, 또는<br>3) Qwen4는 `"--kv", "q8_0"`을 지우고 `"--basinkv"`로 변경 (VRAM ~6.1 GiB 고정) |
| **Qwen4 실행 시 파일/텐서 누락 에러** | 2번 샤드(`00002-of-00002.gguf`, PLE 테이블) 미복사 | `C:\PolyStrata_New\models\qwen4\`에 `00001-of-00002.gguf`와 `00002-of-00002.gguf` **둘 다** 있는지 확인 |
| **Gemma 4로 다시 돌아가고 싶을 때** | 새 서버 창을 끄고 기존 실행 방식 그대로 사용 | `Start_Inkling.bat` / `Start_Qwen4.bat` 창을 닫고 기존 `C:\PolyStrata`의 Gemma 4 실행 파일 실행 (완전 격리되어 있어 원복 작업 불필요) |

---

## 6. (참고) Gemma 4에게 질문할 때 바로 붙여넣기용 컨텍스트

오프라인 PC에서 Gemma 4에게 트러블슈팅을 물어볼 때 이 파일(`C:\PolyStrata_New\OFFLINE_SETUP_GUIDE.md`)과 로그 파일 마지막 50줄을 함께 주면서 아래처럼 질문하면 가장 정확합니다:

```text
C:\PolyStrata_New\OFFLINE_SETUP_GUIDE.md 의 0번 규칙을 반드시 지켜서 답변해줘.
지금 Start_Inkling.bat (또는 Start_Qwen4.bat)을 실행했는데 아래 로그가 나왔어.
원인과 최소 수정 방법만 정확히 알려줘:
(여기에 콘솔 출력 또는 strata-*.log 마지막 50줄 붙여넣기)
```
