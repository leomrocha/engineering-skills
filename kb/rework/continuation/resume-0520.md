# Resume from Engineering Skills 0.5.20

1. Retain 0.5.19, its 240,713 canonical rows, the issued routing fix, and the original priority register. Use [the reviewed increment chain](source-depth-0520.json), [the complete edition register](complete-source-register-0520.md) and [table counts](table-counts-0520.json) to recover the checkpoint. See individual worklists and replay results in the depth directory.

2. Continue NASA/SP-2016-6105 Rev. 2, Table J-1 at Engineering Methods and Tools, printed p. 281. Limit work to civil and scientific documentation. The System Safety row has MCR and ORR planning entries; eight blanks supply no new milestone. [NTRS PDF, p. 294](https://ntrs.nasa.gov/api/citations/20170001761/downloads/20170001761.pdf#page=294)

3. Continue ECSS-E-ST-10C Rev.1, Table 7-2 with Annex O. Annex N classifies the requirements traceability matrix at each of the nine product positions. Source matrix decisions, project tailoring, delivered records and owner approval need separate evidence. [ECSS Rev.1, p. 51](https://ecss.nl/wp-content/uploads/2017/02/ECSS-E-ST-10C-Rev.1%2815February2017%29.pdf#page=51)

4. Retain limits for the Völklingen and Curzon records. A heritage inventory or rail drawing cannot verify present structural capacity. The earlier French regional-record access limitation remains open. Continue the North American queue from the first Canadian railway-station record, including separate country and community sources for Canada, the United States and Mexico. Then cover Central America, the Caribbean and South America, followed by structural calculations and materials and physics simulators. Country-wide architecture coverage and solver qualification remain open. [Research inventory](source-queue/research/architecture-inventory.md)

5. Recompute the edition register and exact table counts from the package root with `python -B kb/rework/continuation/build_snapshot_register.py RESOURCE_DB` (`RESOURCE_DB`: a database file of the old schema that the caller gives). The counts distinguish ordinary tables, virtual search tables and their SQLite shadow tables.
