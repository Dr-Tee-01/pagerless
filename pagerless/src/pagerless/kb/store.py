"""The knowledge base (step 7.2): runbook chunks (and, optionally, the agent's own past reports) with
their embeddings, in MongoDB; search = cosine similarity over all vectors in Python.

Why not $vectorSearch: our MongoDB 8.0 Community has no vector index (Atlas, or 8.2 + mongot). For a few
hundred chunks, a brute-force dot product over a numpy matrix takes well under a millisecond.

SAFETY: the agent's process must never reach the answer key (sre_bench, in the cluster's MongoDB,
port-forwarded on 27028, formerly 27018). This client only accepts database `pagerless_kb` on the LOCAL compose MongoDB.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

import numpy as np
from pymongo import MongoClient

from pagerless.kb.embed import embed

DB = "pagerless_kb"
RUNBOOKS = Path(__file__).resolve().parents[3] / "runbooks"


def _client() -> MongoClient:
    url = os.getenv("KB_MONGO_URL", "mongodb://localhost:27017")
    if ":27018" in url or ":27028" in url or "sre_bench" in url:
        raise PermissionError("the knowledge base must not use the answer key's MongoDB (27028, formerly 27018 / sre_bench)")
    return MongoClient(url, serverSelectionTimeoutMS=2000)


def chunks(path: Path) -> list[dict]:
    """One chunk per '## ' section, prefixed with the file's title so it stands on its own."""
    text = path.read_text()
    title = re.search(r"^# (.+)$", text, re.M).group(1)
    out = []
    for sec in re.split(r"^## ", text, flags=re.M)[1:]:
        head, _, body = sec.partition("\n")
        out.append({"_id": f"{path.stem}#{head.strip()}", "kind": "runbook", "source": path.name,
                    "title": f"{title} — {head.strip()}", "text": f"{title} — {head.strip()}\n{body.strip()}"})
    return out


def index_runbooks(log=print) -> int:
    docs = [c for p in sorted(RUNBOOKS.glob("*.md")) if p.name != "README.md" for c in chunks(p)]
    with _client() as m:
        col = m[DB]["chunks"]
        have = {d["_id"]: d.get("hash") for d in col.find({"kind": "runbook"}, {"hash": 1})}
        todo = [d for d in docs if have.get(d["_id"]) != hashlib.sha256(d["text"].encode()).hexdigest()]
        if todo:
            vecs = embed([d["text"] for d in todo])
            for d, v in zip(todo, vecs):
                col.replace_one({"_id": d["_id"]}, {**d, "hash": hashlib.sha256(d["text"].encode()).hexdigest(),
                                                    "vector": v.tolist()}, upsert=True)
        gone = set(have) - {d["_id"] for d in docs}
        if gone:
            col.delete_many({"_id": {"$in": sorted(gone)}})
    log(f"runbooks: {len(docs)} chunks, {len(todo)} (re)embedded, {len(gone)} removed")
    return len(docs)


def add_report(investigation: dict) -> str:
    """Remember a past investigation as an 'incident' chunk: the AGENT'S OWN conclusion (never the answer
    key), clearly labelled as unverified, so a later investigation can say "this looked like…"."""
    r = investigation.get("report") or {}
    when = investigation.get("started_at") or investigation.get("finished_at") or "unknown time"
    text = (f"Past incident ({when}). Alert: {investigation.get('alert', '?')}\n"
            f"The agent's own conclusion (not verified): {r.get('fault_type')} in {r.get('root_cause_service')} "
            f"({r.get('root_cause_component')}), confidence {r.get('confidence')}.\n"
            f"Summary: {r.get('summary', '')}\nEvidence: " + "; ".join(r.get("evidence", [])[:4]))
    doc_id = "incident#" + hashlib.sha256(text.encode()).hexdigest()[:12]
    with _client() as m:
        m[DB]["chunks"].replace_one({"_id": doc_id}, {"_id": doc_id, "kind": "incident", "source": "past investigation",
                                                      "title": f"Past incident: {investigation.get('alert', '?')[:80]}",
                                                      "text": text, "vector": embed([text])[0].tolist()}, upsert=True)
    return doc_id


def add_postmortem(incident_id: str, alert: str, text: str) -> str:
    """Step 8.4: a postmortem's short version, as a 'postmortem' chunk (one per incident, replaced if rewritten).
    Like 'incident' chunks it is Pagerless's own account, never the answer key, and OFF during evals."""
    doc_id = f"postmortem#{incident_id}"
    with _client() as m:
        m[DB]["chunks"].replace_one({"_id": doc_id}, {"_id": doc_id, "kind": "postmortem", "source": "postmortem",
                                                      "title": f"Postmortem: {alert[:80]}", "text": text,
                                                      "vector": embed([text])[0].tolist()}, upsert=True)
    return doc_id


def search(query: str, k: int = 3, kinds: tuple[str, ...] | None = None) -> list[dict]:
    kinds = kinds or tuple(os.getenv("KB_KINDS", "runbook,incident,postmortem").split(","))
    with _client() as m:
        docs = list(m[DB]["chunks"].find({"kind": {"$in": list(kinds)}}, {"hash": 0}))
    if not docs:
        return []
    M = np.array([d["vector"] for d in docs], dtype=np.float32)
    q = embed([query], task="RETRIEVAL_QUERY")[0]
    scores = M @ q
    top = np.argsort(-scores)[:k]
    return [{"title": docs[i]["title"], "kind": docs[i]["kind"], "source": docs[i]["source"],
             "score": round(float(scores[i]), 3), "text": docs[i]["text"][:900]} for i in top]
