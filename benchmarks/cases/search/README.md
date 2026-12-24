# Cases of the suite search

The project authors wrote the records, the queries and the judgments in `corpus.json`. Level 2 answers the query; level 1 helps. The suite adds invented other records up to the size of the case. The queries have the splits development and held-out.

| Variant | What runs |
|---|---|
| `scan` | Baseline: every record holds each word of the query |
| `exact`, `words`, `question` | `kb/search_index.py` in the modes exact, auto and question |
| `product` | `kb/catalog_search.py search_kbs`, the search that the clients call |
| `vector`, `joined` | Local model without and with the word search; profile full only |

The authors of the judgments also maintain the search. No second person made the judgments.
