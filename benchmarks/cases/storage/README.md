# Cases of the storage comparison

`questions.json` holds three invented collections: a queue service (software), a pump (mechanical) and a control cabinet (electrical). Each collection has 12 records, entities with their written forms, facts and rules, and 12 questions. A question names the key of the record that answers it.

`benchmarks/server_search.py` asks these questions, and further calls of the other tools, to the files and to the same collections on a PostgreSQL server. `tests/test_postgres_reasoning.py` uses the same collections.

The project authors wrote the records and the questions. No second person made the judgments.
