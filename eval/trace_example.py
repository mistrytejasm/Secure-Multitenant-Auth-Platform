"""Trace ONE document and ONE question through every stage (real stack, real models).

    python eval/trace_example.py > eval/reports/trace_example.json

Output is used verbatim as the worked example in docs/END_TO_END_ARCHITECTURE.md.
"""

import json
import sys
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from isolation_demo import API, c, login, register  # noqa: E402

DOC = Path(__file__).parent / "datasets/v1/corpus/employee_handbook.pdf"
QUESTION = "My grandmother passed away. How many days off can I take?"


def main() -> None:
    out: dict = {}
    h = login(register("Tracer", "Trace Example Co"))
    kb = c.post(f"{API}/knowledge-bases", headers=h, json={"name": "HR Policies"}).json()
    data = DOC.read_bytes()
    t0 = time.time()
    b = c.post(f"{API}/knowledge-bases/{kb['id']}/batches", headers=h, json={"files": [
        {"client_ref": "1", "filename": DOC.name, "size_bytes": len(data), "content_type": "application/pdf"}]})
    item = b.json()["items"][0]
    out["1_register"] = {"status_code": b.status_code, "item_status": item["status"],
                         "upload_url_host": httpx.URL(item["upload"]["url"]).host,
                         "object_key_pattern": httpx.URL(item["upload"]["url"]).path.split("/", 2)[-1].split("?")[0]}
    put = httpx.put(item["upload"]["url"], content=data, headers=item["upload"]["headers"])
    out["2_upload"] = {"status_code": put.status_code, "bytes": len(data)}
    comp = c.post(f"{API}/batches/{b.json()['batch_id']}/complete", headers=h, json={}).json()
    out["3_complete"] = comp
    doc_id = item["document_id"]
    while (d := c.get(f"{API}/documents/{doc_id}", headers=h).json())["status"] not in ("COMPLETED", "FAILED"):
        time.sleep(0.5)
    out["ingest_seconds"] = round(time.time() - t0, 2)
    out["document"] = {k: d[k] for k in ("status", "language", "languages", "page_count", "chunk_count",
                                         "coverage_ratio", "embedding_model", "indexed_version")}
    out["jobs"] = [{k: j[k] for k in ("stage", "status", "attempts", "duration_ms", "details")}
                   for j in c.get(f"{API}/documents/{doc_id}/jobs", headers=h).json()]
    chunks = c.get(f"{API}/documents/{doc_id}/chunks", headers=h, params={"limit": 50}).json()["items"]
    out["chunks"] = [{k: ch[k] for k in ("ordinal", "token_count", "page_start", "page_end", "section", "block_types", "language")}
                     | {"preview": ch["content"][:260]} for ch in chunks]
    out["doc_usage"] = c.get(f"{API}/usage/documents/{doc_id}", headers=h).json()

    out["search"] = {}
    for name, cfg in [("dense", {"mode": "dense", "rerank": False}), ("sparse", {"mode": "sparse", "rerank": False}),
                      ("hybrid", {"mode": "hybrid", "rerank": False}), ("hybrid+rerank", {"mode": "hybrid", "rerank": True})]:
        r = c.post(f"{API}/search", headers=h, json={"query": QUESTION, "top_k": 3, **cfg}).json()
        out["search"][name] = {"timings_ms": r["timings_ms"], "counts": r["counts"], "usage": r["usage"],
                               "top": [{"section": x["section"], "scores": x["scores"], "snippet": x["snippet"][:120]}
                                       for x in r["results"]]}
    t = time.perf_counter()
    ans = c.post(f"{API}/chat", headers=h, json={"message": QUESTION}).json()
    out["chat"] = {"seconds": round(time.perf_counter() - t, 2)} | {k: ans.get(k) for k in (
        "answer", "grounding_status", "provider", "model", "citations", "usage", "retrieval", "rewritten_query")}
    print(json.dumps(out, ensure_ascii=False, indent=1, default=str))


if __name__ == "__main__":
    main()
