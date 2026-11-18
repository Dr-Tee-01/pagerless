"""Embeddings (step 7.2): text → 768 numbers, so that "close in meaning" becomes "close in space".

Gemini's embedding model over REST (same key and provider as the agent, ADR-0018; the key goes in a header).
taskType matters: documents and queries are embedded slightly differently (RETRIEVAL_DOCUMENT vs
RETRIEVAL_QUERY), which improves search. Vectors are L2-normalised, so cosine similarity = dot product.
"""

import os

import httpx2
import numpy as np

from pagerless.llm import load_dotenv

MODEL = os.getenv("EMBED_MODEL", "gemini-embedding-2")
DIMS = 768
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:batchEmbedContents"


def embed(texts: list[str], task: str = "RETRIEVAL_DOCUMENT", transport=None) -> np.ndarray:
    load_dotenv()
    out = []
    with httpx2.Client(timeout=60, transport=transport) as c:
        for i in range(0, len(texts), 50):                       # the API takes batches
            body = {"requests": [{"model": f"models/{MODEL}", "content": {"parts": [{"text": t}]},
                                  "taskType": task, "outputDimensionality": DIMS} for t in texts[i:i + 50]]}
            r = c.post(URL, headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, json=body)
            if r.status_code != 200:
                raise RuntimeError(f"embedding failed: HTTP {r.status_code} {r.text[:200]}")
            out += [e["values"] for e in r.json()["embeddings"]]
    v = np.array(out, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)
