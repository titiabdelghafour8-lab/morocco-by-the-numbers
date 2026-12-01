# Citizen assistant (data.gov.ma)

A chat assistant that answers citizens' questions from Morocco's open data portal, in Arabic, French or English.
Every number in an answer comes from a tool that read the published data, and every answer lists the datasets
and publishers it used.

```
question ─► refuse? (personal data, predictions)
         ─► model ⇄ tools (prices, unemployment, drought, facilities, parliament topics, data quality, portal search)
         ─► checks: every number in a tool result? right language?  ── no ─► one retry, then remove the sentence
         ─► answer + sources (title, publisher, link) + caveats + ODbL credit
```

## Run it

From the repository root, with [uv](https://docs.astral.sh/uv/):

```bash
uv sync
cp .env.example .env                    # then put your key in .env (never in git, never in a chat)
uv run assistant models                 # the models your key can use; set one as GEMINI_MODEL in .env
uv run assistant chat                   # interactive
uv run assistant ask "Est-ce une année de sécheresse dans le Souss ?"
uv run assistant ask "كم ارتفعت أسعار المواد الغذائية في فاس؟" --json
```

Without a key, `ASSISTANT_PROVIDER=offline` routes each question to one tool by keyword and reads back the main
figure, with the same checks and sources. It is meant for demos and tests, not for real conversations.

Debug the tools without any model:

```bash
uv run assistant tools
uv run assistant tool prices '{"city": "Fès", "product": "01"}'
```

### Settings (`.env`)

| Variable | Meaning |
|---|---|
| `GEMINI_API_KEY` | A free Google AI Studio key (https://aistudio.google.com/apikey). |
| `GEMINI_MODEL` | Model id from `assistant models`, for example a current Flash model. Not hard-coded: models change. |
| `ASSISTANT_PROVIDER` | `gemini` (default) or `offline`. |

**Free tier and privacy.** On Google's free tier, prompts and answers may be used to improve Google's products.
The assistant only handles public data and refuses personal data, but do not type personal information into it.
Free-tier rate limits apply: the Gemini adapter retries with backoff (2 s, 4 s) and then answers "busy, try
again in a minute".

## Tools

All tools read the files the site publishes (`data/*.json`, `data/prices_latest.csv`) except `search_portal`,
which searches data.gov.ma live. Every result has `data`, `sources` (title, publisher, link) and `caveats`
(including the warnings `data/quality.json` records for those datasets).

| Tool | What it returns |
|---|---|
| `list_findings`, `get_finding(id)` | The 21 findings and the checked figures behind each (from the claims registry). |
| `get_series(name, start_year, end_year)` | Unemployment by age and diploma, inflation, GDP, credit, funds, harvest, rain and river, health insurance, internet, mobile, pensions, courts, road deaths, corruption index. |
| `prices(city, product)` | Latest month's price changes by city and product group (HCP, 18 cities). |
| `drought()` | Souss drought index (SPI), dry years, rain trend, river flow before and after 2000. |
| `facilities(region)` | Health centres, hospitals and schools per resident by region; national totals. No addresses. |
| `parliament_topics(query, year)` | Topics of MPs' questions, shares per year, sample subjects. Never names. |
| `data_quality(dataset)` | Quality checks for a dataset. |
| `search_portal(query)` | Titles, publishers and links of datasets the assistant has not analysed. |

## Guardrails (in code, tested)

- **Numbers.** Every number in the answer must appear in a tool result of the same turn (or in the question),
  allowing for rounding as written: 4.21 supports "4.2" and "4"; 67,111 supports "67 111" and "67,000". Arabic-Indic
  digits and French or English separators are read. If a number has no support, the model gets one retry with the
  failing numbers named; then the sentence is removed and the answer says so.
- **Sources.** The sources shown are those of the tools that ran, so an answer with figures always cites them.
- **Personal data.** Questions about named individuals (which MP, founders, contact details) are refused before the
  model runs, in the user's language. The tools hold no names.
- **Predictions.** Questions about the future are refused politely; the assistant offers the past trend instead.
- **Language.** The answer must be in the language of the question (Arabic script, Darija included, gets Arabic).

Known limits: numbers written as words ("two-thirds", "ثلث") are not checked; small integers (1 to 12) are often
supported by months or quarters in the tool data; caveats and tool labels are in English for now.

## Tests

```bash
uv run pytest apps/assistant
```

No test calls an API: a scripted fake model drives the tool loop, and the Gemini adapter is tested against a fake
client with real `google-genai` types. `tests/features/assistant.feature` holds the Gherkin scenarios.
