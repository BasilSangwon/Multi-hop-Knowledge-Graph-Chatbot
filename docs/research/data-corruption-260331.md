# 데이터 파일 손상 사고 분석 및 복구 계획

**일시**: 2026-03-31
**심각도**: Critical — 챗봇 서비스 장애 (답변 생성 실패)

---

## 1. 증상

챗봇 서버 실행 후 질문 시 `JSONDecodeError` 발생:
```
json.decoder.JSONDecodeError: Expecting value: line 1 column 1 (char 0)
```
- 위치: `answer_generator.py` → `_expand_with_sliding_window()` → `load_mechanical_metadata()`
- 원인: `data/metadata/mechanical.json`이 360KB 크기이지만 **내용 전체가 null 바이트(0x00)**

---

## 2. 손상 파일 전수 조사 결과

### 완전 손상 (null 바이트 — 복구 불가)
| 파일 | 크기 | 용도 |
|------|------|------|
| `data/metadata/mechanical.json` | 360KB | **슬라이딩 윈도우 메타데이터 (서비스 필수)** |
| `data/benchmark_results/quality_20260325_152948.json` | 44KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260325_162452.json` | 42KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260326_113619.json` | 42KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260326_122023.json` | 42KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260326_134722.json` | 7KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260326_140151.json` | 7KB | 벤치마크 결과 |
| `data/benchmark_results/quality_20260326_145601.json` | 31KB | 벤치마크 결과 |

### 구조 손상 (잘못된 바이너리 데이터)
| 파일 | 원인 추정 |
|------|----------|
| `data/benchmark_results/benchmark_20260206_093314.json` | Python pickle/바이너리가 .json으로 저장됨 |
| `data/benchmark_results/benchmark_20260206_094840.json` | 동일 |
| `data/benchmark_results/quality_20260326_164558.json` | 압축 데이터가 .json으로 저장됨 |

### 이전 백업도 손상
| 파일 | 크기 | 상태 |
|------|------|------|
| `backup/neo4j_data.tar.gz` | **0 bytes** | Docker volume을 컨테이너 없이 압축 시도 |
| `backup/neo4j_logs.tar.gz` | **0 bytes** | 동일 |
| `backup/pg_data.tar.gz` | 8.4MB | PostgreSQL (현재 미사용, 이전 구조) |

---

## 3. 근본 원인 분석

### 원인 1: Null 바이트 손상 패턴
8개 파일이 동일한 패턴(파일 크기 유지, 내용 전체 0x00)으로 손상됨.
가능한 원인:
- **디스크/파일시스템 손상**: NTFS 저널링 실패, 비정상 종료 시 write 미완료
- **프로세스 충돌 중 파일 쓰기**: `json.dumps()` → `write_text()` 사이에 프로세스 kill
- **Git LFS 또는 sparse checkout 문제**: Git 재구성(b5a4156) 과정에서 바이너리 처리 오류

### 원인 2: 코드의 안전장치 부재
`metadata_store.py:48`에서 파일 존재 여부만 확인하고 **내용 유효성을 검증하지 않음**:
```python
def load_mechanical_metadata():
    path = METADATA_DIR / "mechanical.json"
    if path.exists():  # ← 존재만 확인, 내용 검증 없음
        return json.loads(path.read_text(encoding="utf-8"))  # ← 깨지면 즉시 크래시
    return {}
```

### 원인 3: Atomic Write 미사용
현재 저장 방식:
```python
path.write_text(json.dumps(data, ...), encoding="utf-8")
```
이 방식은 쓰기 도중 프로세스가 죽으면 **파일이 0바이트 또는 부분 기록** 상태가 됨.

---

## 4. 복구 계획

### 즉시 복구 (서비스 정상화)

```bash
# 1. 손상된 파일 삭제
rm data/metadata/mechanical.json

# 2. 인제스트 재실행 (mechanical.json 재생성)
python -m scripts.ingest

# 3. Neo4j 트리플 로드
curl -X POST http://localhost:8090/api/admin/load-neo4j

# 4. 손상된 벤치마크 결과 삭제 (재실행으로 재생성 가능)
rm data/benchmark_results/quality_20260325_*.json
rm data/benchmark_results/quality_20260326_*.json
rm data/benchmark_results/benchmark_20260206_*.json
```

### 재발 방지 (코드 수정)

#### 4-1. Atomic Write 도입
```python
import tempfile, os

def _atomic_write(path: Path, data: str):
    """임시 파일에 쓴 후 rename — 중간 상태 불가"""
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.replace(tmp, path)  # atomic on same filesystem
    except:
        os.unlink(tmp)
        raise
```

#### 4-2. Load 시 유효성 검증 + 자동 복구
```python
def load_mechanical_metadata() -> dict[str, dict]:
    path = METADATA_DIR / "mechanical.json"
    if path.exists():
        raw = path.read_bytes()
        if raw[:1] != b'{':  # null 바이트 또는 비정상 데이터 감지
            logger.warning(f"mechanical.json 손상 감지, 빈 dict 반환")
            return {}
        return json.loads(raw.decode("utf-8"))
    return {}
```

#### 4-3. 서버 시작 시 Health Check
```python
# server.py startup에 추가
@app.on_event("startup")
async def validate_data_integrity():
    """핵심 데이터 파일 무결성 검증"""
    critical_files = [METADATA_DIR / "mechanical.json"]
    for f in critical_files:
        if f.exists():
            raw = f.read_bytes()
            if raw[:1] != b'{':
                logger.error(f"CORRUPTED: {f} — 재인제스트 필요")
```

---

## 5. 정상 파일 현황 (손상 없음)

| 파일 | 크기 | 상태 |
|------|------|:----:|
| `data/metadata/graph/triples.json` | 773KB | 정상 |
| `data/markdown/*.md` | 159KB | 정상 |
| `data/markdown/*.meta.json` | 243KB | 정상 |
| `data/chroma_db/chroma.sqlite3` | 4.9MB | 정상 |
| `data/cache/responses.json` | 18KB | 정상 |
| `tests/qa_pairs.json` | — | 정상 |

---

## 6. 교훈

1. **파일 존재 ≠ 파일 정상** — 크기가 있어도 내용이 깨질 수 있다
2. **Atomic Write는 필수** — 프로덕션 데이터는 항상 tmp → rename 패턴
3. **서버 시작 시 데이터 검증** — 깨진 파일을 런타임이 아닌 시작 시점에 감지
4. **Docker volume 백업은 컨테이너 안에서** — 로컬에서 tar하면 빈 파일
