"""r208: rank her story sentences by meaning for a family / own-past turn.

Used only when no story sentence shares a topic word with the question
(「吵架」 against 「争执」).  The similarity cannot tell an answerable question
from one the story does not cover (r208w: 0.47 against 0.46), so callers treat
the result as candidates, never as proof that the answer is there.

The embedding model is the one the card retrieval already loads.  Without it
``rank`` returns ``[]`` and the caller keeps the word-based choice.
"""
import threading

_LOCK = threading.Lock()
_CACHE = {}  # tuple(story lines) -> (indices, matrix)


def _statements(story):
    return [i for i, line in enumerate(story)
            if not line.rstrip("」』”").endswith(("？", "?"))]


def rank(question, story, top=3, embedder=None):
    """Indices of the ``top`` closest story sentences, best first."""
    try:
        if embedder is None:
            import persona_embed as embedder
            if not embedder.available():
                return []
        key = tuple(story)
        with _LOCK:
            if key not in _CACHE:
                index = _statements(story)
                if not index:
                    return []
                matrix = embedder._encode([story[i] for i in index])
                _CACHE.clear()  # one story per process
                _CACHE[key] = (index, matrix)
            index, matrix = _CACHE[key]
        vector = embedder.query_vector(question)
        if vector is None:
            return []
        scores = matrix @ vector
        order = sorted(range(len(index)), key=lambda k: -float(scores[k]))
        return [index[k] for k in order[:top]]
    except Exception as exc:  # ranking trouble must not end the turn
        print("[往事语义] 排序失败，改用词面结果：%s" % str(exc)[:120])
        return []
