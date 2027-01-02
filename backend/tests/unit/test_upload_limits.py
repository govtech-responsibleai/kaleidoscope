"""
Unit tests for upload size checks, archive checks and parsing limits.
"""

import io
import zipfile

import pandas as pd
import pytest
from docx import Document as DocxDocument
from fastapi import HTTPException, UploadFile
from pypdf import PdfWriter

from src.common.limits import (
    MAX_ARCHIVE_XML_PART_BYTES,
    MAX_QUESTION_TEXT_CHARS,
    MAX_UPLOAD_QUESTION_ROWS,
)
from src.common.services import document_processor, upload_guard
from src.common.services.document_processor import DocumentProcessor
from src.common.services.upload_guard import check_archive_limits, read_upload_limited
from src.query_generation.services.question_file_parser import QuestionFileParser

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def build_text_pdf(text: str) -> bytes:
    """Build a one-page PDF that shows the given text."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)


def build_blank_pdf(pages: int) -> bytes:
    """Build a PDF with the given number of blank pages."""
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=612, height=792)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def build_docx(paragraphs: list[str]) -> bytes:
    """Build a DOCX file with the given paragraphs."""
    doc = DocxDocument()
    for paragraph in paragraphs:
        doc.add_paragraph(paragraph)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def build_xlsx(rows: list[dict]) -> bytes:
    """Build an XLSX file with the given rows."""
    buffer = io.BytesIO()
    pd.DataFrame(rows).to_excel(buffer, index=False, engine="openpyxl")
    return buffer.getvalue()


def build_zip(members: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    """Build a zip archive with the given members."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def highly_compressible_archive() -> bytes:
    """Build an archive with one large member that compresses very well."""
    return build_zip({"[Content_Types].xml": b"<Types/>", "word/document.xml": b"\0" * (4 * 1024 * 1024)})


class TestReadUploadLimited:
    """Tests for chunked upload reading."""

    @pytest.mark.asyncio
    async def test_returns_content_within_limit(self):
        upload = UploadFile(file=io.BytesIO(b"x" * 100), filename="a.txt")
        assert await read_upload_limited(upload, max_bytes=100) == b"x" * 100

    @pytest.mark.asyncio
    async def test_rejects_content_over_limit_with_413(self):
        upload = UploadFile(file=io.BytesIO(b"x" * 101), filename="a.txt")
        with pytest.raises(HTTPException) as exc_info:
            await read_upload_limited(upload, max_bytes=100)
        assert exc_info.value.status_code == 413


class TestArchiveLimits:
    """Tests for zip checks before DOCX and XLSX parsing."""

    def test_accepts_normal_archive(self):
        check_archive_limits(build_docx(["Hello"]))

    def test_rejects_archive_with_excessive_compression_ratio(self):
        with pytest.raises(ValueError, match="compression ratio"):
            check_archive_limits(highly_compressible_archive())

    def test_rejects_archive_with_excessive_uncompressed_size(self, monkeypatch):
        monkeypatch.setattr(upload_guard, "MAX_ARCHIVE_UNCOMPRESSED_BYTES", 1000)
        archive = build_zip({"a.xml": b"a" * 600, "b.xml": b"b" * 600}, compression=zipfile.ZIP_STORED)
        with pytest.raises(ValueError, match="too large when expanded"):
            check_archive_limits(archive)

    def test_rejects_xml_part_over_part_limit(self):
        oversized_xml = b"<w:p/>" * (MAX_ARCHIVE_XML_PART_BYTES // 6 + 1)
        archive = build_zip({"word/document.xml": oversized_xml}, compression=zipfile.ZIP_STORED)
        with pytest.raises(ValueError, match="part 'word/document.xml' is too large"):
            check_archive_limits(archive)

    def test_part_limit_applies_only_to_xml_parts(self):
        image = b"\x89PNG" + b"\0" * MAX_ARCHIVE_XML_PART_BYTES
        check_archive_limits(build_zip({"word/media/image1.png": image}, compression=zipfile.ZIP_STORED))

    def test_rejects_archive_with_too_many_members(self, monkeypatch):
        monkeypatch.setattr(upload_guard, "MAX_ARCHIVE_MEMBERS", 2)
        archive = build_zip({f"part{i}.xml": b"x" for i in range(3)})
        with pytest.raises(ValueError, match="too many parts"):
            check_archive_limits(archive)

    def test_docx_processing_rejects_highly_compressed_archive(self):
        with pytest.raises(ValueError, match="compression ratio"):
            DocumentProcessor.process_document(highly_compressible_archive(), DOCX_TYPE, "doc.docx")

    def test_xlsx_parsing_rejects_highly_compressed_archive(self):
        with pytest.raises(ValueError, match="compression ratio"):
            QuestionFileParser.parse_file(highly_compressible_archive(), XLSX_TYPE, "questions.xlsx")


class TestDocumentProcessorLimits:
    """Tests for KB document parsing with limits."""

    def test_parses_pdf(self):
        text, page_count = DocumentProcessor.process_document(
            build_text_pdf("Hello Kaleidoscope"), "application/pdf", "doc.pdf"
        )
        assert "Hello Kaleidoscope" in text
        assert page_count == 1

    def test_parses_docx(self):
        text, _ = DocumentProcessor.process_document(
            build_docx(["First paragraph", "Second paragraph"]), DOCX_TYPE, "doc.docx"
        )
        assert text == "First paragraph\n\nSecond paragraph"

    def test_rejects_pdf_name_without_pdf_content(self):
        with pytest.raises(ValueError, match="not a valid PDF"):
            DocumentProcessor.process_document(b"plain text", "application/pdf", "doc.pdf")

    def test_rejects_docx_name_without_zip_content(self):
        with pytest.raises(ValueError, match="not a valid DOCX"):
            DocumentProcessor.process_document(b"plain text", DOCX_TYPE, "doc.docx")

    def test_rejects_pdf_over_page_limit(self, monkeypatch):
        monkeypatch.setattr(document_processor, "MAX_PDF_PAGES", 2)
        with pytest.raises(ValueError, match="too many pages"):
            DocumentProcessor.process_document(build_blank_pdf(3), "application/pdf", "doc.pdf")

    def test_rejects_text_over_length_limit(self, monkeypatch):
        monkeypatch.setattr(document_processor, "MAX_EXTRACTED_TEXT_CHARS", 10)
        with pytest.raises(ValueError, match="text is too long"):
            DocumentProcessor.process_document(b"a" * 11, "text/plain", "notes.txt")


class TestQuestionFileLimits:
    """Tests for question file parsing with limits."""

    def test_parses_xlsx(self):
        content = build_xlsx([{"question": "What is AI?", "type": "typical"}])
        questions = QuestionFileParser.parse_file(content, XLSX_TYPE, "questions.xlsx")
        assert questions == [{"text": "What is AI?", "type": "typical"}]

    def test_rejects_csv_over_row_limit(self):
        rows = "\n".join(f"Question {i}" for i in range(MAX_UPLOAD_QUESTION_ROWS + 1))
        content = f"question\n{rows}\n".encode()
        with pytest.raises(ValueError, match="too many rows"):
            QuestionFileParser.parse_file(content, "text/csv", "questions.csv")

    def test_accepts_csv_at_row_limit(self):
        rows = "\n".join(f"Question {i}" for i in range(MAX_UPLOAD_QUESTION_ROWS))
        content = f"question\n{rows}\n".encode()
        questions = QuestionFileParser.parse_file(content, "text/csv", "questions.csv")
        assert len(questions) == MAX_UPLOAD_QUESTION_ROWS

    def test_rejects_json_over_row_limit(self):
        items = ",".join('{"question": "Q"}' for _ in range(MAX_UPLOAD_QUESTION_ROWS + 1))
        with pytest.raises(ValueError, match="too many rows"):
            QuestionFileParser.parse_file(f"[{items}]".encode(), "application/json", "q.json")

    def test_rejects_xlsx_over_row_limit(self, monkeypatch):
        from src.query_generation.services import question_file_parser

        monkeypatch.setattr(question_file_parser, "MAX_UPLOAD_QUESTION_ROWS", 2)
        content = build_xlsx([{"question": f"Q{i}"} for i in range(3)])
        with pytest.raises(ValueError, match="too many rows"):
            QuestionFileParser.parse_file(content, XLSX_TYPE, "questions.xlsx")

    def test_rejects_question_over_length_limit(self):
        content = f"question\n{'a' * (MAX_QUESTION_TEXT_CHARS + 1)}\n".encode()
        with pytest.raises(ValueError, match="question is too long"):
            QuestionFileParser.parse_file(content, "text/csv", "questions.csv")

    def test_rejects_excel_name_without_xlsx_content(self):
        with pytest.raises(ValueError, match="Only .xlsx"):
            QuestionFileParser.parse_file(b"not a workbook", XLSX_TYPE, "questions.xls")
