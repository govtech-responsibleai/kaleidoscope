"""
Limits for uploads, parsing and long-running work.

All size, count and concurrency limits live here so that they are easy to find
and change in one place.
"""

# Uploads (KB documents and question files)
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB
UPLOAD_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB
# The multipart body is a little larger than the file it carries.
MULTIPART_OVERHEAD_BYTES = 64 * 1024

# Zip based formats (DOCX and XLSX)
MAX_ARCHIVE_MEMBERS = 1000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 30 * 1024 * 1024  # 30 MB
# XML parts are parsed into an in-memory tree that can be many times larger
# than the XML bytes, so each XML part has its own smaller limit.
MAX_ARCHIVE_XML_PART_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_ARCHIVE_COMPRESSION_RATIO = 100
# Small members can compress very well. The ratio check applies only to
# members that expand to more than this size.
ARCHIVE_RATIO_CHECK_MIN_BYTES = 1024 * 1024  # 1 MB

# KB document parsing
MAX_PDF_PAGES = 500
MAX_EXTRACTED_TEXT_CHARS = 5_000_000

# Question uploads
MAX_UPLOAD_QUESTION_ROWS = 5000
MAX_QUESTION_TEXT_CHARS = 10_000

# QA runs
MAX_QA_QUESTION_IDS = 5000
MAX_CONCURRENT_QA_RUNS_PER_USER = 3
MAX_CONCURRENT_QA_RUNS = 10

# Persona sampling
MAX_NEMOTRON_SAMPLE_SIZE = 100
