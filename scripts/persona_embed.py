# -*- coding: utf-8 -*-
"""Offline embedding channel for hybrid card retrieval.

The retriever's lexical BM25 cannot match a paraphrase that shares no 2-gram
with the official card ("母亲教了她什么" vs "身为科学家的母亲给予启蒙").
This module adds a small, fully local semantic channel:

* preferred model: ``Qwen/Qwen3-Embedding-0.6B`` (last-token pooling);
* fallback: ``BAAI/bge-base-zh-v1.5`` (CLS pooling), already in the cache;
* card vectors are computed once and cached under ``data/persona/embed_cache``;
* if torch/transformers or the model files are unavailable, every public
  function degrades to ``None`` and callers keep the lexical path.  The chat
  server must keep working on a machine without the embedding model.
"""
import hashlib
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "persona" / "embed_cache"
HF_CACHE = Path(os.environ.get("HF_HOME", r"H:\ai\hf-cache"))
QINSTR = ("Instruct: Given a web search query, retrieve relevant passages "
          "that answer the query\nQuery: ")

# (label, repo folder, pooling, query instruction)
_REGISTRY = (
    ("bge-base-zh-v1.5", "models--BAAI--bge-base-zh-v1.5", "cls", ""),
    ("qwen3-embedding-0.6b", "models--Qwen--Qwen3-Embedding-0.6B", "last", QINSTR),
)

_LOCK = threading.Lock()
_MODEL = None
_TOKENIZER = None
_SPEC = None
_FAILED = False


def _snapshot(repo):
    root = HF_CACHE / "hub" / repo / "snapshots"
    snapshots = sorted(root.glob("*")) if root.is_dir() else []
    for snapshot in reversed(snapshots):
        if (snapshot / "config.json").exists():
            return snapshot
    return None


def _all_specs():
    specs = []
    override = os.environ.get("PERSONA_EMBED_MODEL", "").strip()
    if override:
        path = Path(override)
        if (path / "config.json").exists():
            specs.append(("override", path, "cls", ""))
        return specs
    for label, repo, pooling, instruction in _REGISTRY:
        path = _snapshot(repo)
        if path is not None:
            specs.append((label, path, pooling, instruction))
    return specs


def model_spec():
    """Return ``(label, path, pooling, instruction)`` for the best local model."""
    specs = _all_specs()
    return specs[0] if specs else None


def model_name():
    spec = _SPEC or model_spec()
    return spec[0] if spec else ""


def _load():
    global _MODEL, _TOKENIZER, _SPEC, _FAILED
    if _MODEL is not None:
        return True
    if _FAILED:
        return False
    with _LOCK:
        if _MODEL is not None:
            return True
        if _FAILED:
            return False
        specs = _all_specs()
        if not specs:
            _FAILED = True
            return False
        for label, path, pooling, instruction in specs:
            try:
                import torch  # noqa: F401
                from transformers import AutoModel, AutoTokenizer
                tokenizer = AutoTokenizer.from_pretrained(str(path), local_files_only=True)
                if pooling == "last":
                    tokenizer.padding_side = "left"
                model = AutoModel.from_pretrained(str(path), local_files_only=True)
                model.eval()
                _TOKENIZER, _MODEL = tokenizer, model
                _SPEC = (label, path, pooling, instruction)
                return True
            except Exception:
                continue
        _FAILED = True
        _MODEL = None
        _TOKENIZER = None
        return False


def available():
    return _load()


def _encode(texts):
    import torch

    spec = _SPEC
    pooling = spec[2] if spec else "cls"
    vectors = []
    with torch.inference_mode():
        for start in range(0, len(texts), 16):
            batch = list(texts[start:start + 16])
            encoded = _TOKENIZER(batch, padding=True, truncation=True,
                                 max_length=512, return_tensors="pt")
            output = _MODEL(**encoded)
            hidden = output.last_hidden_state
            if pooling == "last":
                mask = encoded["attention_mask"]
                index = mask.sum(dim=1) - 1
                index = index.clamp(min=0)
                pooled = hidden[torch.arange(hidden.size(0)), index]
            else:
                pooled = hidden[:, 0]
            pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
            vectors.append(pooled.float().cpu().numpy())
    import numpy as np
    return np.concatenate(vectors, axis=0) if vectors else np.zeros((0, 0), "float32")


def _cache_key(cards):
    digest = hashlib.sha1()
    for card in cards:
        digest.update(str(card.get("id", "")).encode("utf-8"))
        digest.update(b"\x00")
        digest.update(str(card.get("text", "")).encode("utf-8"))
        digest.update(b"\x01")
    return digest.hexdigest()[:16]


def card_vectors(cards):
    """Return an ``(n_cards, dim)`` matrix, or ``None`` when unavailable."""
    if not cards or not _load():
        return None
    import numpy as np
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    label = _SPEC[0]
    cache = CACHE_DIR / ("cards-%s-%s.npz" % (label, _cache_key(cards)))
    if cache.exists():
        try:
            with np.load(cache) as data:
                matrix = data["vectors"]
            if matrix.shape[0] == len(cards):
                return matrix
        except Exception:
            pass
    try:
        matrix = _encode([str(card.get("title", "")) + "。" + str(card.get("text", ""))
                          for card in cards])
    except Exception:
        return None
    try:
        np.savez_compressed(cache, vectors=matrix)
        meta = cache.with_suffix(".json")
        meta.write_text(json.dumps({"model": label, "n": len(cards),
                                    "dim": int(matrix.shape[1])},
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return matrix


def query_vector(text):
    if not _load():
        return None
    instruction = _SPEC[3] if _SPEC else ""
    try:
        return _encode([instruction + str(text or "")])[0]
    except Exception:
        return None
