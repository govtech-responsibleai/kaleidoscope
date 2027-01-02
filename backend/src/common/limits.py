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
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MB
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

# Generation jobs (personas and questions)
# The UI offers up to 200 questions per job.
MAX_GENERATION_COUNT = 200
# The UI language picker lists 60 languages.
MAX_GENERATION_LANGUAGES = 60
MAX_LANGUAGE_NAME_CHARS = 64
# Each persona and language pair needs at least one question.
MAX_GENERATION_PERSONA_LANGUAGE_PAIRS = MAX_GENERATION_COUNT
MAX_GENERATION_SAMPLES = 20
MAX_GENERATION_SAMPLE_CHARS = 2000
MAX_MODEL_NAME_CHARS = 200
MAX_INPUT_STYLE_CHARS = 32
