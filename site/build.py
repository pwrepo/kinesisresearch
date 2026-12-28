#!/usr/bin/env python3
"""Build the static site in public/ from the Markdown and JSON in content/.

English is the source language and lives at /. Each other language in LANGS
is built from content/<lang>/ and served under /<lang>/. A file that has no
translation yet falls back to the English text, with a warning.

Usage:  .venv/bin/python site/build.py
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shutil
import sys
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "content"
STATIC = ROOT / "site" / "static"
OUT = ROOT / "public"

LANGS = ("en", "ru")
SOURCE_LANG = "en"
STRINGS = json.loads((ROOT / "site" / "strings.json").read_text(encoding="utf-8"))

# class of each source tag -> which colour dot its label carries (styles.css)
TAG_CLASS = {
    "PRIMARY": "primary",
    "REGISTRY": "primary",
    "LEGAL": "primary",
    "PRESS": "independent",
    "THIRD-PARTY": "independent",
    "AGGREGATOR": "independent",
    "COMPANY": "company",
    "COMPANY CLAIM": "company",
    "MARKETING": "company",
    "affiliate": "company",
    "CRITIC": "adversarial",
    "ADVERSARIAL / UNVERIFIED": "adversarial",
    "critic": "adversarial",
    "complainant": "adversarial",
    "competitor": "adversarial",
}
# A tag may carry a qualifier: [PRIMARY - archive], [LEGAL, cl. 4.1], [THIRD-PARTY; competitor].
TAG_RE = re.compile(
    r"\[("
    + "|".join(re.escape(k) for k in sorted(TAG_CLASS, key=len, reverse=True))
    + r")(?:(?:\s*[;,]|\s+[\u2014\u2013/]|\s+(?=via ))\s*([^\]]{1,120}))?\]"
)
# Evidence grades, used only in the fraud-claims file.
GRADE_RE = re.compile(r"\[([ABCD])\]")
# In Russian text, keep digit groups together: 2 741 630 must not wrap.
DIGIT_GROUP_RE = re.compile(r"(?<=\d) (?=\d{3}(?!\d))")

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


def prefix(lang: str) -> str:
    return "" if lang == SOURCE_LANG else "/" + lang


def esc(text: str, lang: str = SOURCE_LANG, quote: bool = True) -> str:
    out = html.escape(text, quote=quote)
    if lang == "ru":
        out = DIGIT_GROUP_RE.sub("\u00a0", out)
    return out


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------
def slugify(text: str) -> str:
    text = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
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
        lang = env.get("lang", SOURCE_LANG)
        strings = STRINGS[lang]
        out = esc(tokens[idx].content, lang, quote=False)

        def tag(match):
            key = match.group(1)
            label = '<span class="tag tag-%s">%s</span>' % (TAG_CLASS[key], esc(strings["tags"][key]))
            if match.group(2):
                label += ' <span class="tag-q">%s</span>' % match.group(2).strip()
            return label

        out = TAG_RE.sub(tag, out)
        if env.get("grades"):

            def grade(match):
                key = match.group(1)
                label = esc(strings["grades"][key])
                return '<span class="grade grade-%s">%s%s</span>' % (key.lower(), ICONS[key.lower()], label)

            out = GRADE_RE.sub(grade, out)
        return out

    def table_open(self, tokens, idx, options, env):
        label = esc(STRINGS[env.get("lang", SOURCE_LANG)]["table_label"])
        return '<div class="table-wrap" tabindex="0" role="region" aria-label="%s"><table>\n' % label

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
    sections and outbound links.

    `anchors` is the heading list of the English version of the same file.
    A translation reuses those ids, heading by heading, so that a link to
    /report/#some-section also works as /ru/report/#some-section.
    """

    def __init__(self, path, url, label, toc_depth, lang, grades=False, anchors=None):
        self.path = path
        self.url = url
        self.label = label
        self.title = label
        self.lang = lang
        self.toc = []  # [(level, id, text)]
        self.headings = []  # [(level, id)]
        self.h2_ids = []
        self.sections = []  # [{"p", "h", "u", "t"}]
        self.links = []  # [(href, text)]

        source = path.read_text(encoding="utf-8")
        self.words = len(re.findall(r"\w+", source))
        env = {"grades": grades, "lang": lang}
        tokens = MD.parse(source, env)

        if anchors is not None:
            levels = [int(t.tag[1]) for t in tokens if t.type == "heading_open" and t.tag != "h1"]
            if levels != [level for level, _ in anchors]:
                raise SystemExit(
                    "%s: headings do not match the English file (%d here, %d there). "
                    "Run site/i18n_tools.py check on it." % (path, len(levels), len(anchors))
                )

        used = {}
        kept = []
        current_h2 = ""
        section = {"h": STRINGS[lang]["search_intro"], "u": url, "t": []}
        i = 0
        while i < len(tokens):
            token = tokens[i]
            if token.type == "heading_open":
                text = plain_text(tokens[i + 1]).strip()
                level = int(token.tag[1])
                if level == 1:
                    self.title = text
                    i += 3  # drop the h1; the page header shows the title
                    continue
                if anchors is not None:
                    anchor = anchors[len(self.headings)][1]
                else:
                    base = slugify(text)
                    if level > 2 and current_h2:
                        base = slugify(current_h2)[:40].rstrip("-") + "-" + base
                    n = used.get(base, 0)
                    used[base] = n + 1
                    anchor = base if n == 0 else "%s-%d" % (base, n + 1)
                token.attrSet("id", anchor)
                self.headings.append((level, anchor))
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
        self.link_count = len({href for href, _ in self.links})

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
class Ctx:
    """Everything a page of one language needs."""

    def __init__(self, lang, site, docs, version):
        self.lang = lang
        self.t = STRINGS[lang]
        self.site = site
        self.docs = docs
        self.version = version
        self.prefix = prefix(lang)

    def e(self, text, quote=True):
        return esc(text, self.lang, quote)

    def url(self, path):
        return self.prefix + path


def layout(ctx, *, title, description, active, path, body, page_class=""):
    t = ctx.t
    nav_items = [
        ("overview", "/", t["nav_overview"]),
        ("report", "/report/", t["nav_report"]),
        ("notes", "/notes/", t["nav_notes"]),
        ("sources", "/sources/", t["nav_sources"]),
    ]
    nav = "".join(
        '<a href="%s"%s>%s</a>' % (ctx.url(href), ' aria-current="page"' if key == active else "", esc(label))
        for key, href, label in nav_items
    )
    langs = "".join(
        '<a href="%s" lang="%s" hreflang="%s" title="%s" data-lang-link%s>%s</a>'
        % (
            prefix(code) + path,
            STRINGS[code]["html_lang"],
            STRINGS[code]["html_lang"],
            esc(STRINGS[code]["lang_name"]),
            ' aria-current="true"' if code == ctx.lang else "",
            esc(STRINGS[code]["lang_short"]),
        )
        for code in LANGS
    )
    note = "<p>%s</p>" % esc(t["translation_note"]) if t["translation_note"] else ""
    search_data = " ".join(
        'data-%s="%s"' % (key.replace("search_", "msg-"), esc(t[key]))
        for key in ("search_min", "search_loading", "search_none", "search_one", "search_many", "search_top", "search_error")
    )
    return """<!doctype html>
<html lang="{html_lang}">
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
<a class="skip" href="#main">{skip}</a>
<header class="site-head">
  <div class="wrap head-row">
    <a class="brand" href="{home}"><span class="brand-mark" aria-hidden="true"></span><span>{brand_main}</span> <span class="brand-sub">{brand_sub}</span></a>
    <nav class="site-nav" aria-label="{nav_label}">{nav}</nav>
    <button class="search-open" type="button" data-search-open aria-haspopup="dialog" aria-label="{search}">{search_icon}<span>{search}</span><kbd>/</kbd></button>
    <nav class="lang" aria-label="{lang_label}">{langs}</nav>
  </div>
</header>
<main id="main">
{body}
</main>
<footer class="site-foot">
  <div class="wrap">
    <p>{disclaimer}</p>
    <p>{current}</p>
    {note}
  </div>
</footer>
<dialog class="search" data-search data-index="{index}" {search_data} aria-label="{search_dialog}">
  <form method="dialog" class="search-bar">
    {search_icon}
    <input type="search" data-search-input placeholder="{search_placeholder}" autocomplete="off" spellcheck="false" aria-label="{search}">
    <button type="submit" class="search-close">{search_close}</button>
  </form>
  <p class="search-status" data-search-status aria-live="polite">{search_min}</p>
  <ol class="search-results" data-search-results></ol>
</dialog>
</body>
</html>
""".format(
        html_lang=t["html_lang"],
        title=esc(title),
        description=esc(description),
        version=ctx.version,
        page_class=page_class,
        skip=esc(t["skip"]),
        home=ctx.url("/"),
        brand_main=esc(t["brand_main"]),
        brand_sub=esc(t["brand_sub"]),
        nav_label=esc(t["nav_label"]),
        nav=nav,
        search=esc(t["search"]),
        search_icon=ICONS["search"],
        lang_label=esc(t["lang_label"]),
        langs=langs,
        body=body,
        disclaimer=ctx.e(ctx.site["disclaimer"]),
        current=ctx.e(t["footer_current"].format(as_of=ctx.site["as_of"])),
        note=note,
        index=ctx.url("/search-index.json"),
        search_data=search_data,
        search_dialog=esc(t["search_dialog"]),
        search_placeholder=esc(t["search_placeholder"]),
        search_close=esc(t["search_close"]),
        search_min=esc(t["search_min"]),
    )


def toc_html(ctx, doc) -> str:
    if not doc.toc:
        return ""
    items = "".join(
        '<li class="toc-l%d"><a href="#%s">%s</a></li>' % (level, anchor, ctx.e(text)) for level, anchor, text in doc.toc
    )
    return (
        '<nav class="toc" aria-label="%s"><details open data-toc>'
        '<summary data-show="%s" data-hide="%s">%s</summary><ol>%s</ol></details></nav>'
        % (esc(ctx.t["toc_title"]), esc(ctx.t["toc_show"]), esc(ctx.t["toc_hide"]), esc(ctx.t["toc_title"]), items)
    )


def doc_page(ctx, doc, *, eyebrow, lede, active, path, pager=""):
    meta = ctx.t["doc_meta"].format(as_of=ctx.site["as_of"], min=doc.minutes, links=doc.link_count)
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
        eyebrow=ctx.e(eyebrow),
        title=ctx.e(doc.title),
        lede='<p class="lede">%s</p>' % ctx.e(lede) if lede else "",
        meta=ctx.e(meta),
        toc=toc_html(ctx, doc),
        html=doc.html,
        pager=pager,
    )
    return layout(
        ctx,
        title="%s \u2013 %s" % (doc.label, ctx.site["site_name"]),
        description=lede or doc.title,
        active=active,
        path=path,
        body=body,
        page_class="page-doc",
    )


def resolve_ref(ctx, ref: str) -> str:
    """'report#4' -> '<prefix>/report/#<id of the 4th h2>'."""
    key, _, index = ref.partition("#")
    doc = ctx.docs[key]
    if not index:
        return doc.url
    return "%s#%s" % (doc.url, doc.h2_ids[int(index) - 1])


def figure_tile(ctx, fig) -> str:
    delta = ""
    if fig.get("delta"):
        delta = '<p class="tile-delta tone-%s">%s<span>%s</span></p>' % (
            fig.get("tone", "neutral"),
            ICONS.get(fig.get("direction", ""), ""),
            ctx.e(fig["delta"]),
        )
    return (
        '<a class="tile" href="%s"><p class="tile-label">%s</p><p class="tile-value">%s</p>%s'
        '<p class="tile-note">%s</p></a>'
        % (resolve_ref(ctx, fig["ref"]), ctx.e(fig["label"]), ctx.e(fig["value"]), delta, ctx.e(fig["note"]))
    )


def chart_html(ctx, chart) -> str:
    top = max(row["value"] for row in chart["rows"])
    rows = []
    for row in chart["rows"]:
        share = row["value"] / top
        value = ("%.2f" % row["value"]).rstrip("0").rstrip(".")
        if ctx.lang == "ru":
            value = value.replace(".", ",")
        tip = ctx.t["chart_tip"].format(name=row["name"], value=value, share=round(share * 100))
        rows.append(
            '<div class="bar-row%s" role="listitem" tabindex="0" data-tip="%s">'
            '<span class="bar-name">%s</span>'
            '<span class="bar-plot"><span class="bar" style="--v:%.4f"></span>'
            '<span class="bar-value">%s</span></span></div>'
            % (" is-emphasis" if row.get("emphasis") else "", ctx.e(tip), ctx.e(row["name"]), share, ctx.e(row["label"]))
        )
    return """<figure class="chart">
  <figcaption><h3>{title}</h3><p>{subtitle}</p></figcaption>
  <div class="bars" role="list">{rows}</div>
  <p class="chart-source">{source} <a href="{href}">{link}</a>.</p>
</figure>""".format(
        title=ctx.e(chart["title"]),
        subtitle=ctx.e(chart["subtitle"]),
        rows="".join(rows),
        source=ctx.e(ctx.t["chart_source"].format(source=chart["source"])),
        href=resolve_ref(ctx, chart["ref"]),
        link=ctx.e(ctx.t["chart_link"]),
    )


def money(value: float, lang: str, exact: bool = False) -> str:
    """US dollars for a label ($56.7K, $4.61B) or in full for a tooltip."""
    t = STRINGS[lang]
    if exact:
        digits = "{:,}".format(round(value))
        return t["money_exact"].format(n=digits if lang == SOURCE_LANG else digits.replace(",", " "))
    for size, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if value >= size:
            scaled = value / size
            decimals = 2 if scaled < 10 else 1 if scaled < 100 else 0
            number = "%.*f" % (decimals, scaled)
            break
    else:
        number, unit = "%d" % round(value), ""
    if lang == "ru":
        number = number.replace(".", ",")
    return t["money_compact"].format(n=number, unit=t["money_units"][unit])


def percent(value: float, lang: str) -> str:
    number = "%.1f" % value if value >= 1 else "%.2f" % value
    return number.replace(".", ",") if lang == "ru" else number


def long_date(iso: str, lang: str) -> str:
    t = STRINGS[lang]
    year, month, day = (int(part) for part in iso.split("-"))
    return t["date_format"].format(d=day, month=t["months"][month - 1], y=year)


def liquidity_html(ctx, spec) -> str:
    """Two bar panels, one day and 30 days of trading volume, from
    content/liquidity.json (written by site/fetch_liquidity.py)."""
    data = json.loads((CONTENT / "liquidity.json").read_text(encoding="utf-8"))
    t, lang = ctx.t, ctx.lang
    window = data["window_days"]
    stats = OrderedDict()
    for coin in data["coins"]:
        days = coin["days"]
        if days[-1][0] != data["as_of"] or len(days) < window:
            raise SystemExit("content/liquidity.json: %s does not cover %d days to %s" % (coin["id"], window, data["as_of"]))
        volumes = [row[1] for row in days[-window:]]
        market_value = days[-1][2]
        stats[coin["key"]] = {
            "name": spec["names"][coin["key"]],
            "day": volumes[-1],
            "month": sum(volumes),
            "market_value": market_value,
            "low": min(volumes),
            "high": max(volumes),
            "turnover": sum(volumes) / window / market_value * 100,
        }

    def panel(title, field, tip_key):
        top = max(s[field] for s in stats.values())
        rows = []
        for key, s in stats.items():
            tip = t[tip_key].format(
                name=s["name"],
                amount=money(s[field], lang, exact=True),
                turnover=percent(s[field] / s["market_value"] * 100, lang),
            )
            rows.append(
                '<div class="bar-row%s" role="listitem" tabindex="0" data-tip="%s">'
                '<span class="bar-name">%s</span>'
                '<span class="bar-plot"><span class="bar" style="--v:%.5f"></span>'
                '<span class="bar-value">%s</span></span></div>'
                % (
                    " is-emphasis" if key == "kau" else "",
                    ctx.e(tip),
                    ctx.e(s["name"]),
                    s[field] / top,
                    ctx.e(money(s[field], lang)),
                )
            )
        return '<section class="chart-panel"><h4>%s</h4><div class="bars" role="list">%s</div></section>' % (
            ctx.e(title),
            "".join(rows),
        )

    as_of = long_date(data["as_of"], lang)
    note = t["liq_note"].format(
        xaut=percent(stats["xaut"]["turnover"], lang),
        paxg=percent(stats["paxg"]["turnover"], lang),
        kau=percent(stats["kau"]["turnover"], lang),
        low=money(stats["kau"]["low"], lang),
        high=money(stats["kau"]["high"], lang),
    )
    return """<figure class="chart">
  <figcaption><h3>{title}</h3><p>{subtitle}</p></figcaption>
  <div class="chart-panels">{daily}{monthly}</div>
  <p class="chart-note">{note}</p>
  <p class="chart-source">{source} <a href="{href}">{link}</a>.</p>
</figure>""".format(
        title=ctx.e(spec["title"]),
        subtitle=ctx.e(t["liq_subtitle"]),
        daily=panel(t["liq_daily"].format(date=as_of), "day", "liq_tip_daily"),
        monthly=panel(t["liq_monthly"].format(n=window, date=as_of), "month", "liq_tip_monthly"),
        note=ctx.e(note),
        source=ctx.e(t["liq_source"].format(source=data["source"], retrieved=long_date(data["retrieved"], lang))),
        href=resolve_ref(ctx, spec["ref"]),
        link=ctx.e(t["chart_link"]),
    )


def note_card(ctx, note) -> str:
    doc = ctx.docs["notes/" + note["slug"]]
    meta = ctx.t["card_meta"].format(sections=len(doc.h2_ids), min=doc.minutes, links=doc.link_count)
    return '<a class="card" href="%s"><h3>%s</h3><p>%s</p><p class="card-meta">%s</p></a>' % (
        doc.url,
        ctx.e(note["title"]),
        ctx.e(note["summary"]),
        ctx.e(meta),
    )


def home_page(ctx) -> str:
    site, t = ctx.site, ctx.t
    lead = "".join("<p>%s</p>" % ctx.e(p) for p in site["lead"])
    tiles = "".join(figure_tile(ctx, fig) for fig in site["figures"])
    grades = []
    for group in site["grades"]:
        items = "".join("<li>%s</li>" % ctx.e(item) for item in group["items"])
        grades.append(
            '<section class="grade-card grade-%s"><h3>%s%s</h3><ul>%s</ul></section>'
            % (group["key"], ICONS[group["key"]], ctx.e(group["title"]), items)
        )
    sections = "".join(
        '<li><a class="row-link" href="%s"><span class="row-num">%d</span><span class="row-text"><strong>%s</strong>'
        "<span>%s</span></span>%s</a></li>"
        % (resolve_ref(ctx, s["ref"]), n, ctx.e(s["title"]), ctx.e(s["summary"]), ICONS["arrow"])
        for n, s in enumerate(site["sections"], 1)
    )
    notes = "".join(note_card(ctx, note) for note in site["notes"])
    checks = "".join("<li>%s</li>" % ctx.e(c) for c in site["checks"])
    body = """<div class="wrap home">
  <section class="hero">
    <p class="eyebrow">{eyebrow}</p>
    <h1>{headline}</h1>
    <p class="verdict"><span>{assessment}</span>{verdict}</p>
    <div class="hero-lead">{lead}</div>
    <p class="hero-actions"><a class="button" href="{report_url}">{btn_report}{arrow}</a><a class="button button-quiet" href="{notes_url}">{btn_notes}</a></p>
  </section>

  <section class="block" aria-labelledby="figures-h">
    <h2 id="figures-h">{h_figures}</h2>
    <p class="block-intro">{figures_note}</p>
    <div class="tiles">{tiles}</div>
    {chart}
  </section>

  <section class="block" aria-labelledby="grades-h">
    <h2 id="grades-h">{h_grades}</h2>
    <p class="block-intro">{grades_intro} <a href="{grades_href}">{grades_link}</a>.</p>
    <div class="grade-grid">{grades}</div>
  </section>

  <section class="block" aria-labelledby="report-h">
    <h2 id="report-h">{h_report}</h2>
    <ol class="rows">{sections}</ol>
  </section>

  <section class="block" aria-labelledby="notes-h">
    <h2 id="notes-h">{h_notes}</h2>
    <p class="block-intro">{notes_intro}</p>
    <div class="cards">{notes}</div>
  </section>

  <section class="block" aria-labelledby="checks-h">
    <h2 id="checks-h">{h_checks}</h2>
    <p class="block-intro">{checks_intro} <a href="{checks_href}">{checks_link}</a>.</p>
    <ol class="checks">{checks}</ol>
  </section>
</div>""".format(
        eyebrow=ctx.e(t["home_eyebrow"].format(as_of=site["as_of"])),
        headline=ctx.e(site["headline"]),
        assessment=ctx.e(t["assessment"]),
        verdict=ctx.e(site["verdict"]),
        lead=lead,
        report_url=ctx.url("/report/"),
        notes_url=ctx.url("/notes/"),
        btn_report=ctx.e(t["btn_report"]),
        btn_notes=ctx.e(t["btn_notes"]),
        arrow=ICONS["arrow"],
        h_figures=ctx.e(t["h_figures"]),
        figures_note=ctx.e(site["figures_note"]),
        tiles=tiles,
        chart=chart_html(ctx, site["chart"]) + "\n    " + liquidity_html(ctx, site["liquidity"]),
        h_grades=ctx.e(t["h_grades"]),
        grades_intro=ctx.e(site["grades_intro"]),
        grades_href=resolve_ref(ctx, site["grades_ref"]),
        grades_link=ctx.e(t["grades_link"]),
        grades="".join(grades),
        h_report=ctx.e(t["h_report"]),
        sections=sections,
        h_notes=ctx.e(t["h_notes"]),
        notes_intro=ctx.e(t["notes_intro"]),
        notes=notes,
        h_checks=ctx.e(t["h_checks"]),
        checks_intro=ctx.e(site["checks_intro"]),
        checks_href=resolve_ref(ctx, site["checks_ref"]),
        checks_link=ctx.e(t["checks_link"]),
        checks=checks,
    )
    return layout(
        ctx,
        title=site["site_name"],
        description=site["verdict"],
        active="overview",
        path="/",
        body=body,
        page_class="page-home",
    )


def notes_index(ctx) -> str:
    t = ctx.t
    cards = "".join(note_card(ctx, note) for note in ctx.site["notes"])
    legend = "".join(
        '<li><span class="tag tag-%s">%s</span><span>%s</span></li>' % (cls, ctx.e(label), ctx.e(text))
        for cls, label, text in t["legend"]
    )
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">{eyebrow}</p>
    <h1>{title}</h1>
    <p class="lede">{lede}</p>
  </header>
  <div class="cards">{cards}</div>
  <section class="block" aria-labelledby="legend-h">
    <h2 id="legend-h">{legend_title}</h2>
    <p class="block-intro">{legend_intro}</p>
    <ul class="legend">{legend}</ul>
    <p class="block-intro">{legend_grades}</p>
  </section>
</div>""".format(
        eyebrow=ctx.e(t["notes_index_eyebrow"].format(as_of=ctx.site["as_of"])),
        title=ctx.e(t["notes_index_title"]),
        lede=ctx.e(t["notes_index_lede"]),
        cards=cards,
        legend_title=ctx.e(t["legend_title"]),
        legend_intro=ctx.e(t["legend_intro"]),
        legend=legend,
        legend_grades=ctx.e(t["legend_grades"]),
    )
    return layout(
        ctx,
        title="%s \u2013 %s" % (t["h_notes"], ctx.site["site_name"]),
        description=t["notes_index_desc"],
        active="notes",
        path="/notes/",
        body=body,
        page_class="page-listing",
    )


def sources_page(ctx) -> str:
    t = ctx.t
    by_url = OrderedDict()
    for doc in ctx.docs.values():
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
            cited = ", ".join('<a href="%s">%s</a>' % (url, ctx.e(label)) for url, label in entry["docs"].items())
            shown = re.sub(r"^https?://(www\.)?", "", href)
            rows.append(
                '<li><a class="src-link" href="%s" target="_blank" rel="noopener noreferrer">%s</a>'
                '<span class="src-url">%s</span><span class="src-cited">%s %s</span></li>'
                % (esc(href), ctx.e(entry["text"] or shown), esc(shown), ctx.e(t["sources_cited"]), cited)
            )
        groups.append(
            '<details class="src-group"%s><summary><span class="src-host">%s</span><span class="src-count">%d</span></summary><ul>%s</ul></details>'
            % (" open" if len(entries) >= 12 else "", esc(host), len(entries), "".join(rows))
        )
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">{eyebrow}</p>
    <h1>{title}</h1>
    <p class="lede">{lede}</p>
  </header>
  <div class="src-list">{groups}</div>
</div>""".format(
        eyebrow=ctx.e(t["sources_eyebrow"].format(as_of=ctx.site["as_of"])),
        title=ctx.e(t["sources_title"]),
        lede=ctx.e(t["sources_lede"].format(count=len(by_url), hosts=len(domains))),
        groups="".join(groups),
    )
    return layout(
        ctx,
        title="%s \u2013 %s" % (t["nav_sources"], ctx.site["site_name"]),
        description=t["sources_desc"],
        active="sources",
        path="/sources/",
        body=body,
        page_class="page-listing",
    )


def not_found(ctx) -> str:
    t = ctx.t
    body = """<div class="wrap listing">
  <header class="doc-head">
    <p class="eyebrow">{eyebrow}</p>
    <h1>{title}</h1>
    <p class="lede">{before}<a href="{home}">{link}</a>{after}</p>
  </header>
</div>""".format(
        eyebrow=ctx.e(t["nf_eyebrow"]),
        title=ctx.e(t["nf_title"]),
        before=ctx.e(t["nf_text_before"]),
        home=ctx.url("/"),
        link=ctx.e(t["nf_text_link"]),
        after=ctx.e(t["nf_text_after"]),
    )
    return layout(
        ctx,
        title="%s \u2013 %s" % (t["nf_eyebrow"], ctx.site["site_name"]),
        description=t["nf_eyebrow"],
        active="",
        path="/",
        body=body,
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


def content_path(lang: str, relative: str, missing: list) -> Path:
    """The translated file if it exists, else the English one."""
    if lang != SOURCE_LANG:
        translated = CONTENT / lang / relative
        if translated.exists():
            return translated
        missing.append("%s/%s" % (lang, relative))
    return CONTENT / relative


def load_docs(lang: str, site: dict, english, missing: list) -> OrderedDict:
    pre = prefix(lang)
    t = STRINGS[lang]

    def anchors(key):
        return english[key].headings if english else None

    docs = OrderedDict()
    docs["report"] = Doc(
        content_path(lang, "report.md", missing), pre + "/report/", t["nav_report"], 3, lang, anchors=anchors("report")
    )
    for note in site["notes"]:
        key = "notes/" + note["slug"]
        docs[key] = Doc(
            content_path(lang, key + ".md", missing),
            "%s/%s/" % (pre, key),
            note["title"],
            2,
            lang,
            grades=note["slug"] == "fraud-claims-complaints-audits",
            anchors=anchors(key),
        )
    return docs


def build_language(ctx) -> int:
    out = OUT / ctx.prefix.strip("/") if ctx.prefix else OUT
    site, t = ctx.site, ctx.t
    write(out / "index.html", home_page(ctx))

    report = ctx.docs["report"]
    report.title = site["headline"]
    write(
        out / "report" / "index.html",
        doc_page(
            ctx,
            report,
            eyebrow=t["eyebrow_report"],
            lede=site["verdict"],
            active="report",
            path="/report/",
            pager='<nav class="pager" aria-label="%s"><a href="%s"><span>%s</span>%s%s</a></nav>'
            % (esc(t["pager_label_report"]), ctx.url("/notes/"), ctx.e(t["pager_next"]), ctx.e(t["pager_browse"]), ICONS["arrow"]),
        ),
    )

    notes = site["notes"]
    for n, note in enumerate(notes):
        doc = ctx.docs["notes/" + note["slug"]]
        doc.title = note["title"]  # the short title; the file's own h1 is long
        links = []
        if n > 0:
            prev = notes[n - 1]
            links.append(
                '<a class="pager-prev" href="%s"><span>%s</span>%s</a>'
                % (ctx.url("/notes/%s/" % prev["slug"]), ctx.e(t["pager_prev_file"]), ctx.e(prev["title"]))
            )
        if n < len(notes) - 1:
            nxt = notes[n + 1]
            links.append(
                '<a class="pager-next" href="%s"><span>%s</span>%s%s</a>'
                % (ctx.url("/notes/%s/" % nxt["slug"]), ctx.e(t["pager_next_file"]), ctx.e(nxt["title"]), ICONS["arrow"])
            )
        write(
            out / "notes" / note["slug"] / "index.html",
            doc_page(
                ctx,
                doc,
                eyebrow=t["eyebrow_note"].format(n=n + 1, total=len(notes)),
                lede=note["summary"],
                active="notes",
                path="/notes/%s/" % note["slug"],
                pager='<nav class="pager" aria-label="%s">%s</nav>' % (esc(t["pager_label_notes"]), "".join(links)),
            ),
        )

    write(out / "notes" / "index.html", notes_index(ctx))
    write(out / "sources" / "index.html", sources_page(ctx))

    index = [section for doc in ctx.docs.values() for section in doc.sections]
    write(out / "search-index.json", json.dumps(index, ensure_ascii=False, separators=(",", ":")))
    return len(index)


def main() -> int:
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

    missing = []
    english_docs = None
    english_site = None
    for lang in LANGS:
        if lang == SOURCE_LANG:
            site = json.loads((CONTENT / "overview.json").read_text(encoding="utf-8"))
            english_site = site
        else:
            site = json.loads(content_path(lang, "overview.json", missing).read_text(encoding="utf-8"))
            for key in ("figures", "grades", "sections", "notes", "checks"):
                if len(site[key]) != len(english_site[key]):
                    raise SystemExit("content/%s/overview.json: '%s' has a different length from the English file" % (lang, key))
        docs = load_docs(lang, site, english_docs, missing)
        if lang == SOURCE_LANG:
            english_docs = docs
        ctx = Ctx(lang, site, docs, version)
        sections = build_language(ctx)
        if lang == SOURCE_LANG:
            write(OUT / "404.html", not_found(ctx))
        print("%s: %d search sections" % (lang, sections))

    pages = sorted(p.relative_to(OUT).as_posix() for p in OUT.rglob("*.html"))
    print("Built %d pages, version %s" % (len(pages), version))
    for item in missing:
        print("WARNING: no translation yet, English text used: content/%s" % item)
    return 0


if __name__ == "__main__":
    sys.exit(main())
