"""Classify the question type and the discipline of a request with a small spaCy text classifier.

The first load trains the model from kb/request-examples.jsonl with a fixed seed and keeps the result in the cache folder.
The folder name holds the digest of the examples, of this file and of the spaCy version. The model reads words and word
pairs and needs no word vectors.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
import shutil
import sys
import tempfile

EXAMPLES = Path(__file__).with_name('request-examples.jsonl')
KINDS = ('cause', 'design', 'none', 'value')
ENGINEERING = 'engineering'
EPOCHS, SEED = 25, 1
# The least probability of an answer. A lower probability gives no answer.
THRESHOLD = 0.5
# The characters that the classifier reads. harness/requests.py states the same default.
MAX_TEXT = 40_000


def import_spacy():
    """Import spaCy without torch. This model uses the numpy layers only, and the import of torch takes seconds."""
    if 'spacy' not in sys.modules and 'torch' not in sys.modules:
        sys.modules['torch'] = None
        try:
            import spacy
        finally:
            del sys.modules['torch']
    import spacy
    return spacy


def examples():
    return [json.loads(line) for line in EXAMPLES.read_text(encoding='utf-8').splitlines() if line]


def train(rows):
    spacy = import_spacy()
    from spacy.training import Example

    spacy.util.fix_random_seed(SEED)
    order = random.Random(SEED)
    roles = sorted({role for row in rows for role in row['roles']})
    result = []
    for name, labels, target in (
            ('textcat', KINDS, lambda row: [row['question_type'] or 'none']),
            ('textcat_multilabel', (*roles, ENGINEERING),
             lambda row: row['roles'] + ([ENGINEERING] if row['engineering'] else []))):
        nlp = spacy.blank('xx')
        pipe = nlp.add_pipe(name, config={'model': {
            '@architectures': 'spacy.TextCatBOW.v3', 'exclusive_classes': name == 'textcat', 'ngram_size': 2,
            'no_output_layer': False, 'length': 262144}})
        for label in labels:
            pipe.add_label(label)
        items = [Example.from_dict(nlp.make_doc(row['text'].lower()),
                                   {'cats': {label: float(label in target(row)) for label in labels}}) for row in rows]
        optimizer = nlp.initialize(lambda: items)
        for _ in range(EPOCHS):
            order.shuffle(items)
            for batch in spacy.util.minibatch(items, 16):
                nlp.update(batch, sgd=optimizer, drop=0.2)
        result.append(nlp)
    return result


class RequestModel:
    def __init__(self, kinds, roles):
        self.kinds, self.roles = kinds, roles

    def __call__(self, text):
        """Return the question type and the discipline with a probability from THRESHOLD, or None for each of them."""
        text = text[:MAX_TEXT].lower()
        with self.kinds.memory_zone():
            kinds = dict(self.kinds(text).cats)
        with self.roles.memory_zone():
            roles = dict(self.roles(text).cats)
        engineering = roles.pop(ENGINEERING)
        kind = min(kinds, key=lambda name: (-kinds[name], name))
        role = min(roles, key=lambda name: (-roles[name], name))
        accepted = engineering >= THRESHOLD
        return dict(engineering=round(engineering, 4), question_type=kind if accepted and kind != 'none' and
                    kinds[kind] >= THRESHOLD else None, question_probability=round(kinds[kind], 4),
                    discipline=role if accepted and roles[role] >= THRESHOLD else None,
                    discipline_probability=round(roles[role], 4))


def load(folder):
    """Load the trained model of the cache folder. Train it first when the folder holds none for these examples."""
    spacy = import_spacy()
    digest = hashlib.sha256(EXAMPLES.read_bytes() + Path(__file__).read_bytes() + spacy.__version__.encode())
    target = Path(folder) / ('request-' + digest.hexdigest()[:16])
    if not (target / 'roles').is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(dir=target.parent, prefix='.request-'))
        try:
            for name, nlp in zip(('kinds', 'roles'), train(examples())):
                nlp.to_disk(work / name)
            work.rename(target)
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            if not (target / 'roles').is_dir():
                raise
    model = RequestModel(*(spacy.load(target / name) for name in ('kinds', 'roles')))
    model('first request')
    return model
