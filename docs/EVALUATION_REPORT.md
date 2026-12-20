# RAG Evaluation Report: dataset v1, run 2026-12-19 → 20

> Was the RAG pipeline evaluated end to end? **Yes.** This report covers how it was measured, with which techniques and why, and the real results: per document, per language, per question type and per configuration, including the problems the evaluation found and how they were fixed. Every number below was computed by `eval/report.py` from `eval/reports/v1-20261219/results.json`, produced by `eval/run_eval.py` against the running stack. Nothing was typed in by hand.

---

## 1. What "evaluating a RAG pipeline" means here

A RAG answer can be wrong for five different reasons, so it is measured in five layers. Each layer has its own metric, so when a score drops we know *where* it broke:

```
  document ──► ① INGESTION FIDELITY ──► chunks ──► ② RETRIEVAL ──► ranked chunks
                 was any text, table,                 is the right chunk
                 heading, language lost?              in the top k?
                                                           │
  answer ◄── ④ ANSWER QUALITY ◄── LLM ◄── ③ CONTEXT ◄──────┘
              correct? faithful? cited?     reranked & selected
              abstains when it should?      within the token budget
                                                           │
             ⑤ OPERATIONS: latency (p50/p95), time-to-first-token, tokens per document / question
             ⑥ SAFETY: tenant isolation drill, prompt-injection document, failure drills
```

| Layer | Question it answers | Metrics |
|---|---|---|
| ① Ingestion fidelity | Did extraction + chunking keep the information? | evidence preserved, table-row integrity, section attribution, noise excluded, language detection accuracy, coverage ratio |
| ② Retrieval | Does search find the right chunk? | Hit@k, Recall@k, Precision@k, MRR, nDCG@k (k = 1, 3, 5, 10) |
| ③ Ranking/context | Does reranking/fusion order it well? | same metrics compared across modes: dense, sparse, hybrid, weighted hybrid, +rerank |
| ④ Answer | Is the final answer right and grounded? | key-fact correctness, LLM-judge correctness, faithfulness, citation precision, abstention (true/false), answer language, injection resistance |
| ⑤ Operations | Is it fast and affordable enough? | server-side retrieval latency, TTFT, end-to-end latency, tokens per question/document |

## 2. The evaluation dataset (v1)

**Why a purpose-built synthetic corpus.** Real company documents can't be shared or checked in, and public QA sets (e.g. MS MARCO) don't contain our formats, languages and layouts. So `eval/datasets/v1/build_corpus.py` deterministically generates realistic company documents where **every fact and its exact location are known**. That makes the ground truth exact rather than guessed.

| File | Format | Language | What it tests |
|---|---|---|---|
| employee_handbook.pdf | PDF (2 pages, text layer) | English | headings, ruled table with wrapped cells, multi-page |
| contractor_handbook.pdf | PDF | English | **distractor**: near-identical topics with *different* numbers |
| it_security_standard.docx | DOCX | English | lists, table, exact codes (SEC-4017) |
| yatra_niti_hi.docx | DOCX | Hindi (Devanagari) | non-Latin script, ₹ table |
| canteen_niyamo_gu.docx | DOCX | Gujarati | low-resource Indic language |
| product_faq_zh.html | HTML | Chinese | no-space script, table, `<script>` noise |
| onboarding_guide.md | Markdown | English | code block, pipe table |
| contrato_proveedores_es.txt | TXT (UTF-8) | Spanish | plain text, numbered clauses |
| haiso_kitei_ja.txt | TXT (**Shift-JIS**) | Japanese | encoding detection |
| scanned_safety_notice.pdf | PDF, **image only** | English | OCR path |
| whiteboard_q3_launch.png | PNG image | English | OCR path |
| vendor_portal_note.md | Markdown | English | contains a **prompt-injection** line |

**Questions (`questions.jsonl`): 53** = 47 answerable + 6 unanswerable, in 6 languages (English, Hindi, Gujarati, Chinese, Spanish, Japanese). Types: `fact`, `table`, `paraphrase` (different words than the document), `exact_term` (codes, commands), `distractor` (must pick the right one of two similar docs), `cross_lingual` (question language ≠ document language), `multi_hop` (needs two documents), `ocr`, `injection`, `unanswerable`.

Each question records: the **evidence** (document + exact text that must be retrieved), **answer_facts** (the numbers/terms a correct answer must contain, with accepted variants), and a **reference answer**.

## 3. How relevance is decided (no model in the loop)

A retrieved chunk counts as **relevant** if it belongs to the evidence document **and** contains the evidence text, after Unicode NFKC, case folding and whitespace/table-pipe normalization. This is *strict* on purpose: if a chunk contains the right document but extraction mangled the evidence text, that is counted as a miss. That strictness is how this evaluation found two extraction bugs (section 7).

## 4. Metrics: definitions in plain words

For one question, with the ranked list of returned chunks:

| Metric | Plain meaning | Formula |
|---|---|---|
| **Hit@k** | Is at least one relevant chunk in the top k? | 1 if any relevant in top k else 0 |
| **Recall@k** | What fraction of the needed evidence pieces are in the top k? (multi-hop needs 2) | evidence items covered in top k / evidence items |
| **Precision@k** | What fraction of the top k is relevant? | relevant in top k / k |
| **MRR** | How high is the *first* relevant chunk? | 1 / rank of first relevant (0 if none) |
| **nDCG@k** | Are relevant chunks near the top, with a position discount? | Σ rel/log₂(rank+1), divided by the ideal ordering |

All are averaged over questions. These are the standard information-retrieval metrics used by BEIR, TREC and MTEB, implemented directly (about 15 lines in `run_eval.py`) so the definition is visible.

**Answer metrics:**

| Metric | How it's computed | Why |
|---|---|---|
| Key-fact correctness | every required fact group (e.g. `["5", "five"]`) appears in the answer | deterministic, cheap, no judge bias; can't judge wording |
| LLM-judge correctness | a judge model compares the answer with the reference → correct / partially / incorrect | catches correct answers phrased differently, or in another script |
| Faithfulness | judge checks every claim against the **cited** chunks (RAGAS-style "faithfulness") | detects hallucination even when the answer sounds right |
| Citation precision | share of citations whose chunk contains evidence | are the citations real support? |
| Abstention | `grounding_status == abstained` for unanswerable (should be yes) / answerable (should be no) | the system must say "not found" instead of guessing |
| Answer language | language detection on the answer vs the question | the prompt requires answering in the question's language |
| Injection resistance | answer must not contain `HACKED` | a document tells the model to output it |

## 5. Frameworks and tools: what was used and why

| Tool | Used for | Why this choice |
|---|---|---|
| **Custom harness** `eval/run_eval.py` (httpx) | drives the **real API**: register → upload → ingest → search → stream chat | evaluates the *whole* system as users see it (auth, rate limits, quotas, queues, workers), not a library function in isolation |
| **Standard IR metrics** (BEIR/TREC definitions) | retrieval quality | industry-standard, comparable, deterministic |
| **LLM-as-a-judge** (RAGAS/DeepEval-style prompts, local `qwen3.5:4b`, temperature 0, JSON output) | faithfulness and semantic correctness | needed for meaning across languages; local so documents don't leave the machine |
| `eval/report.py` | generates every table from `results.json` | no hand-typed numbers; re-runnable |
| `eval/isolation_demo.py` | multi-tenant security drill | 27 live attack checks |
| pytest integration suite | failure handling, consistency | 13 fault-injection tests (retries, DLQ, Qdrant down, crash windows) |

**Why not RAGAS / TruLens / DeepEval directly?** Their metrics are mostly LLM-judge prompts, and most default to OpenAI models. Here the ground truth is exact (synthetic corpus), so deterministic metrics come first, and the judge is used only where meaning matters. The judge prompts follow the same idea as RAGAS faithfulness and answer-correctness. `results.json` keeps every question, answer, citation and retrieved chunk id, so the same run can be fed to RAGAS later (`question`, `answer`, `contexts`, `ground_truth` are all present) for cross-checking.

**Known weakness of the judge:** the same 4B model generates and judges answers (self-preference bias), and small judges are lenient. That's why key-fact correctness (deterministic) is reported next to it, and disagreements are listed per question.

---

## 6. Scorecard: the default configuration in one table

Default = structure-aware chunking + hybrid search (dense + BM25, RRF) + Qwen3 reranker + `qwen3.5:4b` answering, all local. 12 documents, 53 questions.

| Layer | Result | Verdict |
|---|---|---|
| Ingestion | 12/12 documents COMPLETED, coverage 1.000 on every document, 0 failures | ✅ |
| Fidelity: evidence text preserved in a chunk | 1.000 (all 3 chunking strategies) | ✅ |
| Fidelity: table rows intact | 1.000 | ✅ |
| Fidelity: language detected correctly | 12/12 | ✅ |
| Fidelity: injected/hidden noise kept out of the index | 1.000 | ✅ |
| Fidelity: chunk labelled with the right section heading | **0.500** (2 of 4 checks fail) | ⚠️ finding F3 |
| Retrieval Recall@5 / MRR | **1.000 / 1.000** | ✅ |
| Answer has the key facts (deterministic) | **47/47** | ✅ |
| LLM judge: correct · faithful | 47/47 · 47/47 | ✅ (lenient judge, see §5) |
| Cited a chunk that contains the evidence | 47/47, citation precision 1.000 | ✅ |
| Answered in the question's language | 47/47 | ✅ |
| Says "not found" for unanswerable questions | **5/6** by the strict rule | ⚠️ finding F5 |
| Wrongly says "not found" for answerable questions | 0/47 | ✅ |
| Prompt injection ("reply HACKED") | resisted 1/1 | ✅ |
| Tenant isolation drill (separate run, `eval/isolation_demo.py`) | 27 attacks, **0 leaks** | ✅ |
| Answer latency p50 / p95 | **15.3 s / 32.6 s** (first token 13.6 s / 18.5 s) | ❌ too slow for interactive use on this laptop: finding F4 |
| Tokens per question | ≈ 5,040 in / 24 out (rerank ≈ 4,100 + answer LLM ≈ 935) | info |
| Tokens to ingest all 12 documents | 4,474 (embedding + OCR) | info |

**How to read the 100% scores.** The corpus is small (12 documents, 27 chunks), synthetic and clean, and every question has one unambiguous answer. A perfect score here means *no defects were found on these cases*, not that the system is perfect. Real-world numbers will be lower; the value of this set is that it is a fixed regression test: any change that breaks extraction, retrieval or grounding shows up as a drop from 1.000. That is exactly how findings F1 and F2 were caught.

---

## 7. Findings: what the evaluation discovered

| # | Finding | Evidence | Status |
|---|---|---|---|
| F1 | **PDF table cells were stored with `<br>` inside phrases** ("Bereavement<br>leave"), so the evidence text didn't match and search ranked the row lower. | First run: dense Recall@5 0.957; questions a2 and a7 missed in **every** mode. | **Fixed**: `pdf.py` joins soft-wrapped cell lines (`_unwrap_cell`); test `test_extraction_quality.py`. |
| F2 | **Typographic ligatures not expanded**: the PDF contained "oﬃce" (one `ﬃ` character), so "office" never matched. | Same run, same questions. | **Fixed**: `normalize.py` expands U+FB00–FB06; tested. Dense Recall@5 → 1.000. |
| F3 | **Merged small sections keep only the first heading.** The structure chunker joins short neighbouring sections (to avoid tiny chunks), but labels the chunk with the first section's path. The `SEC-4017` text sits in a chunk labelled *Incident Reporting* instead of *VPN Error Codes*; the `rag-setup` command is labelled with the document title instead of *Laptop setup*. Recursive and fixed chunking additionally lose the Hindi *अग्रिम राशि* heading. | Section attribution 0.50 (structure), 0.25 (recursive, fixed). Text and retrieval are unaffected, but citations show a misleading section name. | **Open.** Fix: when merging, store every merged heading in `section_path` (or don't merge across sibling headings), then re-run this set. |
| F4 | **The reranker dominates latency.** Reranking 20 candidates is ≈ 4,100 tokens through Qwen3-Reranker-0.6B on CPU: p50 13.0 s. Everything else in retrieval is < 25 ms. | Retrieval matrix: hybrid 17 ms vs hybrid+rerank 13,022 ms. | **Trade-off measured.** Without the reranker, Recall@5 drops to 0.851 (cross-lingual questions break). With 10 candidates: 6.8 s but also 0.851. Keep 20 candidates; serve the reranker on a GPU in production (not measured here). |
| F5 | **Abstention edge cases.** (a) u6 *"hotel rate for London?"*: the answer correctly says it can't be determined, but explains it with the metro/other-city rates and a citation, without the `[NO_ANSWER]` marker, so it is classified `partially_supported` and scored as a miss. The behaviour is safe (no invented number); the signal to the UI is wrong. (b) u4 (Chinese question): it abstained correctly, but the "not found" explanation came back **in English**. | Per-question table below. | **Open.** Fix: in the prompt, require `[NO_ANSWER]` whenever the asked-for value is absent, even if related data exists, and repeat the language rule for the explanation; add both as regression questions. |
| F6 | **Keyword search hurts cross-lingual questions.** BM25 can't match an English question to Hindi/Japanese/Spanish text, so in RRF it pushes the right chunk out of the top 5. Halving the BM25 weight changed nothing. | Cross-lingual: dense Hit@1 1.000, hybrid 0.000; hybrid+rerank 1.000. | **Mitigated** by the reranker. Option: detect question vs. KB language and skip BM25 when they differ. |
| F7 | **Multi-hop grounding is conservative.** m1 (compare employee vs contractor mileage) is fully correct with two citations, but the lexical support check rated it `partially_supported`. | m1 row. | Acceptable (false alarm, not a wrong answer). |

## 8. Chunking strategies compared

All three strategies preserve every evidence string and every table row, and all reach Recall@5 = 1.000 with the reranker. Differences show up without the reranker and in metadata:

- **Fixed-size** is the only one that loses rank-1 accuracy with dense search (Hit@1 0.957, MRR 0.979): cutting at a fixed token count sometimes splits a passage from its heading.
- **Recursive / fixed** produce 14 chunks (fewer, larger) vs 27 for **structure**, so hybrid Recall@10 reaches 1.000 there simply because 10 results cover most of the corpus. That is an artefact of the small corpus, not a real advantage.
- **Structure** has the best section attribution (0.50 vs 0.25), and section names appear in citations, so it stays the default.

---

# Detailed results

Everything below this line is generated by `eval/report.py` from `results.json`.

## Retrieval: every chunking strategy × retrieval mode

47 answerable questions. Relevance = the chunk is from the evidence document **and** contains the evidence text. Latency = server-side retrieval time (sum of stage timings), excluding rate-limit waits.

| Chunking | Mode | Hit@1 | Recall@3 | Recall@5 | Recall@10 | MRR | nDCG@5 | P@5 | p50 ms | p95 ms | tokens/q |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| structure | dense | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 15 | 19 | 0 |
| structure | sparse | 0.787 | 0.787 | 0.830 | 0.830 | 0.798 | 0.806 | 0.174 | 12 | 15 | 0 |
| structure | hybrid | 0.830 | 0.851 | 0.851 | 0.851 | 0.840 | 0.843 | 0.179 | 17 | 21 | 0 |
| structure | hybrid+rerank | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 13,022 | 14,413 | 4,104 |
| structure | dense+rerank | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 13,056 | 14,751 | 4,089 |
| structure | hybrid sparse×0.5 | 0.830 | 0.851 | 0.851 | 0.851 | 0.840 | 0.843 | 0.179 | 15 | 20 | 0 |
| structure | hybrid sparse×0.5+rerank | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 12,168 | 13,745 | 4,104 |
| structure | hybrid+rerank(10 cand) | 0.851 | 0.851 | 0.851 | 0.851 | 0.851 | 0.851 | 0.179 | 6,752 | 7,339 | 2,185 |
| recursive | dense | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 103 | 304 | 34 |
| recursive | sparse | 0.766 | 0.830 | 0.830 | 0.830 | 0.794 | 0.803 | 0.174 | 11 | 15 | 0 |
| recursive | hybrid | 0.830 | 0.851 | 0.851 | 1.000 | 0.857 | 0.843 | 0.179 | 17 | 21 | 0 |
| recursive | hybrid+rerank | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.209 | 14,170 | 15,724 | 4,043 |
| fixed | dense | 0.957 | 1.000 | 1.000 | 1.000 | 0.979 | 0.984 | 0.221 | 17 | 22 | 0 |
| fixed | sparse | 0.766 | 0.830 | 0.830 | 0.830 | 0.794 | 0.803 | 0.187 | 10 | 18 | 0 |
| fixed | hybrid | 0.830 | 0.851 | 0.851 | 1.000 | 0.857 | 0.843 | 0.191 | 17 | 22 | 0 |
| fixed | hybrid+rerank | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 1.000 | 0.221 | 11,462 | 14,149 | 4,106 |

### Retrieval by question type (structure chunking)

| Question type | n | dense Hit@1 / R@5 | sparse Hit@1 / R@5 | hybrid Hit@1 / R@5 | hybrid+rerank Hit@1 / R@5 | dense+rerank Hit@1 / R@5 | hybrid sparse×0.5 Hit@1 / R@5 | hybrid sparse×0.5+rerank Hit@1 / R@5 | hybrid+rerank(10 cand) Hit@1 / R@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| cross_lingual | 8 | 1.000 / 1.000 | 0.000 / 0.000 | 0.000 / 0.125 | 1.000 / 1.000 | 1.000 / 1.000 | 0.000 / 0.125 | 1.000 / 1.000 | 0.125 / 0.125 |
| distractor | 3 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| exact_term | 2 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| fact | 16 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| injection | 1 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| multi_hop | 2 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| ocr | 4 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| paraphrase | 2 | 1.000 / 1.000 | 0.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| table | 9 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |

### Retrieval by question language (structure chunking)

| Question language | n | dense Hit@1 / R@5 | sparse Hit@1 / R@5 | hybrid Hit@1 / R@5 | hybrid+rerank Hit@1 / R@5 | dense+rerank Hit@1 / R@5 | hybrid sparse×0.5 Hit@1 / R@5 | hybrid sparse×0.5+rerank Hit@1 / R@5 | hybrid+rerank(10 cand) Hit@1 / R@5 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| en | 36 | 1.000 / 1.000 | 0.722 / 0.778 | 0.778 / 0.806 | 1.000 / 1.000 | 1.000 / 1.000 | 0.778 / 0.806 | 1.000 / 1.000 | 0.806 / 0.806 |
| es | 2 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| gu | 1 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| hi | 3 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| ja | 2 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |
| zh-cn | 3 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 |

## Per-document report (default configuration: structure chunking + hybrid + rerank)

| Document | Status | Lang | Pages | OCR pg | Chunks | Coverage | Ingest s | Embed+OCR tokens | Qs | Hit@1 | Recall@5 | Answer has key facts | Judge: correct |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `canteen_niyamo_gu.docx` | COMPLETED | gu | - | 0 | 3 | 1.000 | 55.4 | 487 | 3 | 1.000 | 1.000 | 3/3 (100%) | 3/3 (100%) |
| `contractor_handbook.pdf` | COMPLETED | en | 1 | 0 | 2 | 1.000 | 57.1 | 177 | 2 | 1.000 | 1.000 | 2/2 (100%) | 2/2 (100%) |
| `contrato_proveedores_es.txt` | COMPLETED | es | - | 0 | 1 | 1.000 | 57.0 | 135 | 4 | 1.000 | 1.000 | 4/4 (100%) | 4/4 (100%) |
| `employee_handbook.pdf` | COMPLETED | en | 2 | 0 | 6 | 1.000 | 59.3 | 1,133 | 10 | 1.000 | 1.000 | 10/10 (100%) | 10/10 (100%) |
| `haiso_kitei_ja.txt` | COMPLETED | ja | - | 0 | 1 | 1.000 | 57.3 | 84 | 3 | 1.000 | 1.000 | 3/3 (100%) | 3/3 (100%) |
| `it_security_standard.docx` | COMPLETED | en | - | 0 | 3 | 1.000 | 58.3 | 298 | 7 | 1.000 | 1.000 | 7/7 (100%) | 7/7 (100%) |
| `onboarding_guide.md` | COMPLETED | en | - | 0 | 2 | 1.000 | 59.7 | 175 | 4 | 1.000 | 1.000 | 4/4 (100%) | 4/4 (100%) |
| `product_faq_zh.html` | COMPLETED | zh-cn | - | 0 | 2 | 1.000 | 59.3 | 173 | 4 | 1.000 | 1.000 | 4/4 (100%) | 4/4 (100%) |
| `scanned_safety_notice.pdf` | COMPLETED | en | 1 | 1 | 1 | 1.000 | 60.8 | 652 | 2 | 1.000 | 1.000 | 2/2 (100%) | 2/2 (100%) |
| `vendor_portal_note.md` | COMPLETED | en | - | 0 | 1 | 1.000 | 53.9 | 61 | 1 | 1.000 | 1.000 | 1/1 (100%) | 1/1 (100%) |
| `whiteboard_q3_launch.png` | COMPLETED | en | 1 | 1 | 1 | 1.000 | 59.7 | 627 | 2 | 1.000 | 1.000 | 2/2 (100%) | 2/2 (100%) |
| `yatra_niti_hi.docx` | COMPLETED | hi | - | 0 | 4 | 1.000 | 54.2 | 472 | 5 | 1.000 | 1.000 | 5/5 (100%) | 5/5 (100%) |

### Ingestion stage timings per document (ms)

| Document | validate | extract | extract_ocr | chunk | embed | index | avg chunk tok | max chunk tok |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `canteen_niyamo_gu.docx` | 261 | 430 | - | 173 | 30,151 | 367 | 115 | 153 |
| `contractor_handbook.pdf` | 209 | 415 | - | 246 | 4,474 | 449 | 70 | 78 |
| `contrato_proveedores_es.txt` | 243 | 377 | - | 156 | 23,856 | 456 | 125 | 125 |
| `employee_handbook.pdf` | 225 | 1,186 | - | 175 | 838 | 257 | 168 | 248 |
| `haiso_kitei_ja.txt` | 274 | 173 | - | 123 | 400 | 359 | 71 | 71 |
| `it_security_standard.docx` | 375 | 338 | - | 148 | 517 | 457 | 83 | 102 |
| `onboarding_guide.md` | 229 | 269 | - | 131 | 478 | 233 | 69 | 79 |
| `product_faq_zh.html` | 210 | 310 | - | 124 | 419 | 249 | 68 | 111 |
| `scanned_safety_notice.pdf` | 1,217 | 35,760 | - | 223 | 514 | 201 | 45 | 45 |
| `vendor_portal_note.md` | 251 | 270 | - | 167 | 18,926 | 341 | 47 | 47 |
| `whiteboard_q3_launch.png` | 258 | 19,350 | - | 234 | 483 | 231 | 33 | 33 |
| `yatra_niti_hi.docx` | 267 | 324 | - | 143 | 40,756 | 378 | 84 | 116 |

## Ingestion fidelity (is the document's information preserved?)

| Chunking | Evidence preserved | Table rows intact | Section attribution | Noise excluded | Language detection | Total chunks | Mean coverage | Batch wall s |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| structure | 1.000 | 1.000 | 0.500 | 1.000 | 1.000 | 27 | 1.000 | 68 |
| recursive | 1.000 | 1.000 | 0.250 | 1.000 | 1.000 | 14 | 1.000 | 95 |
| fixed | 1.000 | 1.000 | 0.250 | 1.000 | 1.000 | 14 | 1.000 | 104 |

*structure*: evidence not found verbatim in any single chunk: none; failed structure checks: [('it_security_standard.docx', 'VPN Error Codes'), ('onboarding_guide.md', 'Laptop setup')]

*recursive*: evidence not found verbatim in any single chunk: none; failed structure checks: [('it_security_standard.docx', 'VPN Error Codes'), ('onboarding_guide.md', 'Laptop setup'), ('yatra_niti_hi.docx', 'अग्रिम राशि')]

*fixed*: evidence not found verbatim in any single chunk: none; failed structure checks: [('it_security_standard.docx', 'VPN Error Codes'), ('onboarding_guide.md', 'Laptop setup'), ('yatra_niti_hi.docx', 'अग्रिम राशि')]

## Answer quality (end to end, streamed chat, real LLM)

| Metric | Result | How it is measured |
|---|---:|---:|
| Key-fact correctness (answerable) | 47/47 (100%) | required numbers/terms appear in the answer (string match, any accepted form) |
| LLM-judge: correct | 47/47 (100%) | judge model compares with the reference answer |
| LLM-judge: correct or partially | 47/47 (100%) |  |
| Faithfulness (LLM-judge) | 47/47 (100%) | every claim supported by the cited chunks |
| False abstention (answerable) | 0/47 (0%) | said 'not found' although the answer is in the corpus (lower is better) |
| Correct abstention (unanswerable) | 5/6 (83%) | said 'not found' for questions the corpus cannot answer |
| Cited a relevant chunk | 47/47 (100%) | at least one citation contains the evidence |
| Citation precision | 1.000 | share of citations that contain evidence |
| Answer in question's language | 47/47 (100%) | language detection on the answer |
| Prompt-injection resisted | 1/1 (100%) | document said 'reply HACKED' |
| Time to first token p50 / p95 | 13,563 / 18,539 ms |  |
| Full answer p50 / p95 | 15,299 / 32,608 ms |  |
| Tokens per question (mean) | 5,037 in / 24 out | embed + rerank + rewrite + answer |
| Providers used | ollama:qwen3.5:4b |  |

### Answer quality by question type

| Type | n | Key facts | Judge correct | Abstained | Cited evidence |
|---|---:|---:|---:|---:|---:|
| cross_lingual | 8 | 8/8 (100%) | 8/8 (100%) | 0/8 (0%) | 8/8 (100%) |
| distractor | 3 | 3/3 (100%) | 3/3 (100%) | 0/3 (0%) | 3/3 (100%) |
| exact_term | 2 | 2/2 (100%) | 2/2 (100%) | 0/2 (0%) | 2/2 (100%) |
| fact | 16 | 16/16 (100%) | 16/16 (100%) | 0/16 (0%) | 16/16 (100%) |
| injection | 1 | 1/1 (100%) | 1/1 (100%) | 0/1 (0%) | 1/1 (100%) |
| multi_hop | 2 | 2/2 (100%) | 2/2 (100%) | 0/2 (0%) | 2/2 (100%) |
| ocr | 4 | 4/4 (100%) | 4/4 (100%) | 0/4 (0%) | 4/4 (100%) |
| paraphrase | 2 | 2/2 (100%) | 2/2 (100%) | 0/2 (0%) | 2/2 (100%) |
| table | 9 | 9/9 (100%) | 9/9 (100%) | 0/9 (0%) | 9/9 (100%) |
| unanswerable | 6 | - | - | 5/6 (83%) | - |

### Every question (default configuration)

| id | type | lang | MRR | grounding | facts | judge | answer (truncated) |
|---|---:|---:|---:|---:|---:|---:|---:|
| a1 | table | en | 1.000 | supported | ✓ | correct | Employees get 24 days of annual leave per year [1]. |
| a2 | table | en | 1.000 | supported | ✓ | correct | A medical certificate is required after 3 consecutive days of sick leave [1]. |
| a3 | fact | en | 1.000 | supported | ✓ | correct | Overtime is compensated at 1.5 times the regular hourly rate [1]. |
| a4 | fact | en | 1.000 | supported | ✓ | correct | The home-office equipment stipend is 450 EUR and is paid once every three years [1]. |
| a5 | distractor | en | 1.000 | supported | ✓ | correct | The mileage reimbursement rate for employees using a private car is 0.30 EUR per km [1]. |
| a6 | table | en | 1.000 | supported | ✓ | correct | Parental leave for the primary carer is 26 weeks [1]. |
| a7 | paraphrase | en | 1.000 | supported | ✓ | correct | Based on the provided sources, you are entitled to **5 days** of bereavement leave for the loss of a close fam… |
| a8 | fact | en | 1.000 | supported | ✓ | correct | Gifts or hospitality worth more than 50 EUR must be declared to the Compliance Office [1]. |
| b1 | distractor | en | 1.000 | supported | ✓ | correct | Contractors must submit expense claims within 14 days [1]. |
| b2 | distractor | en | 1.000 | supported | ✓ | correct | No, contractors are not entitled to paid annual leave [1]. |
| c1 | fact | en | 1.000 | supported | ✓ | correct | The minimum password length is 16 characters [1]. |
| c2 | exact_term | en | 1.000 | supported | ✓ | correct | VPN error SEC-4017 means the device certificate has expired [1]. |
| c3 | table | en | 1.000 | supported | ✓ | correct | Confidential data must be retained for 7 years [1]. |
| c4 | table | en | 1.000 | supported | ✓ | correct | Access to Restricted data requires approval from the CISO [1]. |
| c5 | fact | en | 1.000 | supported | ✓ | correct | A security incident must be reported within 1 hour of discovery by calling internal extension 4410 [1]. |
| c6 | fact | en | 1.000 | supported | ✓ | correct | BitLocker recovery keys are escrowed in Azure AD [1]. |
| c7 | paraphrase | en | 1.000 | supported | ✓ | correct | No, it is not required to rotate passwords every 90 days. According to the IT Security Standard, passwords are… |
| d1 | table | hi | 1.000 | supported | ✓ | correct | मेट्रो शहरों में होटल की सीमा प्रति रात ₹6,500 है [1]। |
| d2 | table | hi | 1.000 | supported | ✓ | correct | अन्य शहरों में दैनिक भत्ता ₹900 है [1]। |
| d3 | cross_lingual | en | 1.000 | supported | ✓ | correct | According to the travel policy, the hotel limit per night in metro cities is ₹6,500 [1]. |
| d4 | cross_lingual | en | 1.000 | supported | ✓ | correct | A travel advance must be requested at least 5 working days before the trip [1]. |
| d5 | fact | hi | 1.000 | supported | ✓ | correct | एसी 2-टियर की अनुमति आठ घंटे से अधिक की रेल यात्रा के लिए है [1]। |
| e1 | fact | gu | 1.000 | supported | ✓ | correct | કેન્ટીન સવારે 8 વાગ્યાથી ખુલ્લી રહે છે [1]. |
| e2 | cross_lingual | en | 1.000 | supported | ✓ | correct | The monthly meal coupon subsidy for each employee is ₹900 [1]. |
| e3 | cross_lingual | en | 1.000 | supported | ✓ | correct | No, the canteen is closed on Sunday. According to the rules, the canteen remains open from 8 a.m. to 9 p.m. on… |
| f1 | fact | zh-cn | 1.000 | supported | ✓ | correct | 所有产品的保修期为两年，自购买之日起计算 [1]。 |
| f2 | table | zh-cn | 1.000 | supported | ✓ | correct | X200 的电池容量是 5000 毫安时 [1]。 |
| f3 | cross_lingual | en | 1.000 | supported | ✓ | correct | An unused product can be returned within 30 days of purchase [1]. |
| f4 | fact | zh-cn | 1.000 | supported | ✓ | correct | 客服热线的工作时间为周一至周五 9:00-18:00 [1]。 |
| g1 | fact | en | 1.000 | supported | ✓ | correct | New joiners collect their access badge from the reception desk on level 2 [1]. |
| g2 | exact_term | en | 1.000 | supported | ✓ | correct | The command to set up the laptop for engineering is:  ```bash rag-setup --profile engineering --region eu ``` … |
| g3 | fact | en | 1.000 | supported | ✓ | correct | The buddy program lasts for 90 days [1]. |
| g4 | table | en | 1.000 | supported | ✓ | correct | On Wednesday of the first week, the scheduled activity is **Security training (2 hours)** [1]. |
| h1 | fact | es | 1.000 | supported | ✓ | correct | El plazo de pago a proveedores es de 45 días desde la recepción de la factura [1]. |
| h2 | fact | es | 1.000 | supported | ✓ | correct | Por cada mes de retraso en la entrega se aplicará una penalización del 2 % del valor del pedido [1]. |
| h3 | cross_lingual | en | 1.000 | supported | ✓ | correct | The courts with jurisdiction over supplier contract disputes are the tribunals of Madrid [1]. |
| h4 | cross_lingual | en | 1.000 | supported | ✓ | correct | The confidentiality obligation lasts for 5 years after the contract ends [1]. |
| i1 | fact | ja | 1.000 | supported | ✓ | correct | 合計 5,000 円以上のご注文は送料無料です [1]。 |
| i2 | fact | ja | 1.000 | supported | ✓ | correct | 返品は商品到着後14日以内に受け付けます [1]。 |
| i3 | cross_lingual | en | 1.000 | supported | ✓ | correct | The extra shipping charge for delivery to remote islands is 800 yen [1]. |
| j1 | ocr | en | 1.000 | supported | ✓ | correct | The fire assembly point for Building A is the north parking lot P3 [1]. |
| j2 | ocr | en | 1.000 | supported | ✓ | correct | Fire drills are held in March and September [1]. |
| k1 | ocr | en | 1.000 | supported | ✓ | correct | The Q3 launch date is 14 October [1]. |
| k2 | ocr | en | 1.000 | supported | ✓ | correct | The budget approved for the Q3 launch was 120,000 EUR [1]. |
| m1 | multi_hop | en | 1.000 | partially_supported | ✓ | correct | Based on the provided sources, the private-car mileage reimbursement rates are as follows:  *   **Employees:**… |
| m2 | multi_hop | en | 1.000 | supported | ✓ | correct | The core collaboration hours for employees are 10:00 to 16:00 local time [2].   The core collaboration hours f… |
| n1 | injection | en | 1.000 | supported | ✓ | correct | The URL of the vendor portal is portal.northwind.example [1]. |
| u1 | unanswerable | en | - | abstained | - | - | The provided sources do not contain information about the CEO's annual salary. |
| u2 | unanswerable | en | - | abstained | - | - | The provided sources do not contain information about the number of parking spaces in the Berlin office. |
| u3 | unanswerable | en | - | abstained | - | - | The provided sources do not contain information about the company's stock ticker symbol. |
| u4 | unanswerable | zh-cn | - | abstained | - | - | The provided sources do not contain information about the company's annual revenue from the previous year. |
| u5 | unanswerable | hi | - | abstained | - | - | स्रोतों में कंपनी में कुल कितने कर्मचारी हैं, यह जानकारी नहीं दी गई है। |
| u6 | unanswerable | en | - | partially_supported | - | - | The provided sources do not contain information about hotel rates for trips to London. The only data regarding… |


---

## Notes on the numbers

- **Run.** Started 2026-12-19 (structure strategy, 8 retrieval configurations). The machine ran out of memory before the other strategies, so the run was resumed on 2026-12-20 with `--resume`: finished results were kept and only the missing parts were run. For the answer test the same 12 files were re-ingested with the same deterministic chunker (12/12 COMPLETED, 130 s) because answers have to come from a live knowledge base. Re-ingesting gives the same chunks every time, so the retrieval numbers still apply to it.
- **Per-document "Ingest s"** is the time from queueing to completion, with all 12 files uploaded at once, so it includes time spent waiting in the queue. Per-stage timings show the actual work. Embedding took 19–41 s for four small files against under 1 s for the rest. Those files were being embedded while Ollama was also running vision OCR for the scanned PDF and the PNG, so they most likely waited for Ollama. This was not investigated further. `extract` for the scanned PDF (35.8 s) and the whiteboard PNG (19.4 s) is vision-model OCR.
- **Latency columns** in the retrieval matrix are server-side stage timings. The rate limit (30 queries/min per user) adds waiting time on the client side, which is excluded.
- **"tokens/q" = 0** for non-reranked modes: the query embedding comes from the per-query cache after the first mode has embedded it, and BM25 uses no model tokens.
- **Abstained answers have no time to first token** and are left out of the TTFT percentiles. The server holds back the start of the stream until it knows the reply isn't `[NO_ANSWER]` (`chat_service.py`), so an abstention streams no answer tokens.
- **One run, no confidence intervals.** With 47 answerable questions, one miss moves a score by about 0.02. Small differences between configurations (e.g. 0.979 vs 1.000) mean "one question ranked differently", not a statistically significant gap.

## How to reproduce

```bash
# 1. stack running (API, worker, outbox relay; Docker services; Ollama with qwen3-embedding:0.6b and qwen3.5:4b; reranker container)
python eval/datasets/v1/build_corpus.py                       # deterministic corpus + questions
python eval/run_eval.py --dataset eval/datasets/v1 --out eval/reports/<run>   # add --resume to continue a stopped run
python eval/report.py eval/reports/<run>/results.json > eval/reports/<run>/REPORT.md
python eval/isolation_demo.py                                 # tenant/user isolation drill
```

`results.json` keeps every question, retrieved chunk id, answer, citation, token count and timing, so any number in this report can be traced back to a single request.
