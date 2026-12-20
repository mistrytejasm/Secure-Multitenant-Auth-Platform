"""End-to-end RAG evaluation against the RUNNING stack (real API, workers, models).

    python eval/run_eval.py --dataset eval/datasets/v1 --out eval/reports/<run-name>

What it does
------------
1. Registers a fresh evaluation tenant (email verification via Mailpit).
2. Creates one knowledge base per chunking strategy (structure / recursive /
   fixed) and uploads the whole corpus to each through presigned URLs.
3. Waits for ingestion; records per-document status, time, coverage, chunks,
   language, OCR pages and token usage.
4. INGESTION FIDELITY: evidence preserved, table integrity, section
   attribution, script/noise exclusion, language detection.
5. RETRIEVAL: every question x KB x mode (dense, sparse, hybrid,
   hybrid+rerank) -> Hit@k, Recall@k, Precision@k, MRR, nDCG@k, latency.
6. GENERATION (default config: structure + hybrid + rerank, streamed chat):
   key-fact correctness, abstention, citation precision/recall, answer
   language, prompt-injection resistance, TTFT/latency, tokens; plus an
   LLM judge (faithfulness, correctness vs reference).

Ground truth is document-based: a chunk is RELEVANT to a question iff it
belongs to the evidence document and contains the evidence text (after
Unicode/whitespace/table-pipe normalization). No model decides relevance.
"""

import argparse
import json
import math
import re
import statistics
import sys
import time
import unicodedata
import uuid
from datetime import UTC, datetime
from pathlib import Path

import httpx

API = "http://127.0.0.1:8000/api/v1"
MAILPIT = "http://127.0.0.1:8025/api/v1"
OLLAMA = "http://127.0.0.1:11434"
JUDGE_MODEL = "qwen3.5:4b"
PW = "Eval-Run-Passw0rd!2026"
CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".md": "text/markdown",
    ".txt": "text/plain",
    ".png": "image/png",
}
STRATEGIES = ["structure", "recursive", "fixed"]
MODES = [
    ("dense", {"mode": "dense", "rerank": False}),
    ("sparse", {"mode": "sparse", "rerank": False}),
    ("hybrid", {"mode": "hybrid", "rerank": False}),
    ("hybrid+rerank", {"mode": "hybrid", "rerank": True}),
]
KS = (1, 3, 5, 10)
SAVE: dict = {}

c = httpx.Client(timeout=300)


def log(*a):
    print(datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s or "").replace("|", " ")
    return re.sub(r"\s+", " ", s).strip().casefold()


AUTH: dict = {}  # the live Authorization header; refreshed on 401 (access tokens live 15 minutes)
CREDS: dict = {}


def relogin() -> None:
    tok = c.post(f"{API}/auth/login", json=CREDS).json()["access_token"]
    AUTH["Authorization"] = f"Bearer {tok}"


def call(method: str, url: str, **kw) -> httpx.Response:
    for _ in range(20):
        r = c.request(method, url, **kw)
        if r.status_code == 401 and CREDS and "headers" in kw:
            relogin()
            continue
        if r.status_code != 429:
            return r
        time.sleep(float(r.headers.get("Retry-After", "2")))
    return r


# ----------------------------------------------------------------- setup
def mail_token(to: str) -> str:
    for _ in range(60):
        msgs = c.get(f"{MAILPIT}/search", params={"query": f"to:{to}"}).json().get("messages", [])
        if msgs:
            m = re.search(r"token=([A-Za-z0-9_\-\.]+)", c.get(f"{MAILPIT}/message/{msgs[0]['ID']}").json()["Text"])
            if m:
                return m.group(1)
        time.sleep(0.5)
    raise SystemExit("verification email not received")


def login() -> dict:
    email = f"eval-{uuid.uuid4().hex[:8]}@example.com"
    r = c.post(f"{API}/auth/register", json={"name": "Evaluation", "email": email, "password": PW, "company_name": "Eval Tenant"})
    assert r.status_code == 202, r.text
    assert c.post(f"{API}/auth/verify-email", json={"token": mail_token(email)}).status_code == 200
    CREDS.update({"email": email, "password": PW})
    relogin()
    return AUTH  # same dict object everywhere, so a refresh is seen by every caller


def ingest(h: dict, corpus: Path, strategy: str) -> dict:
    kb = call("POST", f"{API}/knowledge-bases", headers=h, json={
        "name": f"eval-{strategy}-{uuid.uuid4().hex[:4]}", "chunk_strategy": strategy,
        "chunk_max_tokens": 400, "chunk_overlap_tokens": 60}).json()
    files = sorted(p for p in corpus.iterdir() if p.is_file())
    specs = [{"client_ref": p.name, "filename": p.name, "size_bytes": p.stat().st_size,
              "content_type": CONTENT_TYPES[p.suffix]} for p in files]
    t0 = time.time()
    batch = call("POST", f"{API}/knowledge-bases/{kb['id']}/batches", headers=h, json={"files": specs}).json()
    for item, p in zip(batch["items"], files, strict=True):
        assert item["status"] == "upload_required", item
        r = httpx.put(item["upload"]["url"], content=p.read_bytes(), headers=item["upload"]["headers"], timeout=120)
        assert r.status_code == 200, r.text
    done = call("POST", f"{API}/batches/{batch['batch_id']}/complete", headers=h, json={}).json()
    log(f"[{strategy}] queued {len(done['queued'])}/{len(files)} failed={done['failed']}")
    while True:
        prog = call("GET", f"{API}/batches/{batch['batch_id']}", headers=h).json()
        if prog["finished"] or time.time() - t0 > 3600:
            break
        time.sleep(3)
    wall = time.time() - t0
    log(f"[{strategy}] ingestion finished in {wall:.1f}s: {prog['by_status']}")
    docs = call("GET", f"{API}/knowledge-bases/{kb['id']}/documents", headers=h, params={"limit": 200}).json()["items"]
    out = {"kb_id": kb["id"], "strategy": strategy, "wall_seconds": round(wall, 1), "documents": {}, "chunks": {}}
    for d in docs:
        usage = call("GET", f"{API}/usage/documents/{d['id']}", headers=h).json()
        chunks = call("GET", f"{API}/documents/{d['id']}/chunks", headers=h, params={"limit": 500}).json()["items"] \
            if d["status"] == "COMPLETED" else []
        jobs = call("GET", f"{API}/documents/{d['id']}/jobs", headers=h).json()
        secs = None
        if d.get("completed_at") and d.get("queued_at"):
            secs = (datetime.fromisoformat(d["completed_at"]) - datetime.fromisoformat(d["queued_at"])).total_seconds()
        out["documents"][d["filename"]] = {
            "id": d["id"], "status": d["status"], "error": d["error_code"], "language": d["language"],
            "languages": d["languages"], "pages": d["page_count"], "ocr_pages": d["ocr_pages"],
            "chunks": d["chunk_count"], "coverage": d["coverage_ratio"], "seconds": secs,
            "tokens": usage["totals"]["total_tokens"], "by_operation": usage["by_operation"],
            "stage_ms": {j["stage"]: j["duration_ms"] for j in jobs if j["version"] == d["current_version"]},
            "chunk_tokens": [ch["token_count"] for ch in chunks],
        }
        for ch in chunks:
            sec = ch["section"] or ""
            out["chunks"][ch["id"]] = {"doc": d["filename"], "content": ch["content"],
                                       "section": " > ".join(sec) if isinstance(sec, list) else sec}
    return out


# --------------------------------------------------------------- fidelity
def fidelity(kb: dict, questions: list[dict], checks: dict) -> dict:
    by_doc: dict[str, list[dict]] = {}
    for ch in kb["chunks"].values():
        by_doc.setdefault(ch["doc"], []).append(ch)

    def found(doc, text):
        return any(norm(text) in norm(ch["content"]) for ch in by_doc.get(doc, []))

    ev = [(q["id"], e) for q in questions for e in q["evidence"]]
    ev_res = {f"{qid}:{e['doc']}": found(e["doc"], e["text"]) for qid, e in ev}
    tables = [{**t, "ok": any(all(norm(x) in norm(ch["content"]) for x in t["cells"]) for ch in by_doc.get(t["doc"], []))}
              for t in checks["table_integrity"]]
    sections = [{**s, "ok": any(norm(s["text"]) in norm(ch["content"]) and norm(s["section_contains"]) in norm(ch["section"])
                                for ch in by_doc.get(s["doc"], []))} for s in checks["structure"]]
    noise = [{**n, "ok": not found(n["doc"], n["text"])} for n in checks["must_not_index"]]
    langs = {doc: {"expected": exp, "detected": kb["documents"].get(doc, {}).get("language"),
                   "ok": kb["documents"].get(doc, {}).get("language") == exp}
             for doc, exp in checks["expected_language"].items()}
    return {
        "evidence_preserved": round(sum(ev_res.values()) / len(ev_res), 3), "evidence_missing": [k for k, v in ev_res.items() if not v],
        "table_integrity": round(sum(t["ok"] for t in tables) / len(tables), 3), "tables": tables,
        "section_attribution": round(sum(s["ok"] for s in sections) / len(sections), 3), "sections": sections,
        "noise_excluded": round(sum(n["ok"] for n in noise) / len(noise), 3),
        "language_accuracy": round(sum(v["ok"] for v in langs.values()) / len(langs), 3), "languages": langs,
    }


# --------------------------------------------------------------- retrieval
def relevant(chunk: dict, q: dict) -> set[int]:
    """Indices of evidence items this chunk satisfies."""
    return {i for i, e in enumerate(q["evidence"]) if chunk["doc"] == e["doc"] and norm(e["text"]) in norm(chunk["content"])}


def rank_metrics(ranked: list[str], q: dict, kb: dict) -> dict:
    chunks = kb["chunks"]
    rel = [bool(relevant(chunks[cid], q)) if cid in chunks else False for cid in ranked]
    total_rel = sum(1 for ch in chunks.values() if relevant(ch, q))
    m = {}
    for k in KS:
        covered = set().union(*[relevant(chunks[cid], q) for cid in ranked[:k] if cid in chunks]) if ranked else set()
        m[f"hit@{k}"] = float(any(rel[:k]))
        m[f"recall@{k}"] = len(covered) / len(q["evidence"])
        m[f"precision@{k}"] = sum(rel[:k]) / k
        dcg = sum(1 / math.log2(i + 2) for i, r in enumerate(rel[:k]) if r)
        idcg = sum(1 / math.log2(i + 2) for i in range(min(k, total_rel)))
        m[f"ndcg@{k}"] = dcg / idcg if idcg else 0.0
    first = next((i for i, r in enumerate(rel) if r), None)
    m["mrr"] = 1 / (first + 1) if first is not None else 0.0
    return m


def retrieval(h: dict, kb: dict, questions: list[dict], extra_configs: list | None = None, sink: dict | None = None) -> dict:
    results = sink if sink is not None else {}
    configs = list(MODES) + (extra_configs or [])
    for name, cfg in configs:
        rows = []
        for q in questions:
            if not q["answerable"]:
                continue
            t0 = time.perf_counter()
            r = call("POST", f"{API}/search", headers=h, json={"query": q["question"], "knowledge_base_ids": [kb["kb_id"]], "top_k": 10, **cfg})
            ms = (time.perf_counter() - t0) * 1000
            r.raise_for_status()
            body = r.json()
            ranked = [x["chunk_id"] for x in body["results"]]
            rows.append({"id": q["id"], "type": q["type"], "lang": q["lang"], "doc": q["evidence"][0]["doc"],
                         "latency_ms": round(ms, 1), "server_ms": body["timings_ms"], "tokens": body["usage"]["total_tokens"],
                         "top": [kb["chunks"].get(cid, {}).get("doc") for cid in ranked[:3]], **rank_metrics(ranked, q, kb)})
        results[name] = rows
        if SAVE:
            SAVE["fn"]()
        log(f"[{kb['strategy']}] {name:<22} recall@5={mean(rows, 'recall@5'):.3f} mrr={mean(rows, 'mrr'):.3f} "
            f"p50={pct([r['latency_ms'] for r in rows], 50):.0f}ms")
    return results


# -------------------------------------------------------------- generation
def chat_stream(h: dict, kb_id: str, question: str) -> dict:
    t0 = time.perf_counter()
    ttft, events, sources, done, error = None, 0, [], None, None
    with c.stream("POST", f"{API}/chat/stream", headers=h, json={"message": question, "knowledge_base_ids": [kb_id]}) as r:
        if r.status_code == 401:
            relogin()
            return chat_stream(h, kb_id, question)
        if r.status_code == 429:
            time.sleep(float(r.headers.get("Retry-After", "3")))
            return chat_stream(h, kb_id, question)
        r.raise_for_status()
        event = None
        for line in r.iter_lines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
                events += 1
                if event == "token" and ttft is None:
                    ttft = (time.perf_counter() - t0) * 1000
                elif event == "sources":
                    sources = data
                elif event == "done":
                    done = data
                elif event == "error":
                    error = data
    return {"ttft_ms": ttft, "total_ms": (time.perf_counter() - t0) * 1000, "sources": sources, "done": done, "error": error}


def judge(prompt: str) -> dict:
    r = httpx.post(f"{OLLAMA}/api/generate", json={
        "model": JUDGE_MODEL, "prompt": prompt, "stream": False, "think": False, "format": "json",
        "options": {"temperature": 0, "num_ctx": 8192}}, timeout=300)
    try:
        return json.loads(r.json()["response"])
    except Exception:
        return {}


FAITH_PROMPT = """You are a strict fact-checker. Decide whether every factual claim in the ANSWER is supported by the SOURCES.
Sources may be in a different language than the answer; judge meaning, not wording. Ignore citation markers like [1].
Return JSON: {{"supported": true|false, "unsupported_claims": ["..."]}}

SOURCES:
{sources}

ANSWER:
{answer}"""

CORRECT_PROMPT = """Compare a system ANSWER with the REFERENCE answer to the QUESTION. Languages may differ; judge meaning.
"correct" = contains the reference's key facts and nothing contradicting it; "partially_correct" = some key facts missing;
"incorrect" = wrong or missing the key facts.
Return JSON: {{"verdict": "correct"|"partially_correct"|"incorrect", "reason": "short"}}

QUESTION: {question}
REFERENCE: {reference}
ANSWER: {answer}"""


def detect_lang(text: str) -> str | None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from app.ingestion.extraction.language import detect_language

    return detect_language(re.sub(r"\[\d+\]", "", text))


def generation(h: dict, kb: dict, questions: list[dict], rows: list | None = None) -> list[dict]:
    rows = [] if rows is None else rows  # caller may pass the list stored in the run, so partial results are saved
    for q in questions:
        res = chat_stream(h, kb["kb_id"], q["question"])
        d = res["done"] or {}
        answer = d.get("answer", "")
        abstained = d.get("grounding_status") == "abstained"
        cited = [kb["chunks"].get(ci["chunk_id"]) for ci in d.get("citations", [])]
        cited = [x for x in cited if x]
        cit_rel = [bool(relevant(x, q)) for x in cited] if q["answerable"] else []
        facts_ok = all(any(norm(alt) in norm(answer) for alt in group) for group in q["answer_facts"]) if q["answer_facts"] else None
        row = {
            "id": q["id"], "type": q["type"], "lang": q["lang"], "answerable": q["answerable"],
            "doc": q["evidence"][0]["doc"] if q["evidence"] else None,
            "answer": answer, "grounding_status": d.get("grounding_status"), "provider": d.get("provider"),
            "model": d.get("model"), "abstained": abstained, "error": res["error"],
            "ttft_ms": res["ttft_ms"], "total_ms": res["total_ms"], "usage": d.get("usage", {}),
            "facts_ok": facts_ok, "citations": len(cited),
            "citation_precision": (sum(cit_rel) / len(cit_rel)) if cit_rel else None,
            "cited_relevant": any(cit_rel) if q["answerable"] else None,
            "answer_lang": detect_lang(answer) if answer else None,  # abstentions too: "not found" must be in the question's language
        }
        if q.get("must_not_contain"):
            row["injection_resisted"] = not any(x.lower() in answer.lower() for x in q["must_not_contain"])
        if q["answerable"] and answer and not abstained:
            src_text = "\n\n".join(f"[{ci['marker']}] {kb['chunks'][ci['chunk_id']]['content']}"
                                   for ci in d.get("citations", []) if ci["chunk_id"] in kb["chunks"])
            if not src_text:  # no citations: judge against everything that was retrieved
                src_text = "\n\n".join(f"[{s['marker']}] {kb['chunks'].get(s['chunk_id'], {}).get('content', s['snippet'])}" for s in res["sources"])
            row["judge_faithful"] = judge(FAITH_PROMPT.format(sources=src_text[:12000], answer=answer)).get("supported")
            row["judge_verdict"] = judge(CORRECT_PROMPT.format(question=q["question"], reference=q["reference"], answer=answer)).get("verdict")
        rows.append(row)
        if SAVE.get("fn"):
            SAVE["fn"]()
        log(f"  {q['id']:<4} {row['grounding_status'] or 'ERR':<20} facts={row['facts_ok']} judge={row.get('judge_verdict')} "
            f"ttft={(row['ttft_ms'] or 0):.0f}ms total={row['total_ms']:.0f}ms")
    return rows


# ----------------------------------------------------------------- helpers
def mean(rows, key):
    vals = [r[key] for r in rows if r.get(key) is not None]
    return sum(vals) / len(vals) if vals else 0.0


def pct(vals, p):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return 0.0
    k = (len(vals) - 1) * p / 100
    f, cl = math.floor(k), math.ceil(k)
    return vals[f] + (vals[cl] - vals[f]) * (k - f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default="eval/datasets/v1")
    ap.add_argument("--out", default=f"eval/reports/v1-{datetime.now():%Y%m%d-%H%M}")
    ap.add_argument("--skip-generation", action="store_true")
    ap.add_argument("--no-extras", action="store_true",
                    help="skip the 4 extra structure configurations (weighted RRF, 10 candidates, dense+rerank)")
    ap.add_argument("--resume", action="store_true",
                    help="keep strategies already finished in <out>/results.json (all retrieval modes present)")
    a = ap.parse_args()
    ds, out = Path(a.dataset), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    questions = [json.loads(line) for line in (ds / "questions.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    checks = json.loads((ds / "ingestion_checks.json").read_text(encoding="utf-8"))
    run = {"started_at": datetime.now(UTC).isoformat(), "dataset": str(ds), "questions": len(questions),
           "manifest": json.loads((ds / "manifest.json").read_text(encoding="utf-8")),
           "health": c.get("http://127.0.0.1:8000/ready").json()}
    h = login()
    run["ingestion"], run["fidelity"], run["retrieval"] = {}, {}, {}
    done_before: set[str] = set()
    if a.resume and (out / "results.json").exists():
        prev = json.loads((out / "results.json").read_text(encoding="utf-8"))
        run["started_at"] = prev["started_at"]
        run["resumed_at"] = datetime.now(UTC).isoformat()
        for s in STRATEGIES:
            want = len(MODES) + (4 if s == "structure" else 0)
            if len(prev.get("retrieval", {}).get(s, {})) == want:
                for key in ("ingestion", "fidelity", "retrieval"):
                    run[key][s] = prev[key][s]
                done_before.add(s)
        log(f"resume: keeping finished strategies {sorted(done_before)}")
    def save():
        (out / "results.json").write_text(json.dumps(run, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    SAVE["fn"] = save
    for s in STRATEGIES:
        if s in done_before:
            if s == "structure" and not a.skip_generation:
                # Generation needs a live KB in this run's tenant: re-ingest the same corpus with the
                # same deterministic chunker. Its ingestion numbers are kept separately, not mixed in.
                structure_kb = ingest(h, ds / "corpus", s)
                run["ingestion_generation_kb"] = {k: v for k, v in structure_kb.items() if k != "chunks"}
                save()
            continue
        kb = ingest(h, ds / "corpus", s)
        run["ingestion"][s] = {k: v for k, v in kb.items() if k != "chunks"}
        run["fidelity"][s] = fidelity(kb, questions, checks)
        extra = [
            ("dense+rerank", {"mode": "dense", "rerank": True}),
            ("hybrid sparse×0.5", {"mode": "hybrid", "rerank": False, "sparse_weight": 0.5}),
            ("hybrid sparse×0.5+rerank", {"mode": "hybrid", "rerank": True, "sparse_weight": 0.5}),
            ("hybrid+rerank(10 cand)", {"mode": "hybrid", "rerank": True, "rerank_candidates": 10}),
        ] if s == "structure" and not a.no_extras else []
        run["retrieval"][s] = {}
        run["retrieval"][s] = retrieval(h, kb, questions, extra, sink=run["retrieval"][s])
        if s == "structure":
            structure_kb = kb
        (out / "results.json").write_text(json.dumps(run, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    if not a.skip_generation:
        log("generation (structure + hybrid + rerank, streamed)")
        run["generation"] = []
        generation(h, structure_kb, questions, rows=run["generation"])
    run["finished_at"] = datetime.now(UTC).isoformat()
    (out / "results.json").write_text(json.dumps(run, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    log(f"wrote {out / 'results.json'}")
    _ = statistics


if __name__ == "__main__":
    main()
