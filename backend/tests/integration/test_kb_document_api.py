"""
Integration tests for the knowledge base upload endpoint.
"""

import io

import pytest

from src.common.limits import MAX_UPLOAD_BYTES
from tests.unit.test_upload_limits import build_docx, build_text_pdf, highly_compressible_archive

pytestmark = [pytest.mark.integration]

DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class TestKBDocumentUploadAPI:
    """Integration tests for KB document upload limits and parsing."""

    def _upload(self, test_client, target_id, filename, content, content_type):
        return test_client.post(
            f"/api/v1/targets/{target_id}/knowledge-base/upload",
            files={"file": (filename, io.BytesIO(content), content_type)},
        )

    def test_upload_pdf_creates_document(self, test_client, sample_target):
        response = self._upload(test_client, sample_target.id, "doc.pdf", build_text_pdf("Policy text"), "application/pdf")

        assert response.status_code == 201
        body = response.json()
        assert body["page_count"] == 1
        assert body["filename"] == "doc.pdf"

    def test_upload_docx_creates_document(self, test_client, sample_target):
        response = self._upload(test_client, sample_target.id, "doc.docx", build_docx(["Policy text"]), DOCX_TYPE)

        assert response.status_code == 201

    def test_upload_over_size_limit_returns_413(self, test_client, sample_target):
        content = b"a" * (MAX_UPLOAD_BYTES + 1)
        response = self._upload(test_client, sample_target.id, "notes.txt", content, "text/plain")

        assert response.status_code == 413

    def test_upload_highly_compressed_docx_returns_400(self, test_client, sample_target):
        response = self._upload(test_client, sample_target.id, "doc.docx", highly_compressible_archive(), DOCX_TYPE)

        assert response.status_code == 400
        assert "compression ratio" in response.json()["detail"]

    def test_upload_pdf_name_with_other_content_returns_400(self, test_client, sample_target):
        response = self._upload(test_client, sample_target.id, "doc.pdf", b"plain text", "application/pdf")

        assert response.status_code == 400
