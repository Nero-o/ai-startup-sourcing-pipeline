# AI Startup Sourcing Pipeline

A small, tested ETL pipeline that finds companies matching an investment
thesis (**defense, space, cybersecurity**), scores each one for thesis fit,
and publishes the ranked list to a shared Google Sheet every Monday.

It is deliberately small. The point is clean stages, inspectable data layers,
idempotent loads and honest documentation of what the data can and cannot do.

## What it does

1. **Extract**: searches the OpenCorporates company registry for theme
   keywords (e.g. *space* → `space`, `orbital`, `satellite`, `aerospace`),
   keeping active companies incorporated in the last 6 years.
2. **Transform**: normalizes names and domains, validates every record,
   removes duplicates (exact domain, then fuzzy name).
3. **Enrich**: scores each company's probability of fitting each theme with a
   pluggable scorer (Kev, an LLM, or a deterministic mock).
4. **Load**: upserts the results into a Google Sheet, sorted by fit score.

## Architecture

```
                      ┌──────────────── data/ (one JSONL file per run) ────────────────┐
                      │  raw/            rejected/        clean/           scored/      │
                      └───▲───────────────▲───────────────▲─────────────────▲──────────┘
                          │               │               │                 │
 OpenCorporates ──► Extract ──────► Transform ───────────────────► Enrich ──────► Load ──► Google Sheet
   (Source)        fetch() │        validate → normalize          website text    upsert by key,
                   parse() │        → dedupe(domain, name)        → Scorer         sort by fit
                           │                                    (kev | llm | mock)
                  --replay raw_YYYYMMDD.jsonl re-runs everything after fetch, offline
```

Code map:

| Path | Role |
| --- | --- |
| `sources/base.py` | `Source` protocol: `fetch()` (network) and `parse()` (pure) |
| `sources/opencorporates.py` | OpenCorporates search, pagination, description builder |
| `sources/http.py` | GET with retries, exponential backoff, `Retry-After` |
| `sources/replay.py` | Re-process a saved raw file |
| `transform/normalize.py` | Name/domain normalization, pydantic validation |
| `transform/dedupe.py` | Two-pass dedupe |
| `enrich/base.py` | `Scorer` protocol, score cache, scoring stage |
| `enrich/{kev,llm,mock}.py` | The three scorers |
| `enrich/website.py` | Homepage title + meta description (when a domain is known) |
| `load/sheets.py` | Pure `merge_rows` upsert + gspread client |
| `pipeline.py` | Wires the stages, writes the layers, logs counts |
| `cli.py` | `python -m startup_sourcing run` |

## One record through the four stages

**Raw** (`data/raw/raw_20261214.jsonl`, the API response untouched inside an envelope; the token is never stored):

```json
{"source": "opencorporates", "fetched_at": "2026-12-14T09:00:00+00:00", "status": 200,
 "request": {"url": ".../companies/search", "params": {"q": "space", "page": 1, "inactive": "false", "...": "..."}},
 "body": {"results": {"companies": [{"company": {"name": "ORBITAL DYNAMICS LTD", "jurisdiction_code": "gb",
   "incorporation_date": "2022-03-14", "company_type": "Private Limited Company",
   "industry_codes": [{"industry_code": {"description": "Manufacture of air and spacecraft and related machinery"}}],
   "opencorporates_url": "https://opencorporates.com/companies/gb/13950001"}}, "..."]}}}
```

**Parsed candidate.** OpenCorporates has no description or domain, so the description is built from registry fields:

```json
{"name": "ORBITAL DYNAMICS LTD", "domain": null,
 "description": "ORBITAL DYNAMICS LTD. Private Limited Company, registered in gb, incorporated 2022-03-14. Industry: Manufacture of air and spacecraft and related machinery.",
 "url": "https://opencorporates.com/companies/gb/13950001", "source": "opencorporates",
 "collected_at": "2026-12-14T09:00:00+00:00"}
```

**Clean** (`data/clean/`): validated and normalized. `"Orbital Dynamics Ltd."` from the same search has the same normalized name, so the two collapse. Both were collected at the same moment, so the record with more information (this one, which has an industry code) is kept:

```json
{"...": "...", "name_normalized": "orbital dynamics", "domain_normalized": null}
```

**Scored** (`data/scored/`):

```json
{"...": "...", "scores": {"defense": 0.0, "space": 0.6321, "cybersecurity": 0.0},
 "fit_score": 0.6321, "top_theme": "space", "score_flag": null}
```

(`MockScorer` shown: "orbital" and "spacecraft" are two space keywords.)

**Sheet row**: `ORBITAL DYNAMICS LTD | 0.63 | space | | https://opencorporates.com/companies/gb/13950001 | ORBITAL DYNAMICS LTD. Private Limited Company, ... | 2026-12-14T09:00:00+00:00 | opencorporates`

Output of the offline demo below:

```
Top 4 of 4:
  0.78  defense        NOVA DEFENSE SYSTEMS LLC
  0.63  space          ORBITAL DYNAMICS LTD
  0.39  space          SENTINEL SPACE SECURITY INC.
  0.00  -              NOVA DATA SYSTEMS LLC
```

## Data layers

| Layer | File | Contents |
| --- | --- | --- |
| raw | `data/raw/raw_YYYYMMDD.jsonl` | Every API page, untouched, plus request params (no credentials) and fetch time |
| rejected | `data/rejected/rejected_YYYYMMDD.jsonl` | Candidates that failed validation, with the reason |
| clean | `data/clean/clean_YYYYMMDD.jsonl` | Validated, normalized, deduplicated records |
| scored | `data/scored/scored_YYYYMMDD.jsonl` | Clean records plus theme scores, fit score, top theme |
| cache | `data/cache/scores.json` | `sha256(scorer id + description) → scores` |

The Google Sheet is an output only. Anything in it can be rebuilt from
`data/`. A second run on the same day overwrites that day's files.

## Run locally

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-extras          # runtime + LLM extra + dev tools
uv run pytest                 # 78 tests, all offline
uv run ruff check .

# Try the whole pipeline offline on a sample raw file, without a sheet:
SCORER=mock uv run python -m startup_sourcing run \
    --replay tests/fixtures/raw_sample.jsonl --dry-run

# Real run (needs .env, see below):
cp .env.example .env
uv run python -m startup_sourcing run --theme space
```

Options: `--theme {defense,space,cybersecurity}`, `--scorer {kev,llm,mock}`,
`--replay RAW_JSONL`, `--dry-run` (skip the sheet), `--top N`.

## Configure

All settings come from environment variables or `.env`
(see [`.env.example`](.env.example), which documents each one). The main ones:

| Variable | Purpose |
| --- | --- |
| `OPENCORPORATES_API_TOKEN` | OpenCorporates API token (or `RAPIDAPI_KEY` + `RAPIDAPI_HOST`) |
| `SEARCH_THEME` | `defense`, `space` or `cybersecurity` |
| `FUZZY_THRESHOLD` | Fuzzy name dedupe threshold, default 80 |
| `SCORER` | `kev`, `llm` or `mock` |
| `ANTHROPIC_API_KEY`, `LLM_MODEL` | For `SCORER=llm` (default model `claude-opus-5-5`) |
| `KEV_BASE_URL`, `KEV_API_KEY` | For `SCORER=kev` |
| `GOOGLE_SERVICE_ACCOUNT_FILE`, `GOOGLE_SHEET_ID`, `GOOGLE_WORKSHEET` | Sheet output |

**Google Sheet setup:** create a service account in Google Cloud, enable
the Sheets API, download its JSON key as `service_account.json` (gitignored),
and share the spreadsheet with the service account's email as an editor. The
pipeline writes to the `GOOGLE_WORKSHEET` tab (created if missing) and refuses
to overwrite a tab whose header is not its own.

**Kev setup:** run a Kev server and point `KEV_BASE_URL` at it, e.g. in a
clone of [jaredpalmer/kev](https://github.com/jaredpalmer/kev):
`uv run --extra serve python -m kev.serve --run jaredpalmer/kev-4b --port 8009`,
or deploy it to Modal as its README describes.

## Scheduling

- **`.github/workflows/weekly.yml`** runs every Monday at 07:00 UTC, plus
  manually through *Run workflow* (with an optional dry run). It runs the three
  themes one after another (they share one sheet), restores the score cache
  between weeks, and uploads `data/` as a 90-day artifact so every run can be
  inspected or replayed.
  - Repository **secrets**: `OPENCORPORATES_API_TOKEN`, `GOOGLE_SHEET_ID`,
    `GOOGLE_SERVICE_ACCOUNT_JSON` (the whole key file), `ANTHROPIC_API_KEY` or
    `KEV_API_KEY`, optional `RAPIDAPI_KEY`.
  - Repository **variables** (optional): `SCORER` (default `llm`),
    `LLM_MODEL`, `FUZZY_THRESHOLD`, `KEV_BASE_URL`, `RAPIDAPI_HOST`.
- **`.github/workflows/ci.yml`** runs `ruff check`, `ruff format --check` and
  `pytest` on every push with `SCORER=mock`. It makes no real API calls.

## Design decisions

- **Why a `Scorer` interface.** Scoring is the only step that depends on a
  model, and the model choice will change (cost, accuracy, self-hosting).
  Behind `score(description) -> ThemeScores`, Kev, an LLM and the mock can be
  swapped by one setting, and the rest of the pipeline never knows.
- **Why Kev is the default "real" scorer.** Kev is a decision model: it
  returns a calibrated probability for each yes/no question instead of
  generated text, so there is no JSON to parse and no prompt drift. Each theme
  is one independent question, which matches the data model directly.
- **Why upsert instead of append.** The job runs weekly and finds many of
  the same companies again. Appending would duplicate them every week.
  Each row has a key (normalized domain, else normalized name), and a re-run
  replaces rows instead of adding them. Running twice on the same input leaves
  the sheet identical (there is a test for that).
- **Why a deterministic mock.** Tests and CI must be fast, free, offline and
  repeatable. A keyword scorer gives stable, believable scores, so the
  end-to-end test can assert on exact counts and ordering.
- **Pure stages, I/O at the edges.** `Source.parse`, normalize, dedupe,
  scoring logic and `merge_rows` are pure functions. Network and file I/O
  live in `fetch()`, `storage.py`, `GoogleSheetClient` and `pipeline.py`. That
  is why 78 tests run in about 2 seconds with no network.
- **Raw first, then parse.** Raw responses are written before parsing, so a
  parser bug never loses data. Fix the bug, then `--replay` the raw file.
- **Fail loudly.** HTTP errors, bad model output, a foreign sheet header or
  a missing setting raise and stop the run, so nothing half-done is published.
  The one deliberate exception is website enrichment: one dead company
  website is logged and counted, not fatal.
- **Greedy, newest-first fuzzy clustering.** Each record is compared only
  with the record kept for each group, never with other group members. That
  prevents chaining (A≈B and B≈C merging A with C) and makes "keep the most
  recent" fall out naturally. Records with two different known domains are
  never merged, however similar the names.

## Known limitations

- **Source data quality.** OpenCorporates is a legal registry: it has **no
  description and no website/domain** (see
  [`docs/source-notes.md`](docs/source-notes.md)). Descriptions are generated
  from legal form, jurisdiction, incorporation date and, when the registry has
  them, industry codes. Scores on that text are much weaker than scores on a
  real company description. A record with no industry code is mostly scored on
  its name. Better input data would improve results more than a better scorer.
- **Keyword search finds names, not businesses.** A company named "Space
  Coffee Ltd" matches *space*; a satellite startup called "Kepler" does not.
- **Domains are mostly empty.** Domain-based dedupe and website enrichment
  only help when a record has a domain, which OpenCorporates records do not.
- **Fuzzy threshold false positives.** At 80, `"Astra Space"` and `"Astro
  Space"` (score ~91) are merged when neither has a domain, even though they
  may be different companies. `"Nova Defense Systems"` and `"Nova Data
  Systems"` (~76) are kept apart. Raising the threshold catches fewer real
  variants; lowering it merges more distinct companies. Both cases are tests.
- **"Most recent wins" can drop information.** Dedupe keeps one record per
  group and does not merge fields, so a newer record without industry codes
  replaces an older one that had them.
- **Sheet upsert matches keys exactly.** Two spellings that dedupe would
  fuzzy-merge within a run, but that arrive in different weeks, become two rows.
- **Unverified integrations.** The test fixtures are hand-written in the
  documented OpenCorporates response shape (no token was available). The
  RapidAPI route and the Kev scorer follow their docs but have not been run
  against live services. The LLM scorer has only been tested with a fake
  client.
- **Licensing.** OpenCorporates data is ODbL (share-alike, attribution);
  check this before publishing the sheet outside your team.

## What I learned

<!-- Draft: rewrite in your own words before publishing. -->

- **Check the source before designing around it.** The spec assumed the
  source had descriptions and domains. Twenty minutes with the API docs showed
  it has neither, which changed the dedupe, enrichment and scoring plans
  before any code depended on them.
- **Idempotency is a design property, not a test.** Making the load an upsert
  on a deterministic key, and making dedupe order-independent, is what lets
  the "run twice" test pass. The determinism test also caught a real bug:
  ties in `collected_at` were broken by input order.
- **Real sheets are messier than lists.** Google Sheets drops trailing empty
  cells and returns numbers as text. The merge code has to handle both.
- **Keep secrets out of logs.** httpx logs full request URLs at INFO, which
  would have leaked the API token. Raw files store request params without it.
