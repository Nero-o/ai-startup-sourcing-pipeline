# Source notes (Phase 0)

Checked on 2026-12-16, before building the extract stage. The pipeline was
designed around what this document found, not around what the spec assumed.

## 1. OpenCorporates: what the API really returns

Reference: <https://api.opencorporates.com/documentation/API-Reference> (v0.4.8).

Endpoint used: `GET /v0.4/companies/search?q=<term>&page=<n>&per_page=<n>`.

Each result is wrapped as `{"company": {...}}` under `results.companies`, and
the envelope carries `page`, `per_page`, `total_pages` and `total_count`.

Fields available on a company:

| Field | Useful for us? |
| --- | --- |
| `name` | yes: the company name |
| `company_number`, `jurisdiction_code` | yes: a stable registry id |
| `opencorporates_url` | yes: used as `url` |
| `incorporation_date`, `dissolution_date`, `inactive`, `current_status` | yes: filter out dead companies, prefer young ones |
| `company_type` | a little: goes into the generated description |
| `registered_address_in_full` | no (not needed for thesis fit) |
| `industry_codes` | yes **when present**: the only text that says what the company does. Listed in the company schema but absent from the search example in the docs, so treat it as optional |
| `previous_names`, `alternative_names`, `identifiers` | no |
| `source.publisher`, `retrieved_at`, `updated_at` | metadata only |

**Not returned:**

- **No description.** OpenCorporates is a company registry. It knows a
  company's legal form, status and address, not what it builds.
- **No website or domain.** There is no `website` or `homepage` field.

Other facts from the docs:

- An API token is required (`api_token` query parameter). Free for open-data
  projects under the ODbL share-alike licence; attribution required.
- Pagination: `page` and `per_page` (max 100).
- Rate limiting is signalled with **HTTP 403** (not 429). 503 also means
  "overloaded". Both are retried with backoff; 401/404/400 are not.

## 2. RapidAPI

The spec says "OpenCorporates via RapidAPI". I could not find or verify an
official OpenCorporates listing on RapidAPI, so I could not check its host
name or whether it wraps the JSON differently.

Decision: the client talks to the **official API** by default
(`OPENCORPORATES_API_TOKEN`). If `RAPIDAPI_KEY` and `RAPIDAPI_HOST` are both
set, it sends requests to `https://$RAPIDAPI_HOST` with the
`X-RapidAPI-Key` / `X-RapidAPI-Host` headers instead and assumes the same
response shape. **That RapidAPI path is unverified** and is marked as such
in code.

## 3. What changed in the plan

1. **Description is synthesized from registry fields.** For each company the
   parser writes a short factual sentence: name, legal form, jurisdiction,
   incorporation date and the industry code descriptions when present, e.g.
   *"Orbital Dynamics Ltd. Private Limited Company registered in gb,
   incorporated 2022-03-14. Industry: Manufacture of air and spacecraft and
   related machinery."* This is enough for the scorer to do something useful,
   but it is much weaker than a marketing description. The README says so.
2. **Domain is usually empty.** Dedupe therefore relies mostly on the fuzzy
   name pass, and the sheet upsert falls back to the normalized name.
3. **Website enrichment step exists but rarely fires for this source.** When
   a record does have a domain (another source, or a later lookup), the step
   fetches the homepage `<title>` and `<meta name="description">`, respecting
   `robots.txt`, and uses it in place of the synthesized description. Finding
   a domain from a company name would need a search engine or scraping,
   which is out of scope.
4. **Search strategy.** OpenCorporates has no "startup" or "sector" filter
   that works across jurisdictions, so the source runs a name search for a
   list of theme keywords (e.g. `space` → `space`, `orbital`, `satellite`,
   `aerospace`), with `inactive=false` and an incorporation date window
   (default: last 6 years) to approximate "startup".

## 4. Test fixtures

No API token was available while building, so
`tests/fixtures/opencorporates_search_page*.json` are **hand-written in the
documented response shape**, not recorded from a live call. The first real
run should save its raw responses in `data/raw/`; replace the fixtures with
one of those once a token is available.

## 5. Kev (scorer), for reference

Reference: <https://github.com/jaredpalmer/kev> (README, Kev 1.0).

- Kev is a family of open decision models (0.8B–27B, Apache-2.0). It answers
  typed questions about a text with calibrated probabilities instead of
  generating text.
- Its HTTP API is `POST /v1/systemone` with `state` (the text) and a map of
  `questions`. A `noul` (yes/no) question returns `{"noul": p_yes}`.
- It can run locally (`python -m kev.serve`, needs torch and ideally a GPU or
  Apple Silicon) or as a Modal endpoint (`Authorization: Bearer <key>`).

Decision: **the pipeline calls Kev over HTTP** and does not import torch.
Run Kev wherever you like and point `KEV_BASE_URL` at it. Each theme is one
`noul` question, so the three probabilities are independent, which matches
`ThemeScores`. The request and response shapes come from the README; **the
integration has not been run against a live Kev server** (tests use the
documented response shape).
