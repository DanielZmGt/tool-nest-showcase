import os
import sys
import shutil
import zipfile
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse

from auth import require_handshake
from config import TOOLS_DIR, WORKER_VERSION
from session import new_session_dir
from subprocess_runner import run_subprocess
from mime_guard import verify_upload, verify_zip_safe

router = APIRouter()


@router.post("/process-generic", dependencies=[Depends(require_handshake)])
async def process_generic(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    tool: str = Form(...),
):
    ALLOWED_TOOLS = {
        "strip-formulas":       {".xlsx", ".xls"},
        "uuid-consolidator":    {".xlsx", ".xls"},
        "uuid-finder":          {".xlsx", ".xls", ".pdf", ".png", ".jpg", ".jpeg"},
        "iva-import-generator": {".zip"},
    }

    if tool not in ALLOWED_TOOLS:
        raise HTTPException(status_code=422, detail="Unknown tool.")

    verify_upload(file, ALLOWED_TOOLS[tool])
    session_dir = new_session_dir(background_tasks)
    safe_filename = os.path.basename(file.filename or "upload")
    input_path = os.path.join(session_dir, safe_filename)

    with open(input_path, "wb") as f:
        shutil.copyfileobj(file.file, f)

    base = os.path.splitext(safe_filename)[0]
    content_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

    if tool == "strip-formulas":
        output_path = os.path.join(session_dir, f"{base}_VALUES.xlsx")
        script = os.path.join(TOOLS_DIR, "strip_formulas", "main.py")
        code, stdout, stderr = await run_subprocess([sys.executable, script, "--file", input_path, "--output", output_path])

    elif tool == "uuid-consolidator":
        output_path = os.path.join(session_dir, f"{base}_CONSOLIDATED.xlsx")
        script = os.path.join(TOOLS_DIR, "uuid_consolidator", "main.py")
        code, stdout, stderr = await run_subprocess([sys.executable, script, "--input-dir", session_dir, "--output", output_path])

    elif tool == "uuid-finder":
        output_path = os.path.join(session_dir, f"{base}_UUIDS.xlsx")
        script = os.path.join(TOOLS_DIR, "uuid_finder", "extract_data.py")
        code, stdout, stderr = await run_subprocess([sys.executable, script, "--file", input_path, "--output", output_path])

    elif tool == "iva-import-generator":
        extract_dir = os.path.join(session_dir, "extracted")
        os.makedirs(extract_dir, exist_ok=True)

        verify_zip_safe(input_path)
        with zipfile.ZipFile(input_path, "r") as zf:
            zf.extractall(extract_dir)

        convert_script = os.path.join(TOOLS_DIR, "iva_generator", "convert_asc_to_xlsx.py")
        code, stdout, stderr = await run_subprocess([sys.executable, convert_script, "--input-dir", extract_dir])
        if code != 0:
            print(f"[generic/iva-import-generator] ASC conversion failed. stderr={stderr!r}")
            raise HTTPException(status_code=400, detail="ASC conversion failed. Ensure the ZIP contains valid .asc files.")

        output_path = os.path.join(session_dir, "IVA_Importaciones.xlsx")
        gen_script = os.path.join(TOOLS_DIR, "iva_generator", "generator_iva.py")
        code, stdout, stderr = await run_subprocess([sys.executable, gen_script, "--input-dir", extract_dir, "--output", output_path])

    if code != 0:
        print(f"[generic/{tool}] Processing failed. stderr={stderr!r} stdout={stdout!r}")
        raise HTTPException(status_code=400, detail="Processing failed. Check the uploaded file and try again.")
    if not os.path.exists(output_path):
        raise HTTPException(status_code=500, detail="Output file was not created.")

    response = FileResponse(output_path, media_type=content_type, filename=os.path.basename(output_path))
    response.headers["X-Worker-Version"] = WORKER_VERSION
    return response
