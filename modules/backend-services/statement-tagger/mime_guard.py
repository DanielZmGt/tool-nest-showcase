"""
MIME validation via magic-byte inspection.

Reads the first bytes of an uploaded file to confirm its actual content type
matches the declared extension, before writing anything to disk.
Guards against polyglot files and extension-spoofing attacks.

Usage:
    verify_upload(file, {".pdf"})            # single allowed type
    verify_upload(file, {".xlsx", ".xls"})   # multiple allowed types
"""

import os
import posixpath
import zipfile
from fastapi import HTTPException, UploadFile

# First-bytes signatures for each supported extension.
# XLSX is ZIP-based (OOXML), so it shares the PK signature with .zip.
_SIGNATURES: dict[str, bytes] = {
    ".pdf":  b"%PDF",
    ".xlsx": b"PK\x03\x04",
    ".xls":  b"\xd0\xcf\x11\xe0",   # OLE2 compound document
    ".zip":  b"PK\x03\x04",
    ".png":  b"\x89PNG",
    ".jpg":  b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}

_READ_BYTES = 8

# ZIP bomb limits applied before extractall().
_MAX_ZIP_MEMBERS = 1000
_MAX_ZIP_UNCOMPRESSED_BYTES = 200 * 1024 * 1024  # 200 MB


def verify_upload(file: UploadFile, allowed_extensions: set[str]) -> None:
    """Verify extension is allowed and file header matches its magic bytes.

    Reads synchronously from file.file (the underlying SpooledTemporaryFile)
    and resets the pointer so callers can still read the full content.
    Raises HTTPException(422) on any violation.
    """
    filename = file.filename or ""
    ext = os.path.splitext(filename)[1].lower()

    if ext not in allowed_extensions:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid file type '{ext}'. Accepted: {', '.join(sorted(allowed_extensions))}",
        )

    expected_sig = _SIGNATURES.get(ext)
    if expected_sig:
        header = file.file.read(_READ_BYTES)
        file.file.seek(0)
        if not header.startswith(expected_sig):
            raise HTTPException(
                status_code=422,
                detail=f"File content does not match declared type '{ext}'. Upload rejected.",
            )


def verify_zip_safe(zip_path: str) -> None:
    """Check a ZIP file for bomb signatures before extracting.

    Raises HTTPException(422) if member count or total uncompressed size
    exceeds safe thresholds.
    """
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = zf.infolist()
            if len(members) > _MAX_ZIP_MEMBERS:
                raise HTTPException(
                    status_code=422,
                    detail=f"ZIP contains too many files ({len(members)}). Maximum allowed: {_MAX_ZIP_MEMBERS}.",
                )
            total_size = sum(m.file_size for m in members)
            if total_size > _MAX_ZIP_UNCOMPRESSED_BYTES:
                raise HTTPException(
                    status_code=422,
                    detail=f"ZIP uncompressed size exceeds the {_MAX_ZIP_UNCOMPRESSED_BYTES // (1024 * 1024)} MB limit.",
                )
            for member in members:
                normalized = posixpath.normpath(member.filename)
                if normalized.startswith(("../", "/")) or normalized == "..":
                    raise HTTPException(
                        status_code=422,
                        detail="ZIP contains unsafe path entries. Upload rejected.",
                    )
    except (zipfile.BadZipFile, FileNotFoundError, PermissionError, OSError):
        raise HTTPException(
            status_code=422,
            detail="Invalid or unreadable ZIP file.",
        )
