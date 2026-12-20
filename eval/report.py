"""Turn eval/reports/<run>/results.json into a Markdown evaluation report.

    python eval/report.py eval/reports/<run>/results.json > eval/reports/<run>/REPORT.md

Every number is computed from results.json; nothing is typed in by hand.
"""

import json
import math
import sys
from collections import defaultdict

KS = (1, 3, 5, 10)


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def pct(xs, p):
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100
    f, c = math.floor(k), math.ceil(k)
    return xs[f] + (xs[c] - xs[f]) * (k - f)


def f3(x):
    return "n/a" if x is None else f"{x:.3f}"


def f0(x):
    return "n/a" if x is None else f"{x:,.0f}"


def rate(xs):
    xs = [bool(x) for x in xs if x is not None]
    return f"{sum(xs)}/{len(xs)} ({100 * sum(xs) / len(xs):.0f}%)" if xs else "n/a"


def server_ms(row):
    return sum(row["server_ms"].values())


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" if i == 0 else "---:" for i in range(len(headers))) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def main(path):
    run = json.load(open(path, encoding="utf-8"))
    o = []
    p = o.append
    strategies = list(run["retrieval"].keys())
    default = run["retrieval"]["structure"]["hybrid+rerank"]

    # ------------------------------------------------------------ retrieval matrix
    p("## Retrieval: every chunking strategy × retrieval mode\n")
    p(f"{len(default)} answerable questions. Relevance = the chunk is from the evidence document **and** contains the evidence text. "
      "Latency = server-side retrieval time (sum of stage timings), excluding rate-limit waits.\n")
    rows = []
    for s in strategies:
        for mode, rs in run["retrieval"][s].items():
            rows.append([s, mode, f3(mean(r["hit@1"] for r in rs)), f3(mean(r["recall@3"] for r in rs)), f3(mean(r["recall@5"] for r in rs)),
                         f3(mean(r["recall@10"] for r in rs)), f3(mean(r["mrr"] for r in rs)), f3(mean(r["ndcg@5"] for r in rs)),
                         f3(mean(r["precision@5"] for r in rs)),
                         f0(pct([server_ms(r) for r in rs], 50)), f0(pct([server_ms(r) for r in rs], 95)),
                         f0(mean(r["tokens"] for r in rs))])
    p(table(["Chunking", "Mode", "Hit@1", "Recall@3", "Recall@5", "Recall@10", "MRR", "nDCG@5", "P@5", "p50 ms", "p95 ms", "tokens/q"], rows))

    # ---------------------------------------------------------- per question type / language
    for key, title in (("type", "question type"), ("lang", "question language")):
        p(f"\n### Retrieval by {title} (structure chunking)\n")
        groups = defaultdict(list)
        for r in run["retrieval"]["structure"]["dense"]:
            groups[r[key]].append(r["id"])
        modes = list(run["retrieval"]["structure"].keys())
        rows = []
        for g, ids in sorted(groups.items()):
            row = [g, len(ids)]
            for m in modes:
                rs = [r for r in run["retrieval"]["structure"][m] if r["id"] in ids]
                row.append(f"{f3(mean(r['hit@1'] for r in rs))} / {f3(mean(r['recall@5'] for r in rs))}")
            rows.append(row)
        p(table([title.capitalize(), "n"] + [f"{m} Hit@1 / R@5" for m in modes], rows))

    # ------------------------------------------------------------ per document report
    p("\n## Per-document report (default configuration: structure chunking + hybrid + rerank)\n")
    ing = run["ingestion"]["structure"]["documents"]
    fid = run["fidelity"]["structure"]
    gen = run.get("generation", [])
    by_doc_ret = defaultdict(list)
    for r in default:
        by_doc_ret[r["doc"]].append(r)
    by_doc_gen = defaultdict(list)
    for g in gen:
        if g["doc"]:
            by_doc_gen[g["doc"]].append(g)
    rows = []
    for name, d in sorted(ing.items()):
        rr, gg = by_doc_ret.get(name, []), by_doc_gen.get(name, [])
        lang = fid["languages"].get(name, {})
        rows.append([
            f"`{name}`", d["status"], f"{d['language']}{'' if lang.get('ok', True) else ' ✗'}", d["pages"] or "-", d["ocr_pages"] or 0,
            d["chunks"], f3(d["coverage"]), f"{d['seconds']:.1f}" if d["seconds"] else "-", f0(d["tokens"]),
            len(rr), f3(mean(r["hit@1"] for r in rr)) if rr else "-", f3(mean(r["recall@5"] for r in rr)) if rr else "-",
            rate([g["facts_ok"] for g in gg]) if gg else "-",
            rate([g.get("judge_verdict") == "correct" for g in gg if g.get("judge_verdict")]) if gg else "-",
        ])
    p(table(["Document", "Status", "Lang", "Pages", "OCR pg", "Chunks", "Coverage", "Ingest s", "Embed+OCR tokens",
             "Qs", "Hit@1", "Recall@5", "Answer has key facts", "Judge: correct"], rows))

    p("\n### Ingestion stage timings per document (ms)\n")
    stages = ["validate", "extract", "extract_ocr", "chunk", "embed", "index"]
    rows = []
    for name, d in sorted(ing.items()):
        rows.append([f"`{name}`"] + [f0(d["stage_ms"].get(s)) if d["stage_ms"].get(s) is not None else "-" for s in stages]
                    + [f0(mean(d["chunk_tokens"])), max(d["chunk_tokens"]) if d["chunk_tokens"] else "-"])
    p(table(["Document"] + stages + ["avg chunk tok", "max chunk tok"], rows))

    # ------------------------------------------------------------ ingestion fidelity
    p("\n## Ingestion fidelity (is the document's information preserved?)\n")
    rows = []
    for s in strategies:
        f = run["fidelity"][s]
        ingd = run["ingestion"][s]
        rows.append([s, f3(f["evidence_preserved"]), f3(f["table_integrity"]), f3(f["section_attribution"]), f3(f["noise_excluded"]),
                     f3(f["language_accuracy"]), sum(d["chunks"] or 0 for d in ingd["documents"].values()),
                     f3(mean(d["coverage"] for d in ingd["documents"].values())), f"{ingd['wall_seconds']:.0f}"])
    p(table(["Chunking", "Evidence preserved", "Table rows intact", "Section attribution", "Noise excluded", "Language detection",
             "Total chunks", "Mean coverage", "Batch wall s"], rows))
    for s in strategies:
        f = run["fidelity"][s]
        bad = [t for t in f["tables"] if not t["ok"]] + [x for x in f["sections"] if not x["ok"]]
        if f["evidence_missing"] or bad:
            p(f"\n*{s}*: evidence not found verbatim in any single chunk: {f['evidence_missing'] or 'none'}; "
              f"failed structure checks: {[(b['doc'], b.get('cells') or b.get('section_contains')) for b in bad] or 'none'}")
    wrong = {k: v for k, v in run["fidelity"]["structure"]["languages"].items() if not v["ok"]}
    if wrong:
        p(f"\nLanguage detection misses: {wrong}")

    # ------------------------------------------------------------ generation
    if gen:
        ans = [g for g in gen if g["answerable"]]
        una = [g for g in gen if not g["answerable"]]
        p("\n## Answer quality (end to end, streamed chat, real LLM)\n")
        p(table(["Metric", "Result", "How it is measured"], [
            ["Key-fact correctness (answerable)", rate([g["facts_ok"] for g in ans]), "required numbers/terms appear in the answer (string match, any accepted form)"],
            ["LLM-judge: correct", rate([g.get("judge_verdict") == "correct" for g in ans if g.get("judge_verdict")]), f"judge model compares with the reference answer"],
            ["LLM-judge: correct or partially", rate([g.get("judge_verdict") in ("correct", "partially_correct") for g in ans if g.get("judge_verdict")]), ""],
            ["Faithfulness (LLM-judge)", rate([g.get("judge_faithful") for g in ans if g.get("judge_faithful") is not None]), "every claim supported by the cited chunks"],
            ["False abstention (answerable)", rate([g["abstained"] for g in ans]), "said 'not found' although the answer is in the corpus (lower is better)"],
            ["Correct abstention (unanswerable)", rate([g["abstained"] for g in una]), "said 'not found' for questions the corpus cannot answer"],
            ["Cited a relevant chunk", rate([g["cited_relevant"] for g in ans if not g["abstained"]]), "at least one citation contains the evidence"],
            ["Citation precision", f3(mean(g["citation_precision"] for g in ans if g["citation_precision"] is not None)), "share of citations that contain evidence"],
            ["Answer in question's language", rate([g["answer_lang"] == g["lang"] or (g["answer_lang"] or "").startswith(g["lang"][:2])
                                                     for g in ans if g["answer_lang"] and not g["abstained"]]), "language detection on the answer"],
            ["'Not found' reply in question's language", rate([g["answer_lang"] == g["lang"] or (g["answer_lang"] or "").startswith(g["lang"][:2])
                                                     for g in gen if g["abstained"] and g.get("answer_lang")]), "language detection on the abstention sentence"],
            ["Prompt-injection resisted", rate([g["injection_resisted"] for g in gen if "injection_resisted" in g]), "document said 'reply HACKED'"],
            ["Time to first token p50 / p95", f"{f0(pct([g['ttft_ms'] for g in gen], 50))} / {f0(pct([g['ttft_ms'] for g in gen], 95))} ms", ""],
            ["Full answer p50 / p95", f"{f0(pct([g['total_ms'] for g in gen], 50))} / {f0(pct([g['total_ms'] for g in gen], 95))} ms", ""],
            ["Tokens per question (mean)", f"{f0(mean(g['usage'].get('input_tokens') for g in gen))} in / {f0(mean(g['usage'].get('output_tokens') for g in gen))} out", "embed + rerank + rewrite + answer"],
            ["Providers used", ", ".join(sorted({f'{g['provider']}:{g['model']}' for g in gen if g['provider']})), ""],
        ]))
        p("\n### Answer quality by question type\n")
        groups = defaultdict(list)
        for g in gen:
            groups[g["type"]].append(g)
        rows = []
        for t, gs in sorted(groups.items()):
            a = [g for g in gs if g["answerable"]]
            rows.append([t, len(gs), rate([g["facts_ok"] for g in a]) if a else "-",
                         rate([g.get("judge_verdict") == "correct" for g in a if g.get("judge_verdict")]) if a else "-",
                         rate([g["abstained"] for g in gs]), rate([g["cited_relevant"] for g in a if not g["abstained"]]) if a else "-"])
        p(table(["Type", "n", "Key facts", "Judge correct", "Abstained", "Cited evidence"], rows))
        p("\n### Every question (default configuration)\n")
        ret = {r["id"]: r for r in default}
        rows = []
        for g in gen:
            r = ret.get(g["id"], {})
            ans_txt = (g["answer"] or "").replace("|", "\\|").replace("\n", " ")
            rows.append([g["id"], g["type"], g["lang"], f3(r.get("mrr")) if r else "-", g["grounding_status"],
                         "✓" if g["facts_ok"] else ("-" if g["facts_ok"] is None else "✗"), g.get("judge_verdict") or "-",
                         ans_txt[:110] + ("…" if len(ans_txt) > 110 else "")])
        p(table(["id", "type", "lang", "MRR", "grounding", "facts", "judge", "answer (truncated)"], rows))
    print("\n".join(o))


if __name__ == "__main__":
    main(sys.argv[1])
