import os
import sys
import shutil
from typing import List
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse

from auth import require_handshake
from config import TOOLS_DIR, WORKER_VERSION
from session import new_session_dir
from subprocess_runner import run_subprocess
from mime_guard import verify_upload

router = APIRouter()


@router.post("/process-multi", dependencies=[Depends(require_handshake)])
async def process_multi(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    tool: str = Form(...),
    col_threshold: int = Form(4),
    row_threshold: int = Form(6),
):
    if col_threshold < 0 or row_threshold < 0:
        raise HTTPException(status_code=422, detail="Thresholds must be non-negative.")
    if col_threshold > 1000 or row_threshold > 1000:
        raise HTTPException(status_code=422, detail="Thresholds must be 1000 or less.")

    session_dir = new_session_dir(background_tasks)
    for f in files:
        verify_upload(f, {".xlsx", ".xls"})
        dest = os.path.join(session_dir, os.path.basename(f.filename))
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)

    output_path = os.path.join(session_dir, "Consolidated_Report.xlsx")
    script = os.path.join(TOOLS_DIR, "excel_consolidator", "main.py")
    code, stdout, stderr = await run_subprocess([
        sys.executable, script,
        "--input-dir", session_dir,
        "--output", output_path,
        "--col-threshold", str(col_threshold),
        "--row-threshold", str(row_threshold),
    ])

    if code != 0 or not os.path.exists(output_path):
        raise HTTPException(status_code=400, detail=f"Consolidation failed: {stderr or stdout}")

    response = FileResponse(
        output_path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename="Consolidated_Report.xlsx",
    )
    response.headers["X-Worker-Version"] = WORKER_VERSION
    return response


@router.post("/process-pdf-consolidator", dependencies=[Depends(require_handshake)])
async def process_pdf_consolidator(
    background_tasks: BackgroundTasks,
    excel_file: UploadFile = File(...),
    pdf_files: List[UploadFile] = File(...),
    column: str = Form(None),
):
    session_dir = new_session_dir(background_tasks)
    pdf_dir = os.path.join(session_dir, "pdfs")
    os.makedirs(pdf_dir, exist_ok=True)

    # Validate and save Excel reference file
    verify_upload(excel_file, {".xlsx", ".xls"})
    excel_path = os.path.join(session_dir, os.path.basename(excel_file.filename))
    with open(excel_path, "wb") as out:
        shutil.copyfileobj(excel_file.file, out)

    # Validate and save uploaded PDFs
    for f in pdf_files:
        verify_upload(f, {".pdf"})
        dest = os.path.join(pdf_dir, os.path.basename(f.filename))
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)

    output_path = os.path.join(session_dir, "Consolidated_PDFs.zip")
    script = os.path.join(TOOLS_DIR, "pdf_consolidator", "main.py")
    cmd = [sys.executable, script, "--excel", excel_path, "--pdf-dir", pdf_dir, "--output", output_path]
    if column:
        cmd.extend(["--column", column])

    code, stdout, stderr = await run_subprocess(cmd)

    if code != 0 or not os.path.exists(output_path):
        raise HTTPException(status_code=400, detail=f"PDF consolidation failed: {stderr or stdout}")

    response = FileResponse(output_path, media_type="application/zip", filename="Consolidated_PDFs.zip")
    response.headers["X-Worker-Version"] = WORKER_VERSION
    return response
