#!/usr/bin/env python3
"""Extract a local, unencrypted book into private, traceable reading files.

Standard library only. Extraction is preparation for reading, not evidence of reading.
Offsets in JSON files are zero-based Python character offsets, end-exclusive.
"""

import argparse
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import posixpath
import re
import struct
import sys
import tempfile
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
import zipfile


VERSION = "1.0.0"


class ExtractionError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ExtractionError(message)


def decode(data, encoding="utf-8"):
    try:
        return data.decode(encoding, errors="strict")
    except (UnicodeError, LookupError) as exc:
        raise ExtractionError(f"Cannot decode source strictly as {encoding}: {exc}") from exc


def localname(tag):
    return tag.rsplit("}", 1)[-1]


def xml(data, name):
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ExtractionError(f"Invalid XML in {name}: {exc}") from exc


def block(text, locator, kind="paragraph", **details):
    return {"text": text, "locator": locator, "kind": kind, **details}


class BookHTML(HTMLParser):
    """Keep text order and table rows; leave visual interpretation to the reader."""

    BREAKS = {"p", "div", "section", "article", "h1", "h2", "h3", "h4",
              "h5", "h6", "li", "blockquote", "pre", "dt", "dd", "caption",
              "mbp:pagebreak", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks = []
        self.current = []
        self.line = None
        self.hidden = 0
        self.in_title = False
        self.title = []
        self.rows = 0
        self.images = 0
        self.tables = 0
        self.pre = 0

    def flush(self):
        text = "".join(self.current)
        if not self.pre:
            text = re.sub(r"[ \r\n\f\v]+", " ", text)
            text = re.sub(r" *\t *", "\t", text)
        text = text.strip()
        if text:
            self.blocks.append(block(text, f"html-block[{len(self.blocks) + 1}]",
                                     "table_row" if self.rows else "paragraph",
                                     source_line=self.line))
        self.current = []
        self.line = None

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self.in_title = True
        if tag in {"head", "script", "style"}:
            self.hidden += 1
        if self.hidden:
            return
        if tag in self.BREAKS or tag in {"br", "tr", "table"}:
            self.flush()
        if tag == "pre":
            self.pre += 1
        if tag == "table":
            self.tables += 1
        if tag == "tr":
            self.rows += 1
        if tag in {"td", "th"} and self.current and self.current[-1] != "\t":
            self.current.append("\t")
        if tag == "img":
            self.images += 1

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        if tag in {"head", "script", "style"}:
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag in {"td", "th"}:
            self.current.append("\t")
        if tag in self.BREAKS or tag in {"tr", "table"}:
            self.flush()
        if tag == "tr":
            self.rows = max(0, self.rows - 1)
        if tag == "pre":
            self.pre = max(0, self.pre - 1)

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        if not self.hidden:
            if self.line is None and data.strip():
                self.line = self.getpos()[0]
            self.current.append(data)


def html_blocks(text):
    parser = BookHTML()
    parser.feed(text)
    parser.close()
    parser.flush()
    return parser.blocks, {"title": "".join(parser.title).strip(),
                           "image_count": parser.images, "table_count": parser.tables}


def zip_read(archive, name):
    try:
        return archive.read(name)
    except KeyError as exc:
        raise ExtractionError(f"Archive member is missing: {name}") from exc
    except RuntimeError as exc:
        raise ExtractionError(f"Encrypted/unreadable archive member {name}; stop. {exc}") from exc


def member_path(base, href):
    parts = urlsplit(href)
    require(not parts.scheme and not parts.netloc, f"External EPUB resource unsupported: {href}")
    path = unquote(parts.path)
    require(not path.startswith("/") and "\\" not in path, f"Unsafe EPUB path: {href}")
    result = posixpath.normpath(posixpath.join(posixpath.dirname(base), path))
    require(result not in {"", ".", ".."} and not result.startswith("../"),
            f"EPUB path escapes archive: {href}")
    return result


def extract_epub(data):
    import io
    units, warnings = [], []
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(not any(info.flag_bits & 1 for info in archive.infolist()),
                "Encrypted EPUB archive detected; extraction stopped. DRM is not bypassed.")
        names = set(archive.namelist())
        if "META-INF/encryption.xml" in names:
            encryption = xml(zip_read(archive, "META-INF/encryption.xml"), "encryption.xml")
            require(not any(localname(e.tag) == "EncryptedData" for e in encryption.iter()),
                    "EPUB encryption/obfuscation detected; extraction stopped. DRM is not bypassed.")
        require("META-INF/rights.xml" not in names,
                "EPUB rights/DRM metadata detected; extraction stopped. Use an authorized unencrypted copy.")
        container = xml(zip_read(archive, "META-INF/container.xml"), "container.xml")
        roots = [e for e in container.iter() if localname(e.tag) == "rootfile"]
        require(bool(roots), "EPUB has no OPF rootfile.")
        opf = member_path("", roots[0].get("full-path", ""))
        package = xml(zip_read(archive, opf), opf)
        metadata = {}
        for parent in package:
            if localname(parent.tag) == "metadata":
                for e in parent:
                    key = localname(e.tag)
                    value = "".join(e.itertext()).strip()
                    if value and key in {"title", "creator", "language", "identifier", "publisher", "date"}:
                        metadata.setdefault(key, []).append(value)
        items = {e.get("id"): e for e in package.iter() if localname(e.tag) == "item"}
        spine = [e for e in package.iter() if localname(e.tag) == "itemref"]
        require(bool(spine), "EPUB has no spine; reading order cannot be established.")
        for index, ref in enumerate(spine, 1):
            item = items.get(ref.get("idref"))
            require(item is not None, f"EPUB spine item is missing: {ref.get('idref')}")
            href = member_path(opf, item.get("href", ""))
            media = item.get("media-type", "")
            require(media in {"application/xhtml+xml", "text/html"},
                    f"Unsupported EPUB spine media {media!r} in {href}; use an existing appropriate extractor.")
            blocks, info = html_blocks(decode(zip_read(archive, href)))
            units.append({"path": href, "locator": f"spine[{index}]", "blocks": blocks,
                          "title": info["title"], "image_count": info["image_count"],
                          "table_count": info["table_count"]})
        warnings.append("Only OPF spine content was extracted; compare non-spine appendices/resources with the source.")
    return units, metadata, warnings


WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def word_text(element):
    name = localname(element.tag)
    if name in {"del", "instrText"}:
        return ""
    if name == "t":
        return element.text or ""
    if name == "tab":
        return "\t"
    if name in {"br", "cr"}:
        return "\n"
    if name in {"footnoteReference", "endnoteReference"}:
        return f"[{name.removesuffix('Reference')}:{element.get(WORD + 'id', '?')}]"
    return "".join(word_text(child) for child in element)


def word_blocks(container, prefix):
    result = []
    for index, child in enumerate(container, 1):
        name = localname(child.tag)
        locator = f"{prefix}/{name}[{index}]"
        if name == "p":
            text = word_text(child).strip()
            if text:
                result.append(block(text, locator))
        elif name == "tbl":
            for row_index, row in enumerate(child.findall(WORD + "tr"), 1):
                cells = ["\n".join(b["text"] for b in word_blocks(cell, locator))
                         for cell in row.findall(WORD + "tc")]
                if any(cells):
                    result.append(block("\t".join(cells), f"{locator}/tr[{row_index}]", "table_row"))
        else:
            result.extend(word_blocks(child, locator))
    return result


def extract_docx(data):
    import io
    units, metadata = [], {}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        require(not any(i.flag_bits & 1 for i in archive.infolist()),
                "Encrypted DOCX archive detected; extraction stopped.")
        document = xml(zip_read(archive, "word/document.xml"), "word/document.xml")
        body = document.find(WORD + "body")
        require(body is not None, "DOCX document body is missing.")
        units.append({"path": "word/document.xml", "locator": "body", "blocks": word_blocks(body, "body"),
                      "image_count": sum(localname(e.tag) in {"drawing", "pict"} for e in body.iter()),
                      "table_count": sum(localname(e.tag) == "tbl" for e in body.iter())})
        for note_type in ("footnote", "endnote"):
            path = f"word/{note_type}s.xml"
            if path not in archive.namelist():
                continue
            root = xml(zip_read(archive, path), path)
            for note in root:
                note_id = note.get(WORD + "id", "?")
                if note.get(WORD + "type", "normal") != "normal" or note_id.startswith("-"):
                    continue
                units.append({"path": path, "locator": f"{note_type}[id={note_id}]",
                              "blocks": word_blocks(note, f"{note_type}[id={note_id}]")})
        if "docProps/core.xml" in archive.namelist():
            for e in xml(zip_read(archive, "docProps/core.xml"), "docProps/core.xml"):
                if e.text:
                    metadata[localname(e.tag)] = e.text
    return units, metadata, ["DOCX tables are flattened by row; notes follow the main body. Headers, footers, comments, tracked deletions and layout are not reading-order body content."]


def palmdoc_decompress(data):
    result = bytearray()
    index = 0
    while index < len(data):
        value = data[index]
        index += 1
        if 1 <= value <= 8:
            require(index + value <= len(data), "Truncated PalmDOC literal run.")
            result.extend(data[index:index + value])
            index += value
        elif value <= 127:
            result.append(value)
        elif value >= 192:
            result.extend((32, value ^ 128))
        else:
            require(index < len(data), "Truncated PalmDOC back-reference.")
            pair = (value << 8) | data[index]
            index += 1
            distance = (pair & 0x3FFF) >> 3
            size = (pair & 7) + 3
            require(0 < distance <= len(result), "Invalid PalmDOC back-reference distance.")
            for _ in range(size):
                result.append(result[-distance])
    return bytes(result)


def strip_trailing(data, flags):
    remaining = flags >> 1
    while remaining:
        if remaining & 1:
            size, shift, terminated = 0, 0, False
            for value in reversed(data[-4:]):
                size |= (value & 127) << shift
                shift += 7
                if value & 128:
                    terminated = True
                    break
            require(terminated and 0 < size <= len(data), "Invalid MOBI trailing-data length.")
            data = data[:-size]
        remaining >>= 1
    if flags & 1:
        require(bool(data), "Missing MOBI multibyte trailer.")
        size = (data[-1] & 3) + 1
        require(size <= len(data), "Truncated MOBI multibyte trailer.")
        data = data[:-size]
    return data


def extract_mobi(data):
    require(len(data) >= 78, "Truncated Palm database header.")
    count = struct.unpack_from(">H", data, 76)[0]
    require(count > 1 and 78 + count * 8 <= len(data), "Invalid Palm database record table.")
    offsets = [struct.unpack_from(">I", data, 78 + i * 8)[0] for i in range(count)] + [len(data)]
    require(offsets[0] >= 78 + count * 8 and all(a < b for a, b in zip(offsets, offsets[1:])),
            "Invalid or unordered Palm database record offsets.")
    header = data[offsets[0]:offsets[1]]
    require(len(header) >= 16, "Truncated PalmDOC header.")
    compression, _, declared_bytes, text_records = struct.unpack_from(">HHIH", header)
    require(struct.unpack_from(">H", header, 12)[0] == 0,
            "Encrypted PalmDOC/MOBI detected; extraction stopped. DRM is not bypassed.")
    require(compression in {1, 2},
            f"MOBI compression {compression} (including HUFF/CDIC) is unsupported; use an already-installed appropriate extractor such as Calibre ebook-convert on an authorized unencrypted copy.")
    require(0 < text_records < count, "PalmDOC text record count exceeds available records.")
    metadata = {"compression": compression, "text_records": text_records,
                "declared_text_bytes": declared_bytes}
    warnings = []
    flags, encoding = 0, "cp1252"
    is_mobi = header[16:20] == b"MOBI"
    if is_mobi:
        require(len(header) >= 40, "Truncated MOBI header.")
        header_size = struct.unpack_from(">I", header, 20)[0]
        require(header_size >= 24 and 16 + header_size <= len(header), "Invalid MOBI header length.")
        codepage = struct.unpack_from(">I", header, 28)[0]
        version = struct.unpack_from(">I", header, 36)[0]
        require(version < 8, "KF8/AZW3 is unsupported; use an already-installed appropriate extractor such as Calibre ebook-convert on an authorized unencrypted copy.")
        require(codepage in {65001, 1252}, f"Unsupported MOBI encoding {codepage}; use an appropriate existing extractor.")
        encoding = {65001: "utf-8", 1252: "cp1252"}[codepage]
        if header_size >= 160:
            require(struct.unpack_from(">I", header, 172)[0] == 0,
                    "MOBI DRM records detected; extraction stopped. DRM is not bypassed.")
        if header_size >= 228:
            flags = struct.unpack_from(">H", header, 242)[0]
        if header_size >= 116 and struct.unpack_from(">I", header, 128)[0] & 0x40:
            start = 16 + header_size
            require(header[start:start + 4] == b"EXTH" and start + 12 <= len(header), "Invalid MOBI EXTH header.")
            length, entries = struct.unpack_from(">II", header, start + 4)
            require(length >= 12 and start + length <= len(header), "Truncated MOBI EXTH header.")
            position = start + 12
            keys = {100: "creator", 101: "publisher", 104: "isbn", 106: "date", 503: "title", 524: "language"}
            for _ in range(entries):
                require(position + 8 <= start + length, "Truncated MOBI EXTH record.")
                kind, size = struct.unpack_from(">II", header, position)
                require(size >= 8 and position + size <= start + length, "Invalid MOBI EXTH record length.")
                value = header[position + 8:position + size]
                if kind == 121 and len(value) == 4:
                    require(struct.unpack(">I", value)[0] == 0xFFFFFFFF,
                            "Hybrid MOBI/KF8 is unsupported; use an existing appropriate extractor such as Calibre ebook-convert on an authorized unencrypted copy.")
                if kind in keys:
                    metadata.setdefault(keys[kind], []).append(decode(value, encoding))
                position += size
        if header_size >= 76 and "title" not in metadata:
            title_start, title_length = struct.unpack_from(">II", header, 84)
            if title_length:
                require(title_start + title_length <= len(header), "MOBI title exceeds header record.")
                metadata["title"] = decode(header[title_start:title_start + title_length], encoding)
        metadata["mobi_version"] = version
    else:
        warnings.append("PalmDOC has no declared encoding; Windows-1252 was assumed. Compare non-ASCII text with the source.")
    raw = bytearray()
    for index in range(1, text_records + 1):
        record = strip_trailing(data[offsets[index]:offsets[index + 1]], flags)
        raw.extend(palmdoc_decompress(record) if compression == 2 else record)
        require(len(raw) <= declared_bytes, "Decompressed text exceeds declared PalmDOC byte count; extraction stopped.")
    require(len(raw) == declared_bytes,
            f"PalmDOC byte count mismatch: declared {declared_bytes}, extracted {len(raw)}; extraction stopped.")
    metadata.update({"decoded_text_bytes": len(raw), "encoding": encoding, "trailing_flags": flags})
    text = decode(raw, encoding)
    if is_mobi:
        blocks, info = html_blocks(text)
        metadata.update({key: value for key, value in info.items() if key != "title"})
    else:
        blocks = plain_blocks(text)
    return [{"path": "text-records", "locator": f"records[1:{text_records}]", "blocks": blocks}], metadata, warnings


def plain_blocks(text):
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return [block(part.strip("\n"), f"paragraph[{index}]")
            for index, part in enumerate(re.split(r"\n[ \t]*\n+", text), 1) if part.strip()]


def extract(source, data):
    suffix = source.suffix.lower()
    if suffix == ".pdf" or data.startswith(b"%PDF-"):
        raise ExtractionError("PDF is unsupported by this helper. Use an already-installed appropriate extractor (for example pdftotext), inspect scanned pages/OCR, and supply an authorized unencrypted text export.")
    if suffix in {".azw3", ".kfx"}:
        raise ExtractionError("KF8/AZW3/KFX is unsupported; use an existing appropriate extractor on an authorized unencrypted copy. DRM is not bypassed.")
    if suffix in {".txt", ".md", ".markdown"}:
        return suffix[1:], [{"path": source.name, "locator": "document", "blocks": plain_blocks(decode(data))}], {}, []
    if suffix in {".html", ".htm", ".xhtml"}:
        blocks, metadata = html_blocks(decode(data))
        return "html", [{"path": source.name, "locator": "document", "blocks": blocks}], metadata, []
    if suffix == ".epub":
        units, metadata, warnings = extract_epub(data)
        return "epub", units, metadata, warnings
    if suffix == ".docx":
        require(data.startswith(b"PK"), "DOCX is not a ZIP package (possibly encrypted); extraction stopped. Supply an authorized unencrypted copy.")
        units, metadata, warnings = extract_docx(data)
        return "docx", units, metadata, warnings
    if suffix in {".mobi", ".pdb", ".prc", ".azw"}:
        units, metadata, warnings = extract_mobi(data)
        return "mobi" if data[60:68] == b"BOOKMOBI" else "palmdoc", units, metadata, warnings
    raise ExtractionError(f"Unsupported source format {suffix!r}. Supply UTF-8 text/Markdown, HTML, EPUB, DOCX, or unencrypted PalmDOC/MOBI compression 1/2.")


def prepare_blocks(units):
    blocks, summaries, position = [], [], 0
    for unit_id, unit in enumerate(units, 1):
        first = len(blocks) + 1
        for item in unit["blocks"]:
            if blocks:
                position += 2
            text = item["text"]
            blocks.append({"block_id": len(blocks) + 1, "unit_id": unit_id,
                           "source": {"file": unit["path"], "unit": unit["locator"],
                                      "locator": item["locator"],
                                      **({"line": item["source_line"]} if item.get("source_line") else {})},
                           "kind": item["kind"], "text": text,
                           "full_text_start": position, "full_text_end": position + len(text)})
            position += len(text)
        total = len(blocks) - first + 1
        summaries.append({"unit_id": unit_id, **{k: v for k, v in unit.items() if k != "blocks"},
                          "block_count": total, "block_start": first if total else None,
                          "block_end": len(blocks) if total else None})
    require(bool(blocks), "No readable text blocks found; no extraction manifest was created.")
    return "\n\n".join(item["text"] for item in blocks), blocks, summaries


def chunk_ranges(text, blocks, limit):
    start, index = 0, 0
    boundaries = [b["full_text_start"] for b in blocks[1:]]
    while start < len(text):
        end = min(start + limit, len(text))
        choices = [boundary for boundary in boundaries if start < boundary <= end]
        if choices and end < len(text):
            end = choices[-1]
        while index < len(blocks) and blocks[index]["full_text_end"] <= start:
            index += 1
        fragments = []
        cursor = index
        while cursor < len(blocks) and blocks[cursor]["full_text_start"] < end:
            b = blocks[cursor]
            left = max(start, b["full_text_start"]) - b["full_text_start"]
            right = min(end, b["full_text_end"]) - b["full_text_start"]
            if right > left:
                fragments.append({"block_id": b["block_id"], "start_offset": left, "end_offset": right,
                                  "continued_from_previous": left > 0,
                                  "continues_next": right < len(b["text"])})
            cursor += 1
        yield start, end, fragments
        start = end


def write_private(path, text):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)


def run(source, output, chunk_chars):
    require(chunk_chars > 0, "--chunk-chars must be positive.")
    require(source.is_file(), f"Source is not a file: {source}")
    require(not output.is_symlink(), "Output directory must not be a symbolic link.")
    require(not output.exists() or (output.is_dir() and not any(output.iterdir())),
            f"Output must be a new or empty directory; refusing to overwrite: {output}")
    data = source.read_bytes()
    file_format, units, metadata, warnings = extract(source, data)
    text, blocks, summaries = prepare_blocks(units)
    warnings.append("Text whitespace/layout may be normalized. Extraction does not establish that the book has been read or understood.")
    output.parent.mkdir(parents=True, exist_ok=True)
    # Stage all files privately. The manifest is written last; failed runs leave no success-looking output.
    with tempfile.TemporaryDirectory(prefix=".book-extract-", dir=output.parent) as temporary:
        stage = Path(temporary)
        os.chmod(stage, 0o700)
        write_private(stage / "full-text.txt", text)
        write_private(stage / "blocks.jsonl", "".join(json.dumps(b, ensure_ascii=False) + "\n" for b in blocks))
        chunks = []
        chunk_dir = stage / "chunks"
        chunk_dir.mkdir(mode=0o700)
        for number, (start, end, fragments) in enumerate(chunk_ranges(text, blocks, chunk_chars), 1):
            path = f"chunks/{number:04d}.txt"
            payload = text[start:end]
            write_private(stage / path, payload)
            chunks.append({"file": path, "start_char": start, "end_char": end,
                           "bytes": len(payload.encode("utf-8")),
                           "sha256": hashlib.sha256(payload.encode("utf-8")).hexdigest(),
                           "block_start": fragments[0]["block_id"] if fragments else None,
                           "block_end": fragments[-1]["block_id"] if fragments else None,
                           "fragments": fragments})
        manifest = {"schema_version": 1, "status": "extracted_requires_reading_and_review",
                    "tool": {"name": "book-to-skill/extract_book", "version": VERSION,
                             "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()},
                    "source": {"name": source.name, "format": file_format, "bytes": len(data),
                               "sha256": hashlib.sha256(data).hexdigest()},
                    "metadata": metadata,
                    "text": {"file": "full-text.txt", "bytes": len(text.encode("utf-8")),
                             "characters": len(text), "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                             "unit_count": len(summaries), "block_count": len(blocks)},
                    "blocks_file": "blocks.jsonl", "units": summaries, "warnings": warnings,
                    "manual_review": {"required": True,
                                      "images": "Compare images, diagrams, captions and any image-only text with the original; no OCR or image interpretation was performed.",
                                      "tables": "Compare table structure, cell order, merged cells and meaning with the original; extracted rows are flattened text."},
                    "offsets": "Zero-based Unicode character offsets; end-exclusive. Chunk concatenation exactly reproduces full-text.txt. Fragment offsets are relative to block text.",
                    "chunk_chars": chunk_chars, "chunks": chunks}
        write_private(stage / "manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        # Recheck after extraction, so a newly populated destination is also protected.
        require(not output.exists() or (output.is_dir() and not any(output.iterdir())),
                f"Output became nonempty; refusing to overwrite: {output}")
        if output.exists():
            output.rmdir()
        stage.rename(output)
        # TemporaryDirectory cleanup tolerates the renamed staging directory.
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", required=True, type=Path, help="New or empty private output directory")
    parser.add_argument("--chunk-chars", default=16000, type=int)
    args = parser.parse_args()
    try:
        result = run(args.source, args.output, args.chunk_chars)
    except (ExtractionError, OSError, zipfile.BadZipFile, struct.error) as exc:
        print(f"Extraction stopped: {exc}", file=sys.stderr)
        return 1
    print(f"Extracted {result['text']['block_count']} blocks into {len(result['chunks'])} chunks: {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
