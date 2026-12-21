"""
Document processing service for extracting text from various file formats.
"""

import io
from typing import Tuple
from pypdf import PdfReader
from docx import Document as DocxDocument

from src.common.limits import MAX_EXTRACTED_TEXT_CHARS, MAX_PDF_PAGES
from src.common.services.upload_guard import check_archive_limits, is_pdf, is_zip


def _text_too_long() -> ValueError:
    """Build the error for extracted text over the length limit."""
    return ValueError(
        f"Document text is too long. The maximum is {MAX_EXTRACTED_TEXT_CHARS:,} characters."
    )


class DocumentProcessor:
    """Service for processing and extracting text from documents."""

    @staticmethod
    def process_pdf(file_content: bytes) -> Tuple[str, int]:
        """
        Extract text from PDF file.

        Args:
            file_content: Binary content of the PDF file

        Returns:
            Tuple of (processed_text, page_count)

        Raises:
            ValueError: If the file is not a PDF, or its page count or text
                length is over a limit
        """
        if not is_pdf(file_content):
            raise ValueError("File content is not a valid PDF.")

        pdf_file = io.BytesIO(file_content)
        reader = PdfReader(pdf_file)

        text_parts = []
        page_count = len(reader.pages)
        if page_count > MAX_PDF_PAGES:
            raise ValueError(
                f"PDF has too many pages ({page_count}). The maximum is {MAX_PDF_PAGES}."
            )

        total_chars = 0
        for page_num, page in enumerate(reader.pages, 1):
            text = page.extract_text()
            if text.strip():
                total_chars += len(text)
                if total_chars > MAX_EXTRACTED_TEXT_CHARS:
                    raise _text_too_long()
                text_parts.append(f"--- Page {page_num} ---\n{text.strip()}")

        processed_text = "\n\n".join(text_parts)
        return processed_text, page_count

    @staticmethod
    def process_docx(file_content: bytes) -> Tuple[str, int]:
        """
        Extract text from DOCX file.

        Args:
            file_content: Binary content of the DOCX file

        Returns:
            Tuple of (processed_text, page_count)
            Note: Page count for DOCX is estimated based on paragraphs

        Raises:
            ValueError: If the file is not a DOCX archive, the archive is over a
                limit, or the text length is over a limit
        """
        if not is_zip(file_content):
            raise ValueError("File content is not a valid DOCX document.")
        check_archive_limits(file_content)

        docx_file = io.BytesIO(file_content)
        doc = DocxDocument(docx_file)

        paragraphs = []
        total_chars = 0
        for para in doc.paragraphs:
            if para.text.strip():
                total_chars += len(para.text)
                if total_chars > MAX_EXTRACTED_TEXT_CHARS:
                    raise _text_too_long()
                paragraphs.append(para.text.strip())

        processed_text = "\n\n".join(paragraphs)

        # Estimate page count (rough estimate: ~10 paragraphs per page)
        page_count = max(1, len(paragraphs) // 10)

        return processed_text, page_count

    @staticmethod
    def process_text(file_content: bytes) -> Tuple[str, None]:
        """
        Process plain text file (TXT, MD).

        Args:
            file_content: Binary content of the text file

        Returns:
            Tuple of (processed_text, None) - no page count for text files
        """
        try:
            # Try UTF-8 first
            text = file_content.decode('utf-8')
        except UnicodeDecodeError:
            # Fallback to latin-1 if UTF-8 fails
            text = file_content.decode('latin-1')

        # Clean up text: normalize line endings, remove excessive whitespace
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        lines = [line.rstrip() for line in text.split('\n')]
        processed_text = '\n'.join(lines).strip()
        if len(processed_text) > MAX_EXTRACTED_TEXT_CHARS:
            raise _text_too_long()

        return processed_text, None

    @staticmethod
    def process_document(file_content: bytes, content_type: str, filename: str) -> Tuple[str, int]:
        """
        Process document based on content type.

        Args:
            file_content: Binary content of the file
            content_type: MIME type of the file
            filename: Original filename (used as fallback for type detection)

        Returns:
            Tuple of (processed_text, page_count)

        Raises:
            ValueError: If file type is not supported, the content does not
                match the declared type, or a limit is passed
        """
        # Normalize content type
        content_type_lower = content_type.lower()
        filename_lower = filename.lower()

        # Determine file type
        if content_type_lower == "application/pdf" or filename_lower.endswith('.pdf'):
            return DocumentProcessor.process_pdf(file_content)

        elif content_type_lower in ["application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                     "application/msword"] or filename_lower.endswith(('.docx', '.doc')):
            return DocumentProcessor.process_docx(file_content)

        elif (content_type_lower.startswith("text/") or
              filename_lower.endswith(('.txt', '.md', '.markdown'))):
            return DocumentProcessor.process_text(file_content)

        else:
            raise ValueError(f"Unsupported file type: {content_type} (filename: {filename})")
