# RAGAS + Qwen3 모델 호환성 이슈

> **상태**: Open
> **발견일**: 2026-03-24
> **영향 범위**: `scripts/eval_ragas.py` — RAGAS 평가 파이프라인
> **관련 설정**: `config/settings.py` MODEL_CONFIGS 내 Qwen3 계열

---

## 증상

`qwen3-vl-32b-dgx`를 RAGAS 평가용 LLM(`--eval-model`)으로 사용 시 메트릭 계산 실패.
JSON 파싱 에러 또는 비정상 스코어가 발생한다.

---

## 원인 분석

### 1. `<think>` 토큰 — 가장 큰 원인

Qwen3 계열 모델은 **Thinking Mode가 기본 활성화**되어 있어, 응답 시 `<think>...</think>` 블록을 선행 출력한다.

```
# Qwen3 실제 응답 예시
<think>이 문장이 컨텍스트에서 뒷받침되는지 확인해보자...</think>
{"statement": "...", "verdict": 1}
```

RAGAS는 내부적으로 LLM 응답 전체를 **JSON으로 직접 파싱**하므로, `<think>` 태그가 포함되면 파싱 실패한다.

- `faithfulness`: 문장별 verdict를 JSON으로 요구
- `answer_relevancy`: 질문 생성 결과를 구조화된 형태로 요구
- `context_precision`: 관련성 판단을 structured output으로 요구

**모든 RAGAS 메트릭이 structured output에 의존**하므로 thinking 토큰이 있으면 전부 실패한다.

### 2. VL(Vision-Language) 모델의 Chat Template 차이

`qwen3-vl-32b`는 멀티모달(이미지+텍스트) 모델이라 chat template이 텍스트 전용 모델과 다르다.

- vLLM이 적용하는 VL용 템플릿과 LangChain `ChatOpenAI`가 기대하는 텍스트 전용 형식이 불일치
- 이미지 토큰 관련 special token 처리가 텍스트 전용 요청에서 예기치 않은 동작 유발 가능

### 3. NVFP4 양자화로 인한 Instruction Following 저하

DGX 배포 모델이 `Qwen3-VL-32B-Instruct-NVFP4` (FP4 양자화):

- FP4는 가장 공격적인 양자화 수준
- 양자화가 심할수록 structured output 정확도가 떨어짐
- JSON 형식을 완벽하게 지키지 못할 확률이 증가

### 4. vLLM 엔드포인트의 JSON Mode 제한

OpenRouter 경유 시 `response_format: {"type": "json_object"}` 등을 지원하지만, 로컬 vLLM은 모델/설정에 따라 JSON mode 지원이 불완전할 수 있다.

- RAGAS 내부에서 `ChatOpenAI`를 통해 호출할 때 JSON mode 강제가 안 될 수 있음

---

## Qwen3 계열 모델별 호환성

| 모델 | 경로 | RAGAS 호환 | 사유 |
|------|------|:----------:|------|
| `qwen3-32b` | OpenRouter | **가능성 높음** | OpenRouter가 thinking 토큰 strip, JSON mode 지원 |
| `qwen3-vl-32b-dgx` | vLLM 직접 | **불가** | think 토큰 + VL 템플릿 + FP4 양자화 |
| `qwen3.5-27b-local` | vLLM 직접 | **불가 가능성 높음** | think 토큰 문제 동일 |

**핵심**: OpenRouter 경유 모델은 OpenRouter가 응답을 정규화해주므로 상대적으로 양호하나, vLLM 직접 연결 Qwen3 모델은 전부 위험하다.

---

## 해결 방안

### 방안 1: eval 모델을 GPT-4o-mini로 유지 (권장)

```bash
python -m scripts.eval_ragas --model qwen3-vl-32b-dgx --eval-model openai/gpt-4o-mini
```

- 답변 생성(`--model`)은 Qwen3-VL 사용, 평가(`--eval-model`)는 GPT-4o-mini
- RAGAS 평가 비용은 소량 (QA 20개 기준 ~$0.01 이하)
- 가장 간단하고 안정적

### 방안 2: vLLM 실행 시 Thinking 비활성화

```bash
# vLLM 서버 실행 옵션에 추가
--override-generation-config '{"do_sample": false}'
# 또는 chat template에서 thinking 제거
```

- vLLM 서버 재시작 필요
- 답변 생성 품질에도 영향을 줄 수 있음

### 방안 3: Wrapper LLM 클래스로 `<think>` 태그 strip

```python
# eval_ragas.py에 추가
class ThinkingStripLLM(ChatOpenAI):
    def _generate(self, messages, stop=None, **kwargs):
        result = super()._generate(messages, stop=stop, **kwargs)
        for gen in result.generations:
            # <think>...</think> 태그 제거
            import re
            gen.text = re.sub(r"<think>.*?</think>", "", gen.text, flags=re.DOTALL).strip()
        return result
```

- RAGAS에 전달하는 eval LLM만 래핑
- thinking 토큰 문제만 해결, VL 템플릿/양자화 문제는 별도

### 방안 4: Qwen3 프롬프트에 `/no_think` 주입

Qwen3는 프롬프트에 `/no_think`를 넣으면 thinking을 비활성화할 수 있다. 단, RAGAS 내부 프롬프트에 주입하려면 커스텀 LLM wrapper가 필요하므로 방안 3과 병행해야 한다.

---

## 결론

| 용도 | 권장 모델 | 비고 |
|------|----------|------|
| **RAGAS 평가용 LLM** | `openai/gpt-4o-mini` | 저비용, 완벽한 structured output |
| **답변 생성 LLM** | 제한 없음 (Qwen3 포함) | RAGAS가 답변 텍스트만 받으므로 무관 |

RAGAS 평가용 LLM은 **structured output 정확도가 핵심**이므로 GPT 계열 또는 Claude 계열이 가장 적합하다. Qwen3 계열은 답변 생성용으로는 문제없지만, 평가용 judge LLM으로는 부적합하다.
