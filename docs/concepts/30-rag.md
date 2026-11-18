# 30 — RAG: embeddings, chunking, vector search, and not leaking the answers

## In one sentence
**Retrieval-augmented generation** (RAG) means: before (or while) the model reasons, **retrieve** the most relevant pieces of your own knowledge (runbooks, past incidents) by meaning, and put them in front of it, so it doesn't have to know everything from training.

## Analogy: an open-book exam
| RAG | Open-book exam |
|---|---|
| Runbooks, past incidents | The textbook and your old notes |
| Chunks | Pages / sections (small enough to read in one go) |
| Embedding | A "fingerprint of meaning" for each page |
| Vector search | Finding the pages whose fingerprint is closest to your question |
| top-k = 3 | Reading the 3 best pages, not the whole book |
| Putting answers to THIS exam in the book | Cheating (and you learn nothing) |

## How it works (pagerless/kb/)
1. **Write** runbooks: general operational knowledge (what a 502 means, how to read Redis errors, when a release is a suspect). 9 files, 23 sections.
2. **Chunk** by `##` section, each prefixed with its file title so it stands on its own.
3. **Embed** each chunk with Gemini's embedding model (768 numbers, `taskType` RETRIEVAL_DOCUMENT; queries use RETRIEVAL_QUERY). Normalised vectors → cosine similarity = dot product. Only changed sections are re-embedded (content hash).
4. **Store** in MongoDB (`pagerless_kb.chunks` on the local compose Mongo: text, source, vector).
5. **Search**: embed the question, dot product against all vectors (numpy), return the top 3. MongoDB 8.0 Community has no vector index (`$vectorSearch` is Atlas, or 8.2 + mongot); for a few hundred chunks brute force takes < 1 ms.
6. **Tool**: `search_knowledge(query)`, described to the model as *background knowledge, not evidence*.
7. **Past incidents** (optional): `python -m pagerless.kb add-report` stores the agent's OWN past conclusion, labelled unverified.

### Example
"cart returns 503 and logs Timeout connecting to redis" → *Redis — Reading the error text* (0.805), *Redis — Is Redis itself healthy?* (0.804). "pods keep restarting with exit code 137" → *Pods crashing — Read the reason* (0.847).

## Not leaking the answers
- Runbooks hold **general** knowledge, never scenario names or "symptom X = fault Y" for the eval's exact faults (a test checks for scenario words).
- Past incidents store the agent's conclusions, never the answer key; during the eval they're **off** (`KB_KINDS=runbook`), otherwise run 7 could copy run 1's answer for the same scenario (memorisation, not diagnosis).
- The knowledge-base client only talks to `pagerless_kb` on the local Mongo and refuses the answer key's database (port 27018, `sre_bench`).

## Common mistakes
- Chunks too big (the relevant sentence drowns) or too small (no context).
- Treating retrieved text as evidence about *this* incident.
- Embedding documents and queries the same way when the model supports task types.
- Measuring a RAG system on questions whose answers you put in the corpus.

## Interview questions
1. Why chunk documents instead of embedding whole files?
2. Why can't the eval's past investigations go into the knowledge base during the eval?
3. When is brute-force vector search fine, and when do you need an index?

<details><summary>Answers</summary>

1. A whole-file embedding averages many topics, so a specific question matches weakly; small, self-contained sections match precisely and fit in the model's context.
2. The eval repeats scenarios: a later run would retrieve an earlier run's conclusion for the same fault and copy it. Accuracy would then measure memory, not diagnosis.
3. Brute force (a dot product against every vector) is fine up to roughly tens of thousands of vectors; beyond that, approximate-nearest-neighbour indexes (HNSW, IVF) such as MongoDB Atlas `$vectorSearch` keep search fast.
</details>
