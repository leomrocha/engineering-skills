"""Turn text and images into vectors with a local model file. The module reads local files only.

harness/vector_models.py reads the definition of each model: from kb/vector-models.json, or from a definition file of the
project that owns a knowledge base. Each function here takes a name of the registry or a record of vector_models.resolve.
A model of type static needs numpy and tokenizers. A model of type transformer or image_text also needs torch and
transformers. The code loads weights from safetensors files and runs no code of a model repository.

A stored vector of size N is the first N values of the full vector, scaled to length 1.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from harness.vector_models import PART_CHARACTERS, POOLINGS, cache_folder, missing_files, registry, resolve


def model_folder(name):
    """The folder of the model files of one computer."""
    return Path(name['folder']) if isinstance(name, dict) else cache_folder() / 'models' / name


def file_sha256(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def cut(vectors, size):
    """Return the first size values of each vector, scaled to length 1. A zero vector stays zero."""
    vectors = np.asarray(vectors, dtype=np.float32)
    if len(vectors) and vectors.shape[1] < size:
        raise ValueError(f'the model gives {vectors.shape[1]} values, and the definition names the size {size}')
    part = vectors[:, :size]
    length = np.linalg.norm(part, axis=1, keepdims=True)
    return part / np.where(length == 0, 1, length)


def split_text(text, limit=PART_CHARACTERS):
    """Split a text into parts of at most limit characters, at an empty line, a line end, a sentence end or a space."""
    text = text.strip()
    parts, start = [], 0
    while len(text) - start > limit:        # positions, no copy of the rest: a text can have millions of characters
        window = text[start:start + limit]
        for mark in ('\n\n', '\n', '. ', ' '):
            place = window.rfind(mark, limit // 2)
            if place > 0:
                place += len(mark)
                break
        else:
            place = limit
        parts.append(window[:place].strip())
        start += place
        while start < len(text) and text[start].isspace():
            start += 1
    parts.append(text[start:])
    return [part for part in parts if part]


class Encoder:
    """The text rules of each encoder: lower case, then the prefix of the task."""

    images = False
    batch = 32

    def __init__(self, spec):
        self.spec = spec

    def texts(self, texts, task='passage', batch=None):
        if self.spec.get('lowercase'):
            texts = [text.lower() for text in texts]
        prefix = self.spec.get('query_prefix' if task == 'query' else 'passage_prefix', '')
        return self.encode([prefix + text for text in texts], task, batch or self.batch)


class StaticEncoder(Encoder):
    """The mean of one stored vector for each token."""

    batch = 1024

    def __init__(self, folder, spec, device=None):
        super().__init__(spec)
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer

        tensors = load_file(folder / spec['weights'])
        self.table = tensors[spec['tensor']].astype(np.float32)
        self.tokenizer = Tokenizer.from_file(str(folder / spec['tokenizer']))
        self.tokenizer.no_padding()
        self.tokenizer.no_truncation()
        self.unknown = self.tokenizer.token_to_id(spec['unknown']) if spec.get('unknown') else None

    def encode(self, texts, task, batch):
        result = np.zeros((len(texts), self.table.shape[1]), dtype=np.float32)
        for start in range(0, len(texts), batch):
            rows = self.tokenizer.encode_batch(texts[start:start + batch], add_special_tokens=False)
            for number, row in enumerate(rows, start):
                ids = [token for token in row.ids if token != self.unknown]
                if ids:
                    result[number] = self.table[ids].mean(axis=0)
        return result


class TransformerEncoder(Encoder):
    """A text encoder with the pooling that the definition names."""

    def __init__(self, folder, spec, device=None):
        super().__init__(spec)
        if spec.get('pooling') not in POOLINGS:
            raise ValueError(f"the pooling {spec.get('pooling')!r} is none of " + ', '.join(POOLINGS))
        import torch
        from transformers import AutoModel, AutoTokenizer

        self.torch = torch
        self.device = device or 'cpu'
        self.tokenizer = AutoTokenizer.from_pretrained(folder, local_files_only=True, trust_remote_code=False)
        self.model = AutoModel.from_pretrained(folder, local_files_only=True, trust_remote_code=False,
                                               use_safetensors=True, dtype=torch.float32).eval().to(self.device)
        self.dense = None
        if spec.get('dense'):
            from safetensors.torch import load_file

            tensors = load_file(folder / spec['dense'])
            self.dense = {name.rsplit('.', 1)[-1]: value.float().to(self.device) for name, value in tensors.items()}

    def encode(self, texts, task, batch):
        torch = self.torch
        order = sorted(range(len(texts)), key=lambda number: -len(texts[number]))
        result = None
        with torch.inference_mode():
            for start in range(0, len(order), batch):
                numbers = order[start:start + batch]
                inputs = self.tokenizer([texts[number] for number in numbers], padding=True, truncation=True,
                                        max_length=self.spec['max_tokens'], return_tensors='pt').to(self.device)
                hidden = self.model(**inputs).last_hidden_state
                if self.spec['pooling'] == 'cls':
                    pooled = hidden[:, 0]
                else:
                    mask = inputs['attention_mask'].unsqueeze(-1).to(hidden.dtype)
                    pooled = (hidden * mask).sum(1) / mask.sum(1).clamp_min(1e-9)
                if self.dense is not None:
                    pooled = torch.nn.functional.linear(pooled, self.dense['weight'], self.dense.get('bias'))
                rows = pooled.float().cpu().numpy()
                if result is None:
                    result = np.zeros((len(texts), rows.shape[1]), dtype=np.float32)
                result[numbers] = rows
        return np.zeros((0, 0), dtype=np.float32) if result is None else result


class ImageTextEncoder(Encoder):
    """One encoder for text and images, with one shared vector space."""

    images = True
    batch = 16

    def __init__(self, folder, spec, device=None):
        super().__init__(spec)
        import torch
        from transformers import NeoMMEForRetrieval, NeoMMEProcessor

        self.torch = torch
        self.device = device or 'cpu'
        self.processor = NeoMMEProcessor.from_pretrained(folder, local_files_only=True)
        self.model = NeoMMEForRetrieval.from_pretrained(folder, local_files_only=True, use_safetensors=True,
                                                        dtype=torch.float32).eval().to(self.device)

    def _encode(self, contents, task, batch):
        torch = self.torch
        rows = []
        with torch.inference_mode():
            for start in range(0, len(contents), batch):
                messages = [[{'role': 'user', 'content': content}] for content in contents[start:start + batch]]
                inputs = self.processor.apply_chat_template(
                    messages, task='query' if task == 'query' else 'document', tokenize=True, return_dict=True,
                    return_tensors='pt', processor_kwargs={'padding': 'longest'}).to(self.device)
                rows.append(self.model(**inputs, output_multivector=False).dense_embeddings.float().cpu().numpy())
        return np.concatenate(rows) if rows else np.zeros((0, 0), dtype=np.float32)

    def encode(self, texts, task, batch):
        order = sorted(range(len(texts)), key=lambda number: -len(texts[number]))
        rows = self._encode([texts[number] for number in order], task, batch)
        result = np.empty_like(rows)
        result[order] = rows
        return result

    def pictures(self, paths, batch=4):
        from PIL import Image

        side = self.spec['image_side']
        contents = []
        for path in paths:
            with Image.open(path) as image:
                image = image.convert('RGB')
            image.thumbnail((side, side))
            contents.append([{'type': 'image', 'image': image}])
        return self._encode(contents, 'passage', batch)


ENCODERS = {'static': StaticEncoder, 'transformer': TransformerEncoder, 'image_text': ImageTextEncoder}


def load(name, device=None, folder=None):
    """Load one model. ValueError names the absent files."""
    record = resolve(name)
    if folder is None:
        absent = missing_files(record)
        if absent:
            raise ValueError(f"the model {record['name']} has no local file {absent[0]}")
        folder = record['folder']
    return ENCODERS[record['definition']['type']](Path(folder), record['definition'], device)
