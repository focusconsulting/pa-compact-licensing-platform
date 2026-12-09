"""What may be uploaded as a document.

The API checks a request against these limits, the bucket's POST policy enforces the
declared size and type, and the scan step checks the file's first bytes match its type.
"""

from __future__ import annotations

import codecs
from datetime import timedelta
from enum import StrEnum

# 20 MiB, so a 20 MB upload fits and a 21 MB upload does not.
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024

# Long enough for 20 MiB on a slow connection. The link can only upload one file, to one new
# location in the bucket.
UPLOAD_LINK_LIFETIME = timedelta(minutes=5)

# Long enough for the browser to follow it at once; a link that leaks is soon useless.
DOWNLOAD_LINK_LIFETIME = timedelta(minutes=1)


class DocumentType(StrEnum):
    """The content types the bucket accepts."""

    PDF = 'application/pdf'
    PNG = 'image/png'
    JPEG = 'image/jpeg'
    CSV = 'text/csv'
    DOCX = 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'


FILE_EXTENSIONS_BY_TYPE: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.PDF: ('.pdf',),
    DocumentType.PNG: ('.png',),
    DocumentType.JPEG: ('.jpg', '.jpeg'),
    DocumentType.CSV: ('.csv',),
    DocumentType.DOCX: ('.docx',),
}

# The bytes each type starts with. DOCX is a ZIP archive; the malware scan looks inside it.
_FIRST_BYTES_BY_TYPE: dict[DocumentType, bytes] = {
    DocumentType.PDF: b'%PDF-',
    DocumentType.PNG: b'\x89PNG\r\n\x1a\n',
    DocumentType.JPEG: b'\xff\xd8\xff',
    DocumentType.DOCX: b'PK\x03\x04',
}


def first_bytes_match_content_type(content_type: str, first_bytes: bytes) -> bool:
    """Return whether a file's first bytes are the bytes every file of ``content_type`` starts with.

    A CSV file has no fixed first bytes: it must be UTF-8 text with no NUL byte.
    ``first_bytes`` may end inside a multi-byte character, which is not an error.
    """
    document_type = DocumentType(content_type)
    if document_type is DocumentType.CSV:
        if b'\x00' in first_bytes:
            return False
        try:
            codecs.getincrementaldecoder('utf-8')().decode(first_bytes, final=False)
        except UnicodeDecodeError:
            return False
        return True
    return first_bytes.startswith(_FIRST_BYTES_BY_TYPE[document_type])
