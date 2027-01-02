"""
Helpers that keep uploaded files within the limits in src.common.limits.
"""

import io
import zipfile
from typing import Optional

from fastapi import HTTPException, Request, UploadFile, status

from src.common.limits import (
    ARCHIVE_RATIO_CHECK_MIN_BYTES,
    MAX_ARCHIVE_COMPRESSION_RATIO,
    MAX_ARCHIVE_MEMBERS,
    MAX_ARCHIVE_UNCOMPRESSED_BYTES,
    MAX_ARCHIVE_XML_PART_BYTES,
    MAX_UPLOAD_BYTES,
    MULTIPART_OVERHEAD_BYTES,
    UPLOAD_READ_CHUNK_BYTES,
)

PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"
XML_PART_SUFFIXES = (".xml", ".rels")
# The PDF format allows a few bytes before the header.
PDF_MAGIC_SEARCH_BYTES = 1024


def _too_large(max_bytes: int) -> HTTPException:
    """Build the HTTP 413 error for an upload over the size limit."""
    return HTTPException(
        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        detail=f"File is too large. The maximum size is {max_bytes // (1024 * 1024)} MB.",
    )


def check_content_length(request: Request, max_bytes: int = MAX_UPLOAD_BYTES) -> None:
    """
    Reject a request whose Content-Length header is over the upload limit.

    Args:
        request: Incoming request
        max_bytes: Maximum file size in bytes

    Raises:
        HTTPException: 413 if the declared body size is over the limit
    """
    header: Optional[str] = request.headers.get("content-length")
    if header is None:
        return
    try:
        declared = int(header)
    except ValueError:
        return
    if declared > max_bytes + MULTIPART_OVERHEAD_BYTES:
        raise _too_large(max_bytes)


async def read_upload_limited(file: UploadFile, max_bytes: int = MAX_UPLOAD_BYTES) -> bytes:
    """
    Read an uploaded file in chunks and stop once it passes the size limit.

    Args:
        file: Uploaded file
        max_bytes: Maximum file size in bytes

    Returns:
        File content

    Raises:
        HTTPException: 413 if the file is over the limit
    """
    buffer = bytearray()
    while True:
        chunk = await file.read(UPLOAD_READ_CHUNK_BYTES)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise _too_large(max_bytes)
    return bytes(buffer)


def is_pdf(content: bytes) -> bool:
    """Return True if the content starts with the PDF header."""
    return PDF_MAGIC in content[:PDF_MAGIC_SEARCH_BYTES]


def is_zip(content: bytes) -> bool:
    """Return True if the content starts with the zip local file header."""
    return content.startswith(ZIP_MAGIC)


def check_archive_limits(content: bytes) -> None:
    """
    Check a zip based file (DOCX or XLSX) before a parser expands it.

    Args:
        content: Raw file content

    Raises:
        ValueError: If the file is not a valid zip, or its member count, total
            uncompressed size, an XML part's size or a member's compression
            ratio is over a limit
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            members = archive.infolist()
    except zipfile.BadZipFile as exc:
        raise ValueError("File is not a valid DOCX or XLSX archive.") from exc

    if len(members) > MAX_ARCHIVE_MEMBERS:
        raise ValueError(
            f"Archive has too many parts ({len(members)}). The maximum is {MAX_ARCHIVE_MEMBERS}."
        )

    total = 0
    for member in members:
        total += member.file_size
        if total > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            raise ValueError(
                "Archive content is too large when expanded. "
                f"The maximum is {MAX_ARCHIVE_UNCOMPRESSED_BYTES // (1024 * 1024)} MB."
            )
        if (
            member.filename.lower().endswith(XML_PART_SUFFIXES)
            and member.file_size > MAX_ARCHIVE_XML_PART_BYTES
        ):
            raise ValueError(
                f"Archive part '{member.filename}' is too large when expanded. "
                f"The maximum is {MAX_ARCHIVE_XML_PART_BYTES // (1024 * 1024)} MB."
            )
        if member.file_size > ARCHIVE_RATIO_CHECK_MIN_BYTES:
            ratio = member.file_size / max(member.compress_size, 1)
            if ratio > MAX_ARCHIVE_COMPRESSION_RATIO:
                raise ValueError(
                    f"Archive part '{member.filename}' has an unusual compression ratio "
                    f"({ratio:.0f} to 1). The maximum is {MAX_ARCHIVE_COMPRESSION_RATIO} to 1."
                )
