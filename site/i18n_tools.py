#!/usr/bin/env python3
"""Tools for translating the Markdown in content/ and checking the result.

A translation must mirror its English source line for line: the same number
of lines, the same blank lines, the same Markdown markers, the same links,
the same bracketed source tags and the same numbers. That makes a 60 KB
translation checkable by machine.

  split  EN.md WORKDIR         cut EN.md into chunks WORKDIR/NN.en.md
  check  EN.md RU.md           compare a translation with its source
  join   WORKDIR OUT.md        concatenate WORKDIR/NN.ru.md into OUT.md
"""
from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

CHUNK_BYTES = 6500

URL_RE = re.compile(r"https?://[^\s)>\]]+")
# Source tags: [PRIMARY], [LEGAL, cl. 4.1], [THIRD-PARTY; competitor], [critic], and the grades [A]-[D].
TAG_RE = re.compile(
    r"\[(ADVERSARIAL / UNVERIFIED|COMPANY CLAIM|THIRD-PARTY|AGGREGATOR|MARKETING|PRIMARY|REGISTRY|COMPANY|CRITIC|LEGAL|PRESS)"
    r"(?=\]|[;,]| [\u2014\u2013/]| via )"
    r"|\[(affiliate|critic|complainant|competitor)(?=\]|[;,])"
    r"|\[([ABCD])\]"
)
MARKER_RE = re.compile(r"^(\s*)(#{1,6} |[-*+] |\d+\. |> |\|)?")
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
LETTER_RE = re.compile(r"[A-Za-z\u0400-\u04FF]")


def marker(line: str) -> str:
    """The structural start of a line: indentation plus the Markdown marker."""
    if not line.strip():
        return "<blank>"
    if re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
        return "<rule>"
    match = MARKER_RE.match(line)
    indent, mark = match.group(1), match.group(2) or ""
    if re.fullmatch(r"\d+\. ", mark):
        mark = "1. "
    return "%d:%s" % (len(indent), mark or "<text>")


def numbers(line: str, lang: str) -> Counter:
    """Every number on a line, normalised so that English 2,741,630.5 and
    Russian 2 741 630,5 compare equal."""
    text = URL_RE.sub(" ", line)
    if lang == "en":
        text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    else:
        text = re.sub(r"(?<=\d)[ \u00a0\u202f\u2009](?=\d{3}(?!\d))", "", text)
        text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    return Counter(re.findall(r"\d+(?:\.\d+)*", text))


def table_cells(line: str) -> int:
    return line.count("|") if line.lstrip().startswith("|") else 0


def check(en_path: Path, ru_path: Path) -> int:
    en = en_path.read_text(encoding="utf-8").split("\n")
    ru = ru_path.read_text(encoding="utf-8").split("\n")
    errors = []
    warnings = []

    if len(en) != len(ru):
        errors.append("line count differs: source %d, translation %d" % (len(en), len(ru)))

    for n, (a, b) in enumerate(zip(en, ru), 1):
        if marker(a) != marker(b):
            errors.append("line %d: structure differs (source %r, translation %r)" % (n, marker(a), marker(b)))
            if len(errors) > 25:
                break
            continue
        if table_cells(a) != table_cells(b):
            errors.append("line %d: table has %d cell separators, source has %d" % (n, table_cells(b), table_cells(a)))
        urls_a, urls_b = Counter(URL_RE.findall(a)), Counter(URL_RE.findall(b))
        if urls_a != urls_b:
            missing = list((urls_a - urls_b).elements())
            extra = list((urls_b - urls_a).elements())
            errors.append("line %d: links differ; missing %s, unexpected %s" % (n, missing, extra))
        tags_a, tags_b = Counter(TAG_RE.findall(a)), Counter(TAG_RE.findall(b))
        if tags_a != tags_b:
            errors.append(
                "line %d: source tags differ; source %s, translation %s"
                % (n, sorted(tags_a.elements()), sorted(tags_b.elements()))
            )
        if a.count("**") != b.count("**"):
            warnings.append("line %d: bold markers differ (%d vs %d)" % (n, a.count("**"), b.count("**")))
        nums_a, nums_b = numbers(a, "en"), numbers(b, "ru")
        if nums_a != nums_b:
            errors.append(
                "line %d: numbers differ; only in source %s, only in translation %s"
                % (n, sorted((nums_a - nums_b).elements()), sorted((nums_b - nums_a).elements()))
            )
        letters = LETTER_RE.findall(b)
        if len(letters) > 60 and len(CYRILLIC_RE.findall(b)) < 0.35 * len(letters):
            warnings.append("line %d: mostly Latin letters; is it translated?" % n)

    for message in warnings:
        print("warning:", message)
    for message in errors:
        print("ERROR:", message)
    print("%s: %d error(s), %d warning(s), %d lines" % (ru_path.name, len(errors), len(warnings), len(ru)))
    return 1 if errors else 0


def split(en_path: Path, workdir: Path) -> int:
    lines = en_path.read_text(encoding="utf-8").split("\n")
    workdir.mkdir(parents=True, exist_ok=True)
    for old in workdir.glob("*.en.md"):
        old.unlink()
    chunks, current, size = [], [], 0
    for i, line in enumerate(lines):
        current.append(line)
        size += len(line.encode("utf-8")) + 1
        last = i == len(lines) - 1
        if not last and size >= CHUNK_BYTES and not line.strip():
            chunks.append(current)
            current, size = [], 0
    if current:
        chunks.append(current)
    for n, chunk in enumerate(chunks, 1):
        # no trailing newline is added: joining the chunks with "\n" restores the file
        (workdir / ("%02d.en.md" % n)).write_text("\n".join(chunk), encoding="utf-8")
    print("%d chunks in %s (translate NN.en.md into NN.ru.md)" % (len(chunks), workdir))
    return 0


def join(workdir: Path, out_path: Path) -> int:
    sources = sorted(workdir.glob("*.en.md"))
    parts = []
    for source in sources:
        target = source.with_name(source.name.replace(".en.md", ".ru.md"))
        if not target.exists():
            print("ERROR: missing", target)
            return 1
        text = target.read_text(encoding="utf-8")
        want = source.read_text(encoding="utf-8").count("\n")
        # tolerate one stray newline at the end of a chunk
        while text.count("\n") > want and text.endswith("\n"):
            text = text[:-1]
        parts.append(text)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(parts), encoding="utf-8")
    print("joined %d chunks into %s" % (len(parts), out_path))
    return 0


def main(argv) -> int:
    if len(argv) == 4 and argv[1] == "split":
        return split(Path(argv[2]), Path(argv[3]))
    if len(argv) == 4 and argv[1] == "check":
        return check(Path(argv[2]), Path(argv[3]))
    if len(argv) == 4 and argv[1] == "join":
        return join(Path(argv[2]), Path(argv[3]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
