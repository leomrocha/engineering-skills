"""Non-executing source inventory through Docling serialization and passage reading."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

from docling_core.types.doc import DoclingDocument

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kb'))
import passages
import tex_source


class TexSource(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def convert(self, body, ext='tex'):
        path = self.root / ('sample.' + ext)
        data = body.encode() if isinstance(body, str) else body
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        doc, index = tex_source.extract(path, 'sample', digest)
        self.assertEqual(path.read_bytes(), data)
        self.assertEqual(doc.origin.filename, path.name)
        self.assertEqual(index['format'], ext)
        output = self.root / 'document.json'
        doc.save_as_json(output)
        loaded = DoclingDocument.load_from_json(output)
        self.assertEqual(len(loaded.texts), len(index['items']))
        for item, node in zip(index['items'], loaded.texts):
            self.assertEqual((node.text, node.self_ref, node.meta.source__locator),
                             (item['text'], item['node'], item['locator']))
        if index['items']:
            _, spans = passages.spans(output, 'docling')
            self.assertEqual([s['locator'] for s in spans], [item['locator'] for item in index['items']])
        return loaded, index

    def test_literal_formula_citation_and_figure(self):
        doc, result = self.convert(r'''\section{Source {evidence}}
Theory \cite[p. 2]{a, b}. % \cite{hidden}
\[
  x = \frac{α}{β}
\]
\includegraphics[scale=0.4]{images/example.png}
An inline $z$ and \$25.
\begin{align*}
A &= B
\end{align*}''')
        self.assertFalse(result['gaps'])
        formulas = [node.text for node in doc.texts if node.label.value == 'formula']
        self.assertEqual(formulas, ['\\[\n  x = \\frac{α}{β}\n\\]', '$z$',
                                    '\\begin{align*}\nA &= B\n\\end{align*}'])
        self.assertEqual([i['citation_keys'] for i in result['items'] if i['kind'] == 'citation'], [['a', 'b']])
        figure, = [i for i in result['items'] if i['kind'] == 'figure']
        self.assertEqual((figure['asset'], figure['locator']), ('images/example.png', 'line 6'))
        self.assertEqual(next(i['locator'] for i in result['items'] if i['kind'] == 'equation'), 'lines 3–5')

    def test_verbatim_and_commented_closer(self):
        _, result = self.convert(r"""\verb|\cite{fake}|
\section{Cost $x$ and \cite{real}}
\begin{equation}
x % \end{equation}
+ y
\end{equation}
\cite{valid}""")
        self.assertEqual(result['gaps'], ['line 2: review nested syntax in heading'])
        self.assertEqual([i['citation_keys'] for i in result['items'] if i['kind'] == 'citation'], [['valid']])
        equation, = [i for i in result['items'] if i['kind'] == 'equation']
        self.assertIn('+ y', equation['text'])
        self.assertEqual(equation['locator'], 'lines 3–6')

    def test_bibliography(self):
        doc, result = self.convert(r'''\begin{thebibliography}{2}
\bibitem{a}
First author.
\newblock First title.
\bibitem[Second]{b}
Second author.
\end{thebibliography}''', 'bbl')
        self.assertFalse(result['gaps'])
        entries = [i for i in result['items'] if i['kind'] == 'bibliography']
        self.assertEqual([i['citation_key'] for i in entries], ['a', 'b'])
        self.assertEqual(entries[0]['locator'], 'lines 2–4')
        self.assertEqual([n.text for n in doc.texts if n.label.value == 'reference'],
                         [i['text'] for i in entries])

    def test_gaps_preserve_independent_text_and_ignore_verbatim(self):
        sentinel = self.root / 'never'
        _, result = self.convert('\\write18{touch ' + str(sentinel) + '}\n' + r'''\input{missing}
\begin{verbatim}\includegraphics{ignore.png}\end{verbatim}
$broken
Another paragraph.
\cite{valid}
\includegraphics{missing''')
        self.assertFalse(sentinel.exists())
        self.assertEqual(len(result['gaps']), 4)
        self.assertFalse(any(i['kind'] == 'figure' for i in result['items']))
        self.assertTrue(any(i.get('citation_keys') == ['valid'] for i in result['items']))
        self.assertTrue(any('Another paragraph' in i['text'] for i in result['items']))

    def test_reject_stale_digest_and_report_unreadable_input(self):
        _, result = self.convert(b'\xff')
        self.assertIn('encoding review', result['gaps'][0])
        with self.assertRaisesRegex(ValueError, 'digest changed'):
            tex_source.extract(self.root / 'sample.tex', 'sample', '0' * 64)
