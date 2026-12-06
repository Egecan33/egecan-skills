#!/usr/bin/env python3
"""Find the catalog skill that fits a task: hybrid lexical retrieval, no dependencies.

Three rankers score every skill and reciprocal rank fusion combines them:

  head   BM25 over the skill name, description and catalog hints
  body   BM25 over the SKILL.md instructions
  chars  TF-IDF cosine over character 4-grams (typos, inflection, suffixes)

The result is a short candidate list for the calling agent to judge. The script
is a recall step, not a classifier: `confident` is advisory and only reports how
much of the query's vocabulary the top candidate actually contains.

Reads local files only. No network, no subprocess, no writes, no model calls.
It does not understand meaning: a query that shares no words (or word pieces)
with a skill will not find it.

Exit codes: 0 candidates printed (possibly none), 2 unusable input: an empty
task, a --catalog path that holds no skills, or a catalog.json or SKILL.md
that cannot be read. An explicit --catalog is never replaced by a fallback.
"""

from __future__ import annotations

import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import re
import sys
import unicodedata

ROUTER = "skill-router"
K1, B = 1.2, 0.75
RRF_K = 60
WEIGHTS = {"head": 1.0, "body": 0.25, "chars": 1.0}
CONFIDENT_COVERAGE = 0.25
STOP = frozenset(
    """a an and are as at be but by can do does for from has have how i if in into is it its
    me my no not of on or our so than that the their then there these this to up use using
    was we what when which who why will with you your
    bir bu da de ve ile icin ne gibi mi mu ben biz cok daha en her ama veya ya su nasil neden""".split()
)
RAW = re.compile(r"[^\W_]+")
CAMEL = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|[0-9]+")
DOTLESS = str.maketrans({"ı": "i", "İ": "i"})


def fold(text: str) -> str:
    """Lowercase and strip diacritics so `çalışmıyor` and `calismiyor` match."""
    text = unicodedata.normalize("NFKD", text.translate(DOTLESS).lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def stem(token: str) -> str:
    """A few suffix rules. Deliberately small; the character ranker covers the rest."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 4 and token.endswith(("xes", "ches", "shes", "sses")):
        return token[:-2]
    if len(token) > 5 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 4 and token.endswith("ed"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def tokens(text: str) -> list[str]:
    """Word tokens, plus the parts of CamelCase identifiers such as CrashLoopBackOff."""
    out = []
    for raw in RAW.findall(text):
        parts = [raw]
        if raw.isascii():
            pieces = CAMEL.findall(raw)
            if len(pieces) > 1:
                parts += pieces
        for part in parts:
            token = fold(part)
            if len(token) >= 2 and token not in STOP:
                out.append(stem(token))
    return out


def grams(toks: list[str], n: int = 4) -> list[str]:
    out = []
    for token in toks:
        padded = f"<{token}>"
        out.extend(padded[i:i + n] for i in range(max(1, len(padded) - n + 1)))
    return out


class BM25:
    """Okapi BM25 with the non-negative idf ln(1 + (N - n + 0.5) / (n + 0.5))."""

    def __init__(self, docs: list[list[str]]):
        self.tf = [Counter(doc) for doc in docs]
        self.length = [len(doc) for doc in docs]
        self.average = (sum(self.length) / len(docs)) or 1.0
        df = Counter(term for tf in self.tf for term in tf)
        count = len(docs)
        self.idf = {t: math.log(1 + (count - n + 0.5) / (n + 0.5)) for t, n in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        terms = sorted(set(query))
        out = []
        for tf, length in zip(self.tf, self.length):
            score = 0.0
            for term in terms:
                freq = tf.get(term, 0)
                if freq:
                    norm = freq + K1 * (1 - B + B * length / self.average)
                    score += self.idf[term] * freq * (K1 + 1) / norm
            out.append(score)
        return out


class CharIndex:
    """Cosine similarity over sublinear TF-IDF of character 4-grams."""

    def __init__(self, docs: list[list[str]]):
        counts = [Counter(grams(doc)) for doc in docs]
        df = Counter(gram for count in counts for gram in count)
        total = len(docs)
        self.idf = {g: math.log((1 + total) / (1 + n)) + 1 for g, n in df.items()}
        self.vectors = [self._unit(count) for count in counts]

    def _unit(self, count: Counter) -> dict[str, float]:
        vector = {g: (1 + math.log(f)) * self.idf[g] for g, f in count.items() if g in self.idf}
        norm = math.sqrt(sum(v * v for v in vector.values())) or 1.0
        return {g: v / norm for g, v in vector.items()}

    def scores(self, query: list[str]) -> list[float]:
        vector = self._unit(Counter(grams(query)))
        return [sum(v * doc.get(g, 0.0) for g, v in vector.items()) for doc in self.vectors]


def split_skill(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return {}, text
    end = lines.index("---", 1)
    fields = {}
    for line in lines[1:end]:
        key, _, value = line.partition(": ")
        fields[key.strip()] = value.strip()
    return fields, "\n".join(lines[end + 1:])


class CatalogError(Exception):
    pass


def has_skills(candidate) -> bool:
    try:
        return len(list(Path(candidate).glob("*/SKILL.md"))) > 1
    except (OSError, ValueError):
        return False


def find_catalog(explicit: str | None) -> Path | None:
    """The skills directory: --catalog, else EGECAN_SKILLS_DIR, else this file's siblings.
    A path given with --catalog is used or refused, never silently replaced."""
    if explicit is not None:
        return Path(explicit).resolve() if has_skills(explicit) else None
    for candidate in (os.environ.get("EGECAN_SKILLS_DIR"), Path(__file__).resolve().parents[2]):
        if candidate and has_skills(candidate):
            return Path(candidate).resolve()
    return None


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise CatalogError(f"cannot read {path}: {type(error).__name__}")


def load(catalog: Path) -> list[dict]:
    """Every skill except the router, with its pack and hints when catalog.json is present."""
    packs, hints = {}, {}
    manifest = catalog.parent / "catalog.json"
    if manifest.is_file():
        try:
            data = json.loads(read(manifest))
        except (json.JSONDecodeError, RecursionError) as error:
            raise CatalogError(f"{manifest} is not usable JSON: {type(error).__name__}")
        hints = data.get("hints", {}) if isinstance(data, dict) else None
        listed = data.get("packs", {}) if isinstance(data, dict) else None
        if not isinstance(hints, dict) or not isinstance(listed, dict):
            raise CatalogError(f"{manifest} must be an object whose packs and hints are objects")
        for pack, info in listed.items():
            names = info.get("skills", []) if isinstance(info, dict) else None
            if not isinstance(names, list):
                raise CatalogError(f"{manifest}: pack {pack} must be an object with a skills list")
            for name in names:
                packs[str(name)] = pack
        for name, words in hints.items():
            if not isinstance(words, list) or not all(isinstance(word, str) for word in words):
                raise CatalogError(f"{manifest}: hints for {name} must be a list of strings")
    skills = []
    for path in sorted(catalog.glob("*/SKILL.md")):
        fields, body = split_skill(read(path))
        name = fields.get("name", path.parent.name)
        if name == ROUTER:
            continue
        head = " ".join([name.replace("-", " ")] * 2 + [fields.get("description", "")] + hints.get(name, []))
        skills.append({"skill": name, "pack": packs.get(name), "path": str(path),
                       "description": fields.get("description", ""),
                       "head": tokens(head), "body": tokens(body)})
    return skills


class Router:
    def __init__(self, skills: list[dict]):
        self.skills = skills
        self.rankers = {
            "head": BM25([s["head"] for s in skills]),
            "body": BM25([s["body"] for s in skills]),
            "chars": CharIndex([s["head"] for s in skills]),
        }
        self.everything = BM25([s["head"] + s["body"] for s in skills])
        self.vocab = [set(s["head"]) | set(s["body"]) for s in skills]

    def coverage(self, query: list[str], index: int) -> float:
        """Share of the query's idf weight found in a skill. Unknown words count against it."""
        terms = set(query)
        if not terms:
            return 0.0
        ceiling = max(self.everything.idf.values(), default=1.0)
        weight = {t: self.everything.idf.get(t, ceiling) for t in terms}
        return sum(w for t, w in weight.items() if t in self.vocab[index]) / sum(weight.values())

    def search(self, text: str, top: int = 3) -> dict:
        query = tokens(text)
        fused = [0.0] * len(self.skills)
        places = [{} for _ in self.skills]
        for leg, ranker in self.rankers.items():
            scores = ranker.scores(query)
            order = sorted((i for i, s in enumerate(scores) if s > 0),
                           key=lambda i: (-scores[i], self.skills[i]["skill"]))
            for rank, index in enumerate(order, 1):
                fused[index] += WEIGHTS[leg] / (RRF_K + rank)
                places[index][leg] = rank
        order = sorted((i for i, s in enumerate(fused) if s > 0),
                       key=lambda i: (-fused[i], self.skills[i]["skill"]))
        candidates = [{"skill": self.skills[i]["skill"], "pack": self.skills[i]["pack"],
                       "score": round(fused[i], 5), "ranks": places[i],
                       "description": self.skills[i]["description"], "path": self.skills[i]["path"]}
                      for i in order[:top]]
        coverage = round(self.coverage(query, order[0]), 3) if order else 0.0
        return {"query": text, "candidates": candidates, "coverage": coverage,
                "confident": bool(order) and coverage >= CONFIDENT_COVERAGE}


def main() -> int:
    parser = argparse.ArgumentParser(description="Find the catalog skill that fits a task.")
    parser.add_argument("task", help="the task in the user's own words, or - to read stdin")
    parser.add_argument("--top", type=int, default=3, help="candidates to return (default 3)")
    parser.add_argument("--catalog", help="path to the skills directory (default: this script's catalog)")
    args = parser.parse_args()
    catalog = find_catalog(args.catalog)
    if catalog is None:
        what = f"no skills found at --catalog {args.catalog}" if args.catalog else "catalog not found"
        print(json.dumps({"error": what, "fix": "pass --catalog or set EGECAN_SKILLS_DIR "
                          "to the skills directory of a checkout of the repository"}, indent=2))
        return 2
    task = sys.stdin.read() if args.task == "-" else args.task
    if not task.strip() or args.top < 1:
        print(json.dumps({"error": "empty task or non-positive --top"}, indent=2))
        return 2
    try:
        skills = load(catalog)
    except CatalogError as error:
        print(json.dumps({"error": str(error), "fix": "repair the catalog or point --catalog at a clean checkout"}, indent=2))
        return 2
    if not skills:
        print(json.dumps({"error": f"no skills other than the router at {catalog}"}, indent=2))
        return 2
    result = Router(skills).search(task, args.top)
    result["note"] = ("Read the candidate descriptions and load a skill only if one fits. "
                      "If none fits, continue without a skill.")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
