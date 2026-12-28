# Kinesis research

Due-diligence research on Kinesis Money (kinesis.money), the gold- and silver-backed token platform (KAU, KAG, KVT), published as a static website on Vercel.

The research is current to 23 December 2026. It reports facts and attributed opinions and is not investment advice. It is independent and not affiliated with Kinesis Money or ABX.

## The site

| Page | What it shows |
| --- | --- |
| `/` | Overview: the assessment, key figures, graded evidence and the open checks |
| `/report/` | The executive report, with a table of contents |
| `/notes/` | The five research files and how their findings are labelled |
| `/notes/<file>/` | One research file |
| `/sources/` | Every cited link, grouped by site |

Search covers the report and all five research files. Press `/` on any page.

The site is in English and Russian. The switch is in the top-right corner of every page; Russian pages live under `/ru/` and keep the same section anchors, so switching language keeps your place.

## Layout

| Path | What it is |
| --- | --- |
| `content/report.md` | The executive report |
| `content/notes/*.md` | The research files behind it |
| `content/overview.json` | The overview page: headline, key figures, chart, graded evidence |
| `content/liquidity.json` | Daily trading volume and market value for XAUT, PAXG and KAU, behind the overview's liquidity chart |
| `content/ru/` | The Russian translation of all of the above, file for file |
| `site/build.py` | Turns `content/` into the site, once per language |
| `site/strings.json` | Interface text in both languages: navigation, labels, messages |
| `site/i18n_tools.py` | Checks a translation against its English source |
| `site/fetch_liquidity.py` | Refreshes `content/liquidity.json` from CoinGecko |
| `site/static/` | The stylesheet and the search script |
| `public/` | The built site. Generated: do not edit by hand |
| `vercel.json` | Tells Vercel to serve `public/` and sets response headers |

## Changing the content

Node.js is not needed. The build uses Python 3.9 or later and one library.

Set up once:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

After editing anything in `content/` or `site/`, rebuild:

```bash
.venv/bin/python site/build.py
```

Preview locally at http://localhost:4173:

```bash
python3 -m http.server 4173 --directory public
```

The liquidity chart on the overview shows one day and 30 days of trading volume up to a chosen date. It is pinned to the research date. To move it, fetch again with a new date and rebuild; leaving out `--as-of` takes the latest complete day:

```bash
python3 site/fetch_liquidity.py --as-of 2026-12-23
```

English is the source of truth. If you change an English file, change its Russian twin in `content/ru/` on the same lines, then check it:

```bash
python3 site/i18n_tools.py check content/report.md content/ru/report.md
```

The check compares the two files line by line: same structure, same links, same source labels and same numbers. It cannot judge wording. A Russian file that is missing falls back to the English text, and the build says so.

Commit `public/` along with the source change. Vercel runs no build step: it serves `public/` exactly as committed, so a change that is not rebuilt does not reach the site.

## Deployment

All work is merged to `master`, the repository's default branch.

The Vercel project `kinesisresearch` is connected to this repository with no framework preset. Every push to `master` goes live on production; a push to any other branch gets a preview deployment. The production branch is set in Vercel under Settings, Environments, Production, Branch Tracking.

Deployments are behind Vercel Authentication, so only members of the Vercel team can open them. Pages also carry `noindex` so search engines do not list them if that protection is ever lifted. Review both before making the site public: the research names real people and relays unverified allegations, each labelled as such.

## Reading the evidence

- Most critical analysis traces to two anonymous critics and one competitor; most favourable coverage comes from paid affiliates.
- Figures on ABX's accounts are second-hand from one critic's reading of paywalled filings.
- The Cayman licence claim was not confirmed on the regulator's register.
