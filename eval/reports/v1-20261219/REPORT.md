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
