#!/usr/bin/env python3
"""Build the static site in public/ from the Markdown and JSON in content/.

Usage:  .venv/bin/python site/build.py
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
STATIC = ROOT / "site" / "static"
OUT = ROOT / "public"

esc = html.escape

# --------------------------------------------------------------------------
# Source-type tags used in the research notes, shown as small labels.
# class -> which colour dot the label carries (see styles.css).
# --------------------------------------------------------------------------
TAGS = {
    "PRIMARY": ("primary", "Primary"),
    "REGISTRY": ("primary", "Registry"),
    "LEGAL": ("primary", "Legal text"),
    "PRESS": ("independent", "Press"),
    "THIRD-PARTY": ("independent", "Third party"),
    "AGGREGATOR": ("independent", "Aggregator"),
    "COMPANY": ("company", "Company"),
    "COMPANY CLAIM": ("company", "Company claim"),
    "MARKETING": ("company", "Marketing"),
    "affiliate": ("company", "Affiliate"),
    "CRITIC": ("adversarial", "Critic"),
    "ADVERSARIAL / UNVERIFIED": ("adversarial", "Adversarial, unverified"),
    "critic": ("adversarial", "Critic"),
    "complainant": ("adversarial", "Complainant"),
    "competitor": ("adversarial", "Competitor"),
}
# A tag may carry a qualifier: [PRIMARY — archive], [LEGAL, cl. 4.1], [THIRD-PARTY; competitor].
TAG_RE = re.compile(
    r"\[("
    + "|".join(re.escape(k) for k in sorted(TAGS, key=len, reverse=True))
    + r")(?:(?:\s*[;,]|\s+[—–/]|\s+(?=via ))\s*([^\]]{1,90}))?\]"
)

# Evidence grades used only in the fraud-claims notes.
GRADES = {
    "A": "Substantiated",
    "B": "Credible, unproven",
    "C": "Unverified",
    "D": "False or outdated",
}
GRADE_RE = re.compile(r"\[([ABCD])\]")

ICONS = {
    "a": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7"/><path d="M4.8 8.3l2.2 2.2 4.2-4.6"/></svg>',
    "b": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7"/><path class="fill" d="M8 1a7 7 0 010 14z"/></svg>',
    "c": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7"/><path d="M6.2 6.4a1.9 1.9 0 113 1.5c-.7.5-1.2.9-1.2 1.7M8 11.6v.2"/></svg>',
    "d": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="7"/><path d="M5.5 5.5l5 5M10.5 5.5l-5 5"/></svg>',
    "down": '<svg viewBox="0 0 12 12" aria-hidden="true"><path class="fill" d="M6 10L1.5 3h9z"/></svg>',
    "up": '<svg viewBox="0 0 12 12" aria-hidden="true"><path class="fill" d="M6 2l4.5 7h-9z"/></svg>',
    "search": '<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5L14 14"/></svg>',
    "arrow": '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h9M8.5 4.5L12 8l-3.5 3.5"/></svg>',
}


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------
def slugify(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text).strip("-")
    return text[:72].rstrip("-") or "section"


def plain_text(inline) -> str:
    """Readable text of an inline token, without Markdown markup."""
    if inline is None or not inline.children:
        return ""
    parts = []
    for child in inline.children:
        if child.type in ("text", "code_inline"):
            parts.append(child.content)
        elif child.type in ("softbreak", "hardbreak"):
            parts.append(" ")
    return "".join(parts)


def make_markdown() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False, "linkify": True})
    md.enable(["table", "strikethrough", "linkify"])

    def link_open(self, tokens, idx, options, env):
        token = tokens[idx]
        href = token.attrGet("href") or ""
        if href.startswith(("http://", "https://")):
            token.attrSet("target", "_blank")
            token.attrSet("rel", "noopener noreferrer")
        return self.renderToken(tokens, idx, options, env)

    def text(self, tokens, idx, options, env):
        out = esc(tokens[idx].content, quote=False)

        def tag(match):
            cls, label = TAGS[match.group(1)]
            out = '<span class="tag tag-%s">%s</span>' % (cls, label)
            if match.group(2):
                out += ' <span class="tag-q">%s</span>' % match.group(2).strip()
            return out

        out = TAG_RE.sub(tag, out)
        if env.get("grades"):

            def grade(match):
                key = match.group(1)
                return '<span class="grade grade-%s" title="%s">%s%s</span>' % (
                    key.lower(),
                    GRADES[key],
                    ICONS[key.lower()],
                    GRADES[key],
                )

            out = GRADE_RE.sub(grade, out)
        return out

    def table_open(self, tokens, idx, options, env):
        return '<div class="table-wrap" tabindex="0" role="region" aria-label="Table"><table>\n'

    def table_close(self, tokens, idx, options, env):
        return "</table></div>\n"

    md.add_render_rule("link_open", link_open)
    md.add_render_rule("text", text)
    md.add_render_rule("table_open", table_open)
    md.add_render_rule("table_close", table_close)
    return md


MD = make_markdown()


class Doc:
    """One Markdown file, parsed: body HTML, table of contents, search
    sections and outbound links."""

    def __init__(self, path: Path, url: str, label: str, toc_depth: int, grades: bool = False):
        self.path = path
        self.url = url
        self.label = label
        self.title = label
        self.toc = []  # [(level, id, text)]
        self.h2_ids = []
        self.sections = []  # [{"h": heading, "u": url, "t": text}]
        self.links = []  # [(href, text)]

        source = path.read_text(encoding="utf-8")
        self.words = len(re.findall(r"\w+", source))
        env = {"grades": grades}
        tokens = MD.parse(source, env)

        used = {}
        kept = []
        current_h2 = ""
        section = {"h": "Introduction", "u": url, "t": []}
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if token.type == "heading_open":
                inline = tokens[i + 1]
                text = plain_text(inline).strip()
                level = int(token.tag[1])
                if level == 1:
                    self.title = text
                    i += 3  # drop the h1; the page header shows the title
                    continue
                base = slugify(text)
                if level > 2 and current_h2:
                    base = slugify(current_h2)[:40].rstrip("-") + "-" + base
                n = used.get(base, 0)
                used[base] = n + 1
                anchor = base if n == 0 else "%s-%d" % (base, n + 1)
                token.attrSet("id", anchor)
                if level == 2:
                    current_h2 = text
                    self.h2_ids.append(anchor)
                if level <= toc_depth:
                    self.toc.append((level, anchor, text))
                self._flush(section)
                heading = text if level == 2 or not current_h2 else "%s \u203a %s" % (current_h2, text)
                section = {"h": heading, "u": "%s#%s" % (url, anchor), "t": []}
            elif token.type == "inline":
                if i > 0 and tokens[i - 1].type != "heading_open":
                    section["t"].append(plain_text(token))
                self._collect_links(token)
            kept.append(token)
            i += 1
        self._flush(section)
        self.html = MD.renderer.render(kept, MD.options, env)
        self.minutes = max(1, round(self.words / 230))

    def _flush(self, section):
        text = re.sub(r"\s+", " ", " ".join(section["t"])).strip()
        if text:
            self.sections.append({"p": self.label, "h": section["h"], "u": section["u"], "t": text})

    def _collect_links(self, inline):
        children = inline.children or []
        j = 0
        while j < len(children):
            child = children[j]
            if child.type == "link_open":
                href = child.attrGet("href") or ""
                parts = []
                j += 1
                while j < len(children) and children[j].type != "link_close":
                    if children[j].type in ("text", "code_inline"):
                        parts.append(children[j].content)
                    j += 1
                if href.startswith(("http://", "https://")):
                    self.links.append((href, "".join(parts).strip()))
            j += 1


# --------------------------------------------------------------------------
# Templates
# --------------------------------------------------------------------------
NAV = [
    ("overview", "/", "Overview"),
    ("report", "/report/", "Report"),
    ("notes", "/notes/", "Research files"),
    ("sources", "/sources/", "Sources"),
]


def layout(*, title, description, active, body, site, version, page_class=""):
    nav = "".join(
        '<a href="%s"%s>%s</a>' % (href, ' aria-current="page"' if key == active else "", label)
        for key, href, label in NAV
    )
    return """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<meta name="robots" content="noindex, nofollow">
<meta name="color-scheme" content="light dark">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<link rel="stylesheet" href="/assets/styles.css?v={version}">
<script src="/assets/app.js?v={version}" defer></script>
</head>
<body class="{page_class}">
<a class="skip" href="#main">Skip to content</a>
<header class="site-head">
  <div class="wrap head-row">
    <a class="brand" href="/"><span class="brand-mark" aria-hidden="true"></span>{site_name}</a>
    <nav class="site-nav" aria-label="Main">{nav}</nav>
    <button class="search-open" type="button" data-search-open aria-haspopup="dialog">{search_icon}<span>Search</span><kbd>/</kbd></button>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="site-foot">
  <div class="wrap">
    <p>{disclaimer}</p>
    <p>Research current to {as_of}. Markets, licences and company pages change; check the linked sources before relying on any figure.</p>
  </div>
</footer>
<dialog class="search" data-search aria-label="Search the research">
  <form method="dialog" class="search-bar">
    {search_icon}
    <input type="search" data-search-input placeholder="Search the report and research files" autocomplete="off" spellcheck="false" aria-label="Search">
    <button type="submit" class="search-close">Close</button>
  </form>
  <p class="search-status" data-search-status aria-live="polite">Type at least two characters.</p>
  <ol class="search-results" data-search-results></ol>
</dialog>
</body>
</html>
""".format(
        title=esc(title),
        description=esc(description),
        version=version,
        page_class=page_class,
        site_name=esc(site["site_name"]),
        nav=nav,
        search_icon=ICONS["search"],
        body=body,
        disclaimer=esc(site["disclaimer"]),
        as_of=esc(site["as_of"]),
    )


def toc_html(doc: Doc) -> str:
    if not doc.toc:
        return ""
    items = []
    for level, anchor, text in doc.toc:
        items.append('<li class="toc-l%d"><a href="#%s">%s</a></li>' % (level, anchor, esc(text)))
    return (
        '<nav class="toc" aria-label="On this page"><details open data-toc>'
        "<summary>On this page</summary><ol>%s</ol></details></nav>" % "".join(items)
    )


def doc_page(doc: Doc, *, eyebrow, lede, site, version, active, pager=""):
    meta = "%s \u00b7 about %d min read \u00b7 %d cited links" % (
        "As of " + site["as_of"],
        doc.minutes,
        len({href for href, _ in doc.links}),
    )
    body = """<div class="wrap doc">
  <header class="doc-head">
    <p class="eyebrow">{eyebrow}</p>
    <h1>{title}</h1>
    {lede}
    <p class="doc-meta">{meta}</p>
  </header>
  <div class="doc-grid">
    {toc}
    <article class="prose">
{html}
{pager}
    </article>
  </div>
</div>""".format(
        eyebrow=esc(eyebrow),
        title=esc(doc.title),
        lede='<p class="lede">%s</p>' % esc(lede) if lede else "",
        meta=esc(meta),
        toc=toc_html(doc),
        html=doc.html,
        pager=pager,
    )
    return layout(
        title="%s \u2013 %s" % (doc.label, site["site_name"]),
        description=lede or doc.title,
        active=active,
        body=body,
        site=site,
        version=version,
        page_class="page-doc",
    )


def resolve_ref(ref: str, docs: dict) -> str:
    """'report#4' -> '/report/#<id of the 4th h2>'."""
    key, _, index = ref.partition("#")
    doc = docs[key]
    if not index:
        return doc.url
    return "%s#%s" % (doc.url, doc.h2_ids[int(index) - 1])


def figure_tile(fig, docs) -> str:
    delta = ""
    if fig.get("delta"):
        delta = '<p class="tile-delta tone-%s">%s<span>%s</span></p>' % (
            fig.get("tone", "neutral"),
            ICONS.get(fig.get("direction", ""), ""),
            esc(fig["delta"]),
        )
    return (
        '<a class="tile" href="%s"><p class="tile-label">%s</p><p class="tile-value">%s</p>%s'
        '<p class="tile-note">%s</p></a>'
        % (resolve_ref(fig["ref"], docs), esc(fig["label"]), esc(fig["value"]), delta, esc(fig["note"]))
    )


def chart_html(chart, docs) -> str:
    top = max(row["value"] for row in chart["rows"])
    rows = []
    for row in chart["rows"]:
        share = row["value"] / top
        tip = "%s: US$%s billion, %d%% of the largest" % (
            row["name"],
            ("%.2f" % row["value"]).rstrip("0").rstrip("."),
            round(share * 100),
        )
        rows.append(
            '<div class="bar-row%s" role="listitem" tabindex="0" data-tip="%s">'
            '<span class="bar-name">%s</span>'
            '<span class="bar-plot"><span class="bar" style="--v:%.4f"></span>'
            '<span class="bar-value">%s</span></span></div>'
            % (" is-emphasis" if row.get("emphasis") else "", esc(tip), esc(row["name"]), share, esc(row["label"]))
        )
    return """<figure class="chart">
  <figcaption><h3>{title}</h3><p>{subtitle}</p></figcaption>
  <div class="bars" role="list">{rows}</div>
  <p class="chart-source">Source: {source} <a href="{href}">See the liquidity section</a>.</p>
</figure>""".format(
        title=esc(chart["title"]),
        subtitle=esc(chart["subtitle"]),
        rows="".join(rows),
        source=esc(chart["source"]),
        href=resolve_ref(chart["ref"], docs),
    )


def home_page(site, docs, version) -> str:
    lead = "".join("<p>%s</p>" % esc(p) for p in site["lead"])
    tiles = "".join(figure_tile(fig, docs) for fig in site["figures"])
    grades = []
    for group in site["grades"]:
        items = "".join("<li>%s</li>" % esc(item) for item in group["items"])
        grades.append(
            '<section class="grade-card grade-%s"><h3>%s%s</h3><ul>%s</ul></section>'
            % (group["key"], ICONS[group["key"]], esc(group["title"]), items)
        )
    sections = "".join(
        '<li><a class="row-link" href="%s"><span class="row-num">%d</span><span class="row-text"><strong>%s</strong>'
        "<span>%s</span></span>%s</a></li>"
        % (resolve_ref(s["ref"], docs), n, esc(s["title"]), esc(s["summary"]), ICONS["arrow"])
        for n, s in enumerate(site["sections"], 1)
    )
    notes = "".join(note_card(note, docs) for note in site["notes"])
    checks = "".join("<li>%s</li>" % esc(c) for c in site["checks"])
    body = """<div class="wrap home">
  <section class="hero">
    <p class="eyebrow">Independent due diligence \u00b7 as of {as_of}</p>
    <h1>{headline}</h1>
    <p class="verdict"><span>Assessment</span>{verdict}</p>
    <div class="hero-lead">{lead}</div>
    <p class="hero-actions"><a class="button" href="/report/">Read the full report{arrow}</a><a class="button button-quiet" href="/notes/">Browse the research files</a></p>
  </section>

  <section class="block" aria-labelledby="figures-h">
    <h2 id="figures-h">Key figures</h2>
    <p class="block-intro">{figures_note}</p>
    <div class="tiles">{tiles}</div>
    {chart}
  </section>

  <section class="block" aria-labelledby="grades-h">
    <h2 id="grades-h">What the evidence supports</h2>
    <p class="block-intro">{grades_intro} <a href="{grades_href}">See the graded table in the report</a>.</p>
    <div class="grade-grid">{grades}</div>
  </section>

  <section class="block" aria-labelledby="report-h">
    <h2 id="report-h">The report, section by section</h2>
    <ol class="rows">{sections}</ol>
  </section>

  <section class="block" aria-labelledby="notes-h">
    <h2 id="notes-h">Research files</h2>
    <p class="block-intro">The working notes behind the report. Each finding is tagged by the kind of source it rests on, and each section lists what could not be verified.</p>
    <div class="cards">{notes}</div>
  </section>

  <section class="block" aria-labelledby="checks-h">
    <h2 id="checks-h">Checks that would settle the open questions</h2>
    <p class="block-intro">{checks_intro} <a href="{checks_href}">Read the conclusion</a>.</p>
    <ol class="checks">{checks}</ol>
  </section>
</div>""".format(
        as_of=esc(site["as_of"]),
        headline=esc(site["headline"]),
        verdict=esc(site["verdict"]),
        lead=lead,
        arrow=ICONS["arrow"],
        figures_note=esc(site["figures_note"]),
        tiles=tiles,
        chart=chart_html(site["chart"], docs),
        grades_intro=esc(site["grades_intro"]),
        grades_href=resolve_ref(site["grades_ref"], docs),
        grades="".join(grades),
        sections=sections,
        notes=notes,
        checks_intro=esc(site["checks_intro"]),
        checks_href=resolve_ref(site["checks_ref"], docs),
        checks=checks,
    )
    return layout(
        title=site["site_name"],
        description=site["verdict"],
        active="overview",
        body=body,
        site=site,
        version=version,
        page_class="page-home",
    )


def note_card(note, docs) -> str:
    doc = docs["notes/" + note["slug"]]
    return (
        '<a class="card" href="%s"><h3>%s</h3><p>%s</p><p class="card-meta">%d sections \u00b7 about %d min \u00b7 %d cited links</p></a>'
        % (
            doc.url,
            esc(note["title"]),
            esc(note["summary"]),
            len(doc.h2_ids),
            doc.minutes,
            len({href for href, _ in doc.links}),
        )
    )


TAG_LEGEND = [
    ("primary", "Primary, registry or legal text", "Read directly from a filing, register, contract or the company's own legal pages."),
    ("independent", "Press, third party or aggregator", "Reported by an outside source that is secondary but not a party to the dispute."),
    ("company", "Company claim, marketing or affiliate", "Stated by Kinesis, ABX or someone paid to promote them, and not independently confirmed."),
    ("adversarial", "Critic, complainant or competitor", "From an anonymous critic, an affected customer or a rival. A lead, not an established fact."),
]


def notes_index(site, docs, version) -> str:
    cards = "".join(note_card(note, docs) for note in site["notes"])
    legend = "".join(
        '<li><span class="tag tag-%s">%s</span><span>%s</span></li>' % (cls, esc(label), esc(text))
        for cls, label, text in TAG_LEGEND
    )
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">Research files \u00b7 as of {as_of}</p>
    <h1>The working notes behind the report</h1>
    <p class="lede">Five files, one per line of enquiry. Each answers a set of questions with a takeaway, the cited findings, the inferences drawn and the gaps left open.</p>
  </header>
  <div class="cards">{cards}</div>
  <section class="block" aria-labelledby="legend-h">
    <h2 id="legend-h">How findings are labelled</h2>
    <p class="block-intro">Every finding carries a label for the kind of source it rests on. The colour of the dot groups the labels into four families.</p>
    <ul class="legend">{legend}</ul>
    <p class="block-intro">The file on fraud claims also grades each allegation: substantiated, credible but unproven, unverified, or checked and found false or outdated.</p>
  </section>
</div>""".format(as_of=esc(site["as_of"]), cards=cards, legend=legend)
    return layout(
        title="Research files \u2013 " + site["site_name"],
        description="The five research files behind the Kinesis Money due-diligence report.",
        active="notes",
        body=body,
        site=site,
        version=version,
        page_class="page-listing",
    )


def sources_page(site, docs, version) -> str:
    by_url = OrderedDict()
    for doc in docs.values():
        for href, text in doc.links:
            entry = by_url.setdefault(href, {"text": "", "docs": OrderedDict()})
            if text and (not entry["text"] or len(text) > len(entry["text"])) and not text.startswith("http"):
                entry["text"] = text
            entry["docs"][doc.url] = doc.label
    domains = {}
    for href, entry in by_url.items():
        host = (urlparse(href).hostname or "").lower()
        if host.startswith("www."):
            host = host[4:]
        domains.setdefault(host, []).append((href, entry))
    ordered = sorted(domains.items(), key=lambda kv: (-len(kv[1]), kv[0]))
    groups = []
    for host, entries in ordered:
        rows = []
        for href, entry in entries:
            cited = ", ".join('<a href="%s">%s</a>' % (url, esc(label)) for url, label in entry["docs"].items())
            shown = re.sub(r"^https?://(www\.)?", "", href)
            rows.append(
                '<li><a class="src-link" href="%s" target="_blank" rel="noopener noreferrer">%s</a>'
                '<span class="src-url">%s</span><span class="src-cited">Cited in %s</span></li>'
                % (esc(href), esc(entry["text"] or shown), esc(shown), cited)
            )
        groups.append(
            '<details class="src-group"%s><summary><span class="src-host">%s</span><span class="src-count">%d</span></summary><ul>%s</ul></details>'
            % (" open" if len(entries) >= 12 else "", esc(host), len(entries), "".join(rows))
        )
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">Sources \u00b7 as of {as_of}</p>
    <h1>Every source cited, by site</h1>
    <p class="lede">{count} distinct links across {hosts} sites, drawn from the report and the five research files. A link's presence here means it was cited, not that it is reliable: the files say which sources are primary, promotional or adversarial.</p>
  </header>
  <div class="src-list">{groups}</div>
</div>""".format(as_of=esc(site["as_of"]), count=len(by_url), hosts=len(domains), groups="".join(groups))
    return layout(
        title="Sources \u2013 " + site["site_name"],
        description="Every source cited in the Kinesis Money due-diligence report and research files.",
        active="sources",
        body=body,
        site=site,
        version=version,
        page_class="page-listing",
    )


def not_found(site, version) -> str:
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">Page not found</p>
    <h1>That page does not exist</h1>
    <p class="lede">The link may be out of date. Start from the <a href="/">overview</a>, or press / to search the research.</p>
  </header>
</div>"""
    return layout(
        title="Page not found \u2013 " + site["site_name"],
        description="Page not found.",
        active="",
        body=body,
        site=site,
        version=version,
    )


FAVICON = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
    '<rect width="32" height="32" rx="7" fill="#191919"/>'
    '<circle cx="14" cy="14" r="6.5" fill="none" stroke="#fff" stroke-width="2.5"/>'
    '<path d="M19 19l6 6" stroke="#fff" stroke-width="2.5" stroke-linecap="round"/></svg>\n'
)


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------
def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def main() -> None:
    site = json.loads((CONTENT / "overview.json").read_text(encoding="utf-8"))

    docs = OrderedDict()
    docs["report"] = Doc(CONTENT / "report.md", "/report/", "Report", toc_depth=3)
    for note in site["notes"]:
        slug = note["slug"]
        docs["notes/" + slug] = Doc(
            CONTENT / "notes" / (slug + ".md"),
            "/notes/%s/" % slug,
            note["title"],
            toc_depth=2,
            grades=slug == "fraud-claims-complaints-audits",
        )

    digest = hashlib.sha256()
    for name in ("styles.css", "app.js"):
        digest.update((STATIC / name).read_bytes())
    version = digest.hexdigest()[:10]

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "assets").mkdir(parents=True)
    for name in ("styles.css", "app.js"):
        shutil.copyfile(STATIC / name, OUT / "assets" / name)
    write(OUT / "assets" / "favicon.svg", FAVICON)

    write(OUT / "index.html", home_page(site, docs, version))

    report = docs["report"]
    report.title = site["headline"]
    write(
        OUT / "report" / "index.html",
        doc_page(
            report,
            eyebrow="Executive report",
            lede=site["verdict"],
            site=site,
            version=version,
            active="report",
            pager='<nav class="pager" aria-label="Continue reading"><a href="/notes/"><span>Next</span>Browse the research files%s</a></nav>'
            % ICONS["arrow"],
        ),
    )

    notes = site["notes"]
    for n, note in enumerate(notes):
        doc = docs["notes/" + note["slug"]]
        doc.title = note["title"]  # the short title; the file's own h1 is long
        links = []
        if n > 0:
            prev = notes[n - 1]
            links.append(
                '<a class="pager-prev" href="/notes/%s/"><span>Previous file</span>%s</a>' % (prev["slug"], esc(prev["title"]))
            )
        if n < len(notes) - 1:
            nxt = notes[n + 1]
            links.append(
                '<a class="pager-next" href="/notes/%s/"><span>Next file</span>%s%s</a>'
                % (nxt["slug"], esc(nxt["title"]), ICONS["arrow"])
            )
        write(
            OUT / "notes" / note["slug"] / "index.html",
            doc_page(
                doc,
                eyebrow="Research file %d of %d \u00b7 working notes" % (n + 1, len(notes)),
                lede=note["summary"],
                site=site,
                version=version,
                active="notes",
                pager='<nav class="pager" aria-label="More research files">%s</nav>' % "".join(links),
            ),
        )

    write(OUT / "notes" / "index.html", notes_index(site, docs, version))
    write(OUT / "sources" / "index.html", sources_page(site, docs, version))
    write(OUT / "404.html", not_found(site, version))

    index = [section for doc in docs.values() for section in doc.sections]
    write(OUT / "search-index.json", json.dumps(index, ensure_ascii=False, separators=(",", ":")))

    pages = sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob("*.html"))
    print("Built %d pages, %d search sections, version %s" % (len(pages), len(index), version))
    for page in pages:
        print("  /" + page)


if __name__ == "__main__":
    main()
