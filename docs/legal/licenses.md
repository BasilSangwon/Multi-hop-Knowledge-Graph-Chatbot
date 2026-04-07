# 라이브러리 의존성 및 라이선스

상용화 시 라이선스 호환성 검토를 위한 문서입니다.

## 라이선스 유형 요약

| 라이선스 | 상용 사용 | 소스 공개 의무 | 비고 |
|---------|:--------:|:------------:|------|
| **MIT** | O | X | 제한 없음 |
| **BSD-3-Clause** | O | X | 제한 없음 |
| **Apache-2.0** | O | X | 특허 조항 포함 (보호적) |
| **LGPL-3.0** | O | **조건부** | 라이브러리 수정 시 해당 수정분만 공개 |

---

## 직접 의존성 (requirements.txt)

| 패키지 | 버전 | 라이선스 | 상용 가능 | 주의사항 |
|--------|------|---------|:--------:|---------|
| **openai** | 1.109.1 | Apache-2.0 | O | OpenRouter API 클라이언트로 사용 |
| **google-genai** | 1.54.0 | Apache-2.0 | O | Google Gemini 직접 호출용 |
| **chromadb** | 1.3.5 | Apache-2.0 | O | 벡터 DB (로컬 실행) |
| **rank-bm25** | 0.2.2 | Apache-2.0 | O | |
| **rouge-score** | 0.1.2 | Apache-2.0 | O | 벤치마크 전용 (운영 불포함 가능) |
| **numpy** | 2.4.1 | BSD-3-Clause | O | |
| **kiwipiepy** | 0.22.2 | **LGPL-3.0** | **조건부** | **아래 상세 참조** |
| **python-dotenv** | 1.2.1 | BSD-3-Clause | O | |
| **tiktoken** | 0.12.0 | MIT | O | |
| **tabulate** | 0.9.0 | MIT | O | |

## 간접 의존성 (주요)

| 패키지 | 라이선스 | 용도 | 상용 가능 |
|--------|---------|------|:--------:|
| **fastapi** | MIT | 웹 서버 프레임워크 | O |
| **uvicorn** | BSD-3-Clause | ASGI 서버 | O |
| **jinja2** | BSD-3-Clause | HTML 템플릿 | O |
| **sentence-transformers** | Apache-2.0 | 임베딩 모델 로드 | O |
| **pydantic** | MIT | 데이터 검증 | O |
| **httpx** | BSD-3-Clause | HTTP 클라이언트 | O |
| **onnxruntime** | MIT | ChromaDB 내부 임베딩 | O |
| **nltk** | Apache-2.0 | rouge-score 의존 | O |
| **tokenizers** | Apache-2.0 | HuggingFace 토크나이저 | O |

## 임베딩 모델

| 모델 | 라이선스 | 상용 가능 | 비고 |
|------|---------|:--------:|------|
| **intfloat/multilingual-e5-large** | MIT | O | HuggingFace 로컬 실행 |

## 외부 API 서비스

| 서비스 | 용도 | 라이선스 유형 | 비고 |
|--------|------|-------------|------|
| **OpenRouter** | LLM 호출 (GPT, Claude 등) | 상용 API | 사용량 기반 과금, 이용약관 준수 필요 |
| **Google AI** | Gemini 직접 호출 | 상용 API | Google AI ToS 준수 필요 |

---

## 주의 필요: kiwipiepy (LGPL-3.0)

### LGPL-3.0이란?

- 라이브러리를 **수정하지 않고** `import`로 사용하는 것은 **상용 가능** (소스 공개 의무 없음)
- 라이브러리 **소스를 수정**하면 해당 수정분만 공개 의무 발생
- 자체 소스 코드 공개 의무는 **없음** (GPL과 다름)

### 현재 사용 방식

```python
# src/search/keyword_search.py, src/ingestion/mechanical_extractor.py
from kiwipiepy import Kiwi
kiwi = Kiwi()
tokens = kiwi.tokenize(text)  # 수정 없이 API 호출만
```

### 판단

| 조건 | 현재 상태 | 의무 |
|------|----------|------|
| kiwipiepy 소스 수정 | **수정 없음** (import만) | 공개 의무 없음 |
| 동적 링크 (pip install) | **동적** | LGPL 조건 충족 |
| 라이브러리 재배포 | pip으로 설치 안내 | 별도 재배포 아님 |

**결론**: 현재 사용 방식으로는 **상용 사용에 문제 없음**. kiwipiepy 소스를 직접 수정하지 않는 한 소스 공개 의무 없음.

### 대안 (필요 시)

kiwipiepy 대체가 필요한 경우:

| 대안 | 라이선스 | 한국어 품질 | 비고 |
|------|---------|:---------:|------|
| **konlpy (Okt)** | GPL-3.0 | 중 | GPL이므로 오히려 제약 더 큼 |
| **mecab-python3** | BSD/LGPL | 상 | MeCab 엔진은 BSD, 사전은 별도 |
| **Kiwi C++ 직접 빌드** | LGPL-3.0 | 상 | 동일 라이선스 |

→ kiwipiepy가 한국어 품질 대비 라이선스 조건이 가장 유리함.

---

## 상용화 체크리스트

- [ ] kiwipiepy: 소스 수정 없이 사용 (LGPL 조건 충족 확인)
- [ ] OpenRouter/Google AI: 이용약관 검토 및 상용 플랜 확인
- [ ] intfloat/multilingual-e5-large: MIT 라이선스 고지 포함
- [ ] 오픈소스 라이선스 고지문 작성 (Apache/MIT/BSD 고지 의무)
- [ ] `.env`에 API 키 하드코딩 방지 확인

---

*마지막 업데이트: 2026-02-09*
*버전 기준: requirements.txt + pip 설치 환경*
