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
uv run assistant models                 # the models your key can use; set them as GEMINI_MODEL in .env
uv run assistant chat                   # interactive
uv run assistant ask "Est-ce une année de sécheresse dans le Souss ?"
uv run assistant ask "كم ارتفعت أسعار المواد الغذائية في فاس؟" --json
```

### The web page

```bash
uv run assistant web                    # http://127.0.0.1:8000, uses GEMINI_MODEL
uv run assistant web --offline          # same page, no API (keyword routing): for checks and rehearsals
```

One chat column in French or Arabic (toggle at the top; the whole page mirrors right to left in Arabic). Each
answer is laid out in its own language and direction, with:

- the answer text;
- a notice when numbers were removed, or when it is a saved answer replayed because every model was busy;
- **source cards**: dataset title (link to data.gov.ma), publisher;
- **notes** (collapsed): the caveats, in the answer's language when the app wrote them, in English (marked, laid out
  left to right) when they come from `data/quality.json`;
- the ODbL credit and the model that answered.

The server keeps the key, the tool results and the reason a model was busy (logged); the browser only gets the
answer, its sources and notes. Each browser tab has its own conversation (kept in memory, up to 200, oldest dropped).
The page loads no script from elsewhere and runs under a strict Content-Security-Policy; fonts come from Google
Fonts. It listens on 127.0.0.1 only unless you pass `--host`.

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
| `GEMINI_MODEL` | Model ids from `assistant models`, comma-separated, preferred first (for example `gemini-3.8-flash,gemini-3.5-flash-lite`). Not hard-coded: models change. |
| `ASSISTANT_CACHE` | Saved demo answers file (default `apps/assistant/demo/answers.json`). |
| `ASSISTANT_PROVIDER` | `gemini` (default) or `offline`. |

**Free tier and privacy.** On Google's free tier, prompts and answers may be used to improve Google's products.
The assistant only handles public data and refuses personal data, but do not type personal information into it.
Free-tier limits apply per model and per minute and day, and models are sometimes overloaded (503) or slow.

### When Gemini is busy

1. **Time limit.** A request gives up after 30 s. With one model it is retried once; with several, the next model is
   the retry. A whole question gives up after 45 s, however many models it tries.
2. **Model fallback.** With several models in `GEMINI_MODEL`, a busy model rests for 60 s and the question
   restarts from the beginning on the next one (a question never switches model half-way: Gemini's thought
   signatures belong to one model). The web server shares this between visitors: a model one visitor found busy is
   skipped for the next. `Answer.model` says which model answered.
3. **Saved demo answers.** When every model is busy, a saved answer to the same question is replayed:
   its tools run again on today's data and every number in the saved text is checked against the fresh results.
   If one no longer holds, the saved answer is not used. The answer says it was saved, and when.
4. Otherwise: "busy, try again in a minute", with the reason (quota, overload, time limit) in `--json` only.

Questions match a saved one when their meaningful words are the same (case, accents, punctuation, plurals,
word order and small words aside), so "prices in Fès" never gets the answer for Rabat.

```bash
uv run assistant cache build            # asks demo/questions.txt (30 s apart) and saves the clean answers
uv run assistant cache list
```

Only clean answers are saved: not refused, nothing removed, built from tool results. Rebuild before a demo.

## Docker

The `Dockerfile` at the repository root builds the assistant as one image (about 820 MB: Python, the libraries and
the published data in `data/`, not the raw downloads). It runs as a normal user and serves the page on `$PORT`
(default 8000), with a health check at `/healthz`. The key is never in the image (`.dockerignore` leaves out `.env`);
it comes in when the container starts.

```bash
docker compose up --build                       # reads .env; http://127.0.0.1:8000
docker build -t mbn-assistant .                 # or by hand
docker run --rm -p 127.0.0.1:8000:8000 --env-file .env mbn-assistant
docker run --rm -p 127.0.0.1:8000:8000 -e ASSISTANT_PROVIDER=offline mbn-assistant   # no key, no API
```

CI builds the image on every pull request and checks that it starts, answers in Arabic with sources, applies the rate
limit, runs as a normal user and contains no `.env`.

### Rate limit

A public link shares one free Gemini quota between everyone, so `/api/ask` is limited to
`ASSISTANT_RATE_PER_MIN` questions per minute per visitor (default 10) and `ASSISTANT_RATE_GLOBAL_PER_MIN` for the
whole server (default 30). Over the limit, the visitor gets a polite "wait a minute" in their language (HTTP 429).
Questions refused before the model (personal data, predictions) do not count.

## Deploy (public link)

Any host that runs a Dockerfile works. The project deploys to **Hugging Face Spaces** (free, no card):

1. On huggingface.co: create a Space with the **Docker** SDK (blank template), for example `mbn-assistant`.
2. In the Space's **Settings → Variables and secrets**: add the secret `GEMINI_API_KEY`, and the variables below.
3. Create a Hugging Face **access token** with write access (Settings → Access Tokens), then store it in GitHub:
   `gh secret set HF_TOKEN` (paste it when asked) and `gh variable set HF_SPACE --body "<your-hf-name>/mbn-assistant"`.
4. `.github/workflows/deploy-space.yml` then pushes the app to the Space after every merge to `main` once CI is green
   (or by hand: Actions → Deploy to Hugging Face → Run workflow). It sends only what the image needs, built by
   `apps/assistant/src/mbn_assistant/space.py`, with a Space README whose header sets `sdk: docker` and `app_port: 8000`.
   The app is at `https://<your-hf-name>-mbn-assistant.hf.space`.

**Render** also works (`render.yaml`: New → Blueprint), but Render asks for a card check even on the free plan.

Variables (set them in the host's settings; **paste the key into the host's secret field yourself, never into code**):

| Variable | Value |
|---|---|
| `GEMINI_API_KEY` | your key (as a secret) |
| `GEMINI_MODEL` | for example `gemini-3.8-flash,gemini-3.5-flash-lite,gemini-3.5-flash` |
| `ASSISTANT_PROVIDER` | `gemini` |
| `ASSISTANT_RATE_PER_MIN`, `ASSISTANT_RATE_GLOBAL_PER_MIN` | optional, defaults 10 and 30 |

Before a demo: free plans usually put the app to sleep when nobody uses it, so open the link a minute before. Run
`uv run assistant cache build` and redeploy if the data changed, so the saved answers match. The image sets
`FORWARDED_ALLOW_IPS=*` so the rate limit sees each visitor behind the host's proxy.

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
  failing numbers named; then the sentence is removed and the answer says so. Units and bands ("sur 12 mois",
  "15-24 ans", "pour 100 000 habitants") are not figures and need no source. Quantities in words ("deux tiers",
  "doubled", نصف) are treated like unsupported numbers: the model is told to write digits.
- **Sources.** The sources shown are those of the tools that ran, so an answer with figures always cites them.
- **Personal data, twice.** Before the model runs: questions about individuals are refused in the user's language
  (which MP, list the MPs, founders, contact details, "c'est qui", Darija شكون/chkoun, "tell me about" + a name).
  Questions about a role ("quel ministère est chargé de la santé ?") are allowed. After the model answers: a title
  followed by a name (M., député, ministre, founder, السيد, النائب...) removes that sentence, with a notice. The tools
  hold no names, so a name could only come from the model's own knowledge.
- **Predictions.** Questions about the future (sera, va/vont + verb, will, going to, سوف, غادي, سـ + verb) are refused
  politely; the assistant offers the past trend instead.
- **Old data.** The model is told today's date. Every tool result says how recent its data is (`as_of`); when that is
  more than a year ago, the result carries a caveat ("Latest data published: 2024-08…", in French and Arabic too).
- **Language.** The answer must be in the language of the question (Arabic script, Darija included, gets Arabic).
  Darija written in Latin letters is read as French for now.

Known limits: small integers (1 to 12) are often supported by months or quarters in the tool data; names written
without a title are not caught in the answer (the tools never return names); caveats from `data/quality.json` and tool
labels are in English for now; the app's own caveats are in French and Arabic (`i18n.py`, machine-drafted: to be
reviewed by a native speaker).

## Evaluation

`eval/cases.jsonl` holds 30 questions (15 French, 15 Arabic): the plan's examples, refusals and the tricky phrasings
found in the audit. Each case says what a good answer must do (refuse and why, which tools, which publisher, one of the
expected numbers, an old-data caveat); expected numbers are read from today's data, so the set follows the weekly
sync.

```bash
uv run assistant eval                   # all 30, 20 s apart (uses the API: about 60 to 90 requests)
uv run assistant eval --only ar-        # the Arabic half, or a list of ids
```

Each answer scores pass, fail or busy (every model busy: counted apart). Details go to `eval/results/` (not in git).

## Tests

```bash
uv run pytest apps/assistant
```

Browser tests (`tests/e2e`, Playwright) run the page with the offline model on desktop/light and phone/dark.
No test calls an API: a scripted fake model drives the tool loop, and the Gemini adapter is tested against a fake
client with real `google-genai` types. `tests/features/assistant.feature` holds the Gherkin scenarios.
