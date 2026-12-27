"""Сравнение выдачи по документам и нумерованным пунктам на одном наборе запросов."""

import json
import os
import re
import sys
from pathlib import Path
from time import perf_counter

from chat import read_config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from src.rag import create_rag  # noqa: E402


def measure(case, rag, mode):
    query = " ".join([h["text"] for h in case["history"] if h["role"] == "client"]
                     + [case["question"] or ""]).strip()
    start = perf_counter()
    hits = rag.retrieve(query) if mode == "vector" else rag.retrieve(query, mode=mode)
    sources = [hit.source for hit in hits]
    refs = {ref.partition("#")[0] for ref in case["referenced_documents"]}
    clauses = [ref.split("#", 1) for ref in case["referenced_documents"]
               if re.search(r"#\d+(?:\.\d+)*$", ref)]
    found = sum(any(hit.source == doc and re.search(
        rf"(?m)^#{{2,6}}\s+{re.escape(num)}(?:\.|\s|$)", hit.text) for hit in hits)
        for doc, num in clauses)
    return dict(id=case["id"], recall=len(refs.intersection(sources))/len(refs),
                rr=next((1/i for i, s in enumerate(sources, 1) if s in refs), 0),
                found=found, clauses=len(clauses), seconds=perf_counter()-start,
                chars=sum(len(hit.text) for hit in hits),
                hits=[(hit.source, hit.chunk_index) for hit in hits])


if __name__ == "__main__":
    for key, value in read_config(ROOT / ".env").items():
        if key.startswith("RAG_") and value:
            os.environ.setdefault(key, value)
    rag = create_rag()
    data = ROOT / "data/downloaded/data/qa/qa.jsonl"
    with Path(sys.argv[2]).open("x", encoding="utf8") as output:
        for line in data.read_text("utf-8-sig").splitlines():
            case = json.loads(line)
            if case["referenced_documents"]:
                print(json.dumps(measure(case, rag, sys.argv[1])), file=output, flush=True)
