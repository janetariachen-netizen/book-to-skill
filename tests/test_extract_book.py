"""Small synthetic books check reading order, text completeness and safe failures."""

import importlib.util
import json
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/extract_book.py"
SPEC = importlib.util.spec_from_file_location("extract_book", SCRIPT)
extract_book = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(extract_book)


def package(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in members.items():
            archive.writestr(name, content)


def mobi(path, records, *, compression=1, flags=0, encrypted=0, declared=None,
         version=6, codepage=65001):
    """Wrap caller-provided text records in a minimal synthetic Palm database."""
    header = bytearray(248)
    struct.pack_into(">HHIHHHH", header, 0, compression, 0,
                     sum(len(x) for x in records) if declared is None else declared,
                     len(records), 4096, encrypted, 0)
    header[16:20] = b"MOBI"
    struct.pack_into(">I", header, 20, 232)
    struct.pack_into(">I", header, 28, codepage)
    struct.pack_into(">I", header, 36, version)
    struct.pack_into(">I", header, 168, 0xFFFFFFFF)
    struct.pack_into(">H", header, 242, flags)
    pieces = [bytes(header)]
    for record in records:
        if compression == 2:
            # Literal PalmDOC runs exercise control-byte escaping and record joins.
            record = b"".join(bytes([len(record[i:i + 8])]) + record[i:i + 8]
                              for i in range(0, len(record), 8))
        if flags & 1:
            record += b"\x00"  # One multibyte-overlap trailer byte.
        if flags & 2:
            record += b"X\x82"  # Two bytes of trailing data including its length.
        pieces.append(record)
    database = bytearray(78 + len(pieces) * 8)
    database[60:68] = b"BOOKMOBI"
    struct.pack_into(">H", database, 76, len(pieces))
    offset = len(database)
    for index, piece in enumerate(pieces):
        struct.pack_into(">I", database, 78 + index * 8, offset)
        offset += len(piece)
    path.write_bytes(bytes(database) + b"".join(pieces))


class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def run_book(self, source, *, limit=16000, name="out"):
        output = self.root / name
        result = extract_book.run(source, output, limit)
        text = (output / "full-text.txt").read_text(encoding="utf-8")
        blocks = [json.loads(line) for line in (output / "blocks.jsonl").read_text().splitlines()]
        self.assertEqual([b["block_id"] for b in blocks], list(range(1, len(blocks) + 1)))
        self.assertEqual("".join((output / c["file"]).read_text() for c in result["chunks"]), text)
        for item in blocks:
            self.assertEqual(text[item["full_text_start"]:item["full_text_end"]], item["text"])
        self.assertNotIn('"read": true', (output / "manifest.json").read_text())
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o700)
        self.assertTrue(all(stat.S_IMODE(p.stat().st_mode) == 0o600
                            for p in output.rglob("*") if p.is_file()))
        return result, text, blocks

    def test_epub_spine_order_is_authoritative(self):
        source = self.root / "ordered.epub"
        package(source, {
            "META-INF/container.xml": '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>',
            "OPS/book.opf": '''<package xmlns:dc="http://purl.org/dc/elements/1.1/">
              <metadata><dc:title>Order Test</dc:title><dc:creator>Writer</dc:creator></metadata>
              <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
              <item id="b" href="chapters/b.xhtml" media-type="application/xhtml+xml"/>
              <item id="unused" href="unused.xhtml" media-type="application/xhtml+xml"/></manifest>
              <spine><itemref idref="b"/><itemref idref="a"/></spine></package>''',
            "OPS/a.xhtml": "<html><body><p>Last chapter.</p></body></html>",
            "OPS/chapters/b.xhtml": "<html><head><title>First</title><style>hidden</style></head><body><p>First <b>chapter</b>.</p><p>Second paragraph.</p></body></html>",
            "OPS/unused.xhtml": "<p>Not in spine</p>",
        })
        result, text, blocks = self.run_book(source)
        self.assertEqual(text, "First chapter.\n\nSecond paragraph.\n\nLast chapter.")
        self.assertEqual(result["metadata"]["title"], ["Order Test"])
        self.assertEqual([b["unit_id"] for b in blocks], [1, 1, 2])
        self.assertEqual(blocks[0]["source"]["file"], "OPS/chapters/b.xhtml")

    def test_docx_body_table_and_available_notes(self):
        source = self.root / "notes.docx"
        namespace = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        package(source, {
            "word/document.xml": f'''<w:document {namespace}><w:body>
              <w:p><w:r><w:t>Before</w:t><w:footnoteReference w:id="2"/></w:r></w:p>
              <w:tbl><w:tr><w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>
              <w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p><w:p><w:r><w:t>C</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
              <w:p><w:r><w:t>After</w:t><w:endnoteReference w:id="3"/></w:r></w:p>
              </w:body></w:document>''',
            "word/footnotes.xml": f'''<w:footnotes {namespace}>
              <w:footnote w:id="0" w:type="separator"><w:p><w:r><w:t>Omit separator</w:t></w:r></w:p></w:footnote>
              <w:footnote w:id="2"><w:p><w:r><w:t>Footnote text</w:t></w:r></w:p></w:footnote></w:footnotes>''',
            "word/endnotes.xml": f'<w:endnotes {namespace}><w:endnote w:id="3"><w:p><w:r><w:t>Endnote text</w:t></w:r></w:p></w:endnote></w:endnotes>',
        })
        result, text, blocks = self.run_book(source)
        self.assertEqual(text, "Before[footnote:2]\n\nA\tB\nC\n\nAfter[endnote:3]\n\nFootnote text\n\nEndnote text")
        self.assertEqual([b["kind"] for b in blocks], ["paragraph", "table_row", "paragraph", "paragraph", "paragraph"])
        self.assertEqual(result["text"]["unit_count"], 3)
        self.assertIn("id=2", blocks[3]["source"]["unit"])

    def test_mobi_compression_1_and_2_record_join_and_trailers(self):
        raw = "<p>First 你好.</p><p>Last paragraph.</p>".encode()
        split = raw.index("好".encode()) + 1  # A multibyte UTF-8 sequence crosses records.
        for compression in (1, 2):
            with self.subTest(compression=compression):
                source = self.root / f"comp{compression}.mobi"
                mobi(source, [raw[:split], raw[split:]], compression=compression, flags=3)
                result, text, blocks = self.run_book(source, name=f"out{compression}")
                self.assertEqual(text, "First 你好.\n\nLast paragraph.")
                self.assertEqual(result["metadata"]["decoded_text_bytes"], len(raw))
                self.assertEqual(result["text"]["block_count"], 2)

    def test_mobi_rejects_encryption_missing_bytes_invalid_utf8_and_kf8(self):
        for name, records, options, message in [
            ("encrypted", [b"<p>Secret</p>"], {"encrypted": 1}, "Encrypted"),
            ("short", [b"<p>Missing</p>"], {"declared": 500}, "byte count mismatch"),
            ("long", [b"<p>Excess</p>"], {"declared": 1}, "exceeds declared"),
            ("invalid", [b"<p>\xff</p>"], {}, "strictly as utf-8"),
            ("kf8", [b"text"], {"version": 8}, "KF8"),
            ("huff", [b"text"], {"compression": 17480}, "HUFF"),
        ]:
            with self.subTest(name=name):
                source, output = self.root / f"{name}.mobi", self.root / f"out-{name}"
                mobi(source, records, **options)
                with self.assertRaisesRegex(extract_book.ExtractionError, message):
                    extract_book.run(source, output, 80)
                self.assertFalse((output / "manifest.json").exists())
                self.assertFalse(output.exists())

    def test_encrypted_epub_stops_before_reading_content(self):
        source = self.root / "encrypted.epub"
        package(source, {"META-INF/encryption.xml": '<encryption><EncryptedData/></encryption>'})
        with self.assertRaisesRegex(extract_book.ExtractionError, "encryption/obfuscation"):
            extract_book.run(source, self.root / "out", 40)
        self.assertFalse((self.root / "out").exists())

    def test_giant_paragraph_chunk_fragments_do_not_drop_or_duplicate_text(self):
        source = self.root / "large.md"
        first = "甲乙🙂" * 41 + " end."
        second = "Final paragraph."
        source.write_text(first + "\n\n" + second, encoding="utf-8")
        result, text, blocks = self.run_book(source, limit=37)
        self.assertEqual(text, first + "\n\n" + second)
        self.assertTrue(all(c["end_char"] - c["start_char"] <= 37 for c in result["chunks"]))
        for b in blocks:
            portions = [f for c in result["chunks"] for f in c["fragments"] if f["block_id"] == b["block_id"]]
            self.assertEqual(portions[0]["start_offset"], 0)
            self.assertEqual(portions[-1]["end_offset"], len(b["text"]))
            self.assertTrue(all(a["end_offset"] == z["start_offset"] for a, z in zip(portions, portions[1:])))
        self.assertTrue(result["chunks"][0]["fragments"][0]["continues_next"])

    def test_html_text_order_and_hidden_script(self):
        source = self.root / "sample.html"
        source.write_text('<html><head><title>Title</title></head><body><h1>Heading</h1><p>Some<b>thing</b> &amp; more.</p><script>ignore me</script><table><tr><td>Left</td><td>Right</td></tr></table><p>End.</p></body></html>')
        result, text, blocks = self.run_book(source)
        self.assertEqual(text, "Heading\n\nSomething & more.\n\nLeft\tRight\n\nEnd.")
        self.assertEqual(result["metadata"]["title"], "Title")
        self.assertEqual(blocks[2]["kind"], "table_row")

    def test_nonempty_output_is_preserved_and_empty_is_accepted(self):
        source = self.root / "source.txt"
        source.write_text("One paragraph.")
        output = self.root / "out"
        output.mkdir()
        (output / "keep.txt").write_text("Keep me")
        with self.assertRaisesRegex(extract_book.ExtractionError, "refusing to overwrite"):
            extract_book.run(source, output, 40)
        self.assertEqual([p.name for p in output.iterdir()], ["keep.txt"])
        self.assertEqual((output / "keep.txt").read_text(), "Keep me")
        (output / "keep.txt").unlink()
        self.run_book(source)

    def test_cli_pdf_failure_is_brief_and_creates_no_manifest(self):
        source = self.root / "sample.pdf"
        source.write_bytes(b"%PDF-1.7\n")
        process = subprocess.run([sys.executable, str(SCRIPT), str(source), "--output", str(self.root / "out")],
                                 capture_output=True, text=True)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(process.stdout, "")
        self.assertIn("pdftotext", process.stderr)
        self.assertNotIn("Traceback", process.stderr)
        self.assertFalse((self.root / "out").exists())


if __name__ == "__main__":
    unittest.main()
