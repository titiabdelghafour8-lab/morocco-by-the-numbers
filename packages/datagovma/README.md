# datagovma

Read Morocco's open-data portal, [data.gov.ma](https://data.gov.ma), from Python.

The portal runs CKAN and serves spreadsheets in each publisher's own layout. This library handles the parts every reuser has to solve again: searching the catalogue, noticing when a dataset changes, downloading files reliably on Windows and Linux, crediting the source, and reading the most common publisher layouts into tidy tables.

It was written for [Morocco by the Numbers](https://github.com/titiabdelghafour8-lab/morocco-by-the-numbers) and is tested there. Licence: MIT. Data on the portal is under the ODbL: credit the publisher and data.gov.ma when you reuse it.

## Install

From a clone of the repository:

```bash
uv pip install ./packages/datagovma      # or: pip install ./packages/datagovma
```

Python 3.12 or later; depends only on pandas, openpyxl and xlrd.

## Examples

### Find datasets and watch them for changes

```python
from datagovma import ckan

# every dataset whose name matches a pattern, with its last-modified time
state = ckan.watched_state(["data_i4166", "pluie-journaliere-*"])

# later: what changed since the saved state?
for line in ckan.diff_states(old_state, ckan.watched_state(list(state))):
    print(line)  # - `data_i4166`: updated 2026-10-30
```

`watched_state` pages through the whole catalogue (about 1,000 datasets) with retries. Timestamps are compared to the second, because the API returns them in two formats.

### Download datasets

```python
from datagovma import download

download.download_all("datasets", patterns=["data_i4166"])
# -> datasets/haut-commissariat-au-plan/data_i4166/{i_i4166_data.xlsx, metadata.json}
#    plus datasets/_catalog.json and datasets/_manifest.csv
```

Files already downloaded are skipped, partial downloads are not kept, and paths longer than 260 characters work on Windows.

### Find files and credit the source

```python
from datagovma.store import DatasetStore

st = DatasetStore("datasets")
path = st.file("haut-commissariat-au-plan/data_i4166/*_data.xlsx")
st.source("haut-commissariat-au-plan/data_i4166").as_dict()
# {'title': 'Indice des prix à la consommation (Mensuel) (Base 100 2017)', 'org': 'HCP',
#  'url': 'https://data.gov.ma/data/fr/dataset/data_i4166'}
```

### Read HCP tables

HCP publishes "data" sheets with a title row, a header row, then one column per period.

```python
from datagovma.parsers import hcp

body = hcp.read_data_sheet(path)
prices = hcp.cpi_long(body)  # city, code, product, month, index: one row each
gdp = hcp.gdp_quarterly(st.file("haut-commissariat-au-plan/data_i4276/*_data.xlsx"))
```

### Read river basin agency daily records

The Souss-Massa basin agency publishes one file per station and hydrological year (September to August), as a day × month grid.

```python
from datagovma.parsers import abh

files = st.files("agence-du-bassin-hydraulique-de-souss-massa/pluie-journaliere-du-barrage-y*/*.xlsx")
daily = abh.station_daily(files, "rain")  # date, value (mm); missing days stay NaN
```

Blank template files that the portal lists next to the data are skipped. Impossible dates (31 April) are dropped, and a missing cell is never read as 0 mm.

## Known quirks this library handles

| Publisher | Quirk | What the library does |
|---|---|---|
| Portal API | `metadata_modified` in two formats | compares to the second |
| HCP | header on the second row; months written `Janv-2018`, `Févr-2018` | `read_data_sheet`, `cpi_long` |
| River basin agency | empty `precip`, `sdata` and `tabc` template files; year written `2014`, `2015-2016` or `2020.2021` | skipped; year read from the sheet or the file name |
| River basin agency | missing days that look like dry days | kept as NaN for completeness checks |

## Tests

```bash
uv run pytest packages/datagovma/tests
```

The tests run on trimmed copies of real portal files and do not need the network.
