import os
import re
import uuid
import shutil
import asyncio
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse
from auth import require_handshake
from config import UPLOAD_DIR, WORKER_VERSION, cleanup_files
from main import process_single_file, TAGGERS
from mime_guard import verify_upload

router = APIRouter()

# Strip control chars, quotes, backslashes from filenames before they reach
# Content-Disposition. Starlette percent-encodes non-ASCII for filename* but
# does not escape quotes or CR/LF — both can split or smuggle headers.
_HEADER_UNSAFE = re.compile(r'[\x00-\x1f\x7f"\\]')


def sanitize_download_name(name: str, default: str) -> str:
    cleaned = _HEADER_UNSAFE.sub("_", os.path.basename(name or "")).strip()
    return cleaned or default

@router.post("/process", dependencies=[Depends(require_handshake)])
async def process_statement(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    bank: str = Form(None),
    prefix: str = Form(None),
    layout_mode: str = Form(None),
    ocr_mode: str = Form("AUTO"),
):
    verify_upload(file, {".pdf"})
    job_id = str(uuid.uuid4())
    safe_filename = sanitize_download_name(file.filename or "", "upload.pdf")
    input_path = os.path.join(UPLOAD_DIR, f"{job_id}_{safe_filename}")

    if bank is not None and bank not in TAGGERS:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid bank '{bank}'. Allowed values are: {', '.join(TAGGERS.keys())}"
        )

    if ocr_mode is not None and ocr_mode.upper() not in {"AUTO", "FORCE", "SKIP"}:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid ocr_mode '{ocr_mode}'. Allowed values are: AUTO, FORCE, SKIP"
        )

    if layout_mode is not None and layout_mode not in {"1", "2"}:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid layout_mode '{layout_mode}'. Allowed values are: '1', '2'"
        )

    def _save_upload(src, dst: str) -> None:
        with open(dst, "wb") as buf:
            shutil.copyfileobj(src, buf)

    try:
        await asyncio.to_thread(_save_upload, file.file, input_path)

        result = await asyncio.to_thread(
            process_single_file,
            filename=input_path,
            bank=bank,
            prefix=prefix,
            layout_mode=layout_mode or "1",
            ocr_mode=(ocr_mode or "AUTO").upper(),
        )

        if not result.get("success"):
            error_msg = result.get("error", "Unknown processing error")
            background_tasks.add_task(cleanup_files, input_path)
            raise HTTPException(status_code=400, detail=error_msg)

        output_pdf_path = result.get("output")
        
        if not output_pdf_path or not os.path.exists(output_pdf_path):
            background_tasks.add_task(cleanup_files, input_path)
            raise HTTPException(status_code=500, detail="Output file was not generated")

        background_tasks.add_task(cleanup_files, input_path, output_pdf_path)

        root, ext = os.path.splitext(safe_filename)
        download_name = f"{root}_TAGGED{ext or '.pdf'}"

        response = FileResponse(
            output_pdf_path,
            media_type="application/pdf",
            filename=download_name,
        )
        response.headers["X-Worker-Version"] = WORKER_VERSION
        return response

    except HTTPException:
        raise
    except Exception as e:
        background_tasks.add_task(cleanup_files, input_path)
        print(f"[process] Unexpected error: {e}")
        raise HTTPException(status_code=500, detail="An unexpected error occurred while processing the file.")
