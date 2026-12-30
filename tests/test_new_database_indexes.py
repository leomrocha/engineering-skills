"""A new database has the indexes of kb/index_structures.py, and the class recursions follow the class links by key."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / 'kb')]
import index_structures  # noqa: E402
import ontology  # noqa: E402

CLASSES = 400


def limited(db, steps):
    """Stop a statement after steps steps of the SQLite virtual machine."""
    count = [0]

    def tick():
        count[0] += 1000
        return count[0] > steps
    db.set_progress_handler(tick, 1000)


class NewDatabase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'kb.sqlite3'

    def names(self, db):
        return {row[0] for row in db.execute("SELECT name FROM sqlite_schema WHERE type='index'")}

    def test_a_new_database_has_each_index_and_a_present_one_keeps_its_file(self):
        with closing(ontology.open_db(self.path, 'init')) as db:
            self.assertLessEqual(set(index_structures.INDEXES), self.names(db))
        with closing(sqlite3.connect(self.path)) as db, db:
            for name in index_structures.INDEXES:
                db.execute(f'DROP INDEX {name}')
        with closing(ontology.open_db(self.path, 'load')) as db:
            ontology.create(db)
            self.assertFalse(set(index_structures.INDEXES) & self.names(db))

    def test_the_class_recursions_end(self):
        with closing(ontology.open_db(self.path, 'init')) as db:
            db.execute('PRAGMA foreign_keys=OFF')
            db.executemany("INSERT INTO kb_entity(entity_id,kind) VALUES(?,'class')", [(f'ex:{i}',) for i in range(CLASSES)])
            # Each class has the class of the half number as its superclass. ex:1, ex:2 and ex:4 then get a cycle.
            links = [(f'ex:{i}', f'ex:{i // 2}') for i in range(1, CLASSES)] + [('ex:1', 'ex:4')]
            db.executemany("INSERT INTO kb_fact(fact_id,subject,predicate,object,origin,passage_id) "
                           "VALUES(?,?,'rdfs:subClassOf',?,'asserted','p')", [(f'{a} {b}', a, b) for a, b in links])
            db.commit()
            ontology.use_as_of(db, None)
            check = next(item for item in json.loads((ROOT / 'kb/checks.json').read_text())['checks'] if item.get('id') == 'oops.P06')
            limited(db, 1_500_000)
            self.assertEqual(sorted(db.execute(check['sql']).fetchall()), [('ex:1',), ('ex:2',), ('ex:4',)])
            limited(db, 1_500_000)
            self.assertEqual(ontology.classes_outside(db, ['ex:0']), [])
            limited(db, 1_500_000)
            self.assertEqual(ontology.classes_outside(db, ['ex:3']),
                             [[f'ex:{i}'] for i in sorted((i for i in range(CLASSES) if not self.below(i, 3)), key=lambda i: f'ex:{i}')])
            db.set_progress_handler(None, 0)

    @staticmethod
    def below(number, top):
        while number > top:
            number //= 2
        return number == top


if __name__ == '__main__':
    unittest.main()
