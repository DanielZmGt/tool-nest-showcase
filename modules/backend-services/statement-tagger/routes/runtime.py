import os
import re
import shutil
import ast
import zipfile
import asyncio
from typing import List
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, Depends, HTTPException
from fastapi.responses import FileResponse

import pdfplumber
import pytesseract

from auth import require_handshake
from config import WORKER_VERSION
from session import new_session_dir
from sandbox import run_user_script, WALL_CLOCK_TIMEOUT_SECONDS

router = APIRouter()


def _content_type_for(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return {
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "xls": "application/vnd.ms-excel",
        "csv": "text/csv",
        "json": "application/json",
        "zip": "application/zip",
        "pdf": "application/pdf",
        "xml": "application/xml",
        "txt": "text/plain",
    }.get(ext, "application/octet-stream")


# --- Script execution policy ---
# The /run-script endpoint is restricted to the Admin role and is only reachable
# through the AI Agent UI, which itself requires an authenticated Admin session.
# Access is limited to trusted company directors by design — it is NOT a
# public or multi-tenant endpoint.
#
# Because of this trust model, the allowlist and forbidden sets below are
# intentionally permissive compared to a public code-execution sandbox:
#
#   - os, sys, pathlib, shutil, subprocess are allowed so that Admin scripts
#     can perform file operations and spawn child processes (e.g. call CLI tools,
#     run shell commands, process large datasets with external binaries).
#
#   - os.environ is safe to read inside the sandbox because sandbox.py's
#     build_child_env() strips all secrets (SHARED_SECRET_KEY, API keys, etc.)
#     before the child process starts. Only INPUT_DIR, OUTPUT_DIR, and task-
#     specific vars are visible to the script.
#
#   - fork() and execve() remain blocked because they bypass the subprocess
#     abstraction and directly manipulate the process image at the C level —
#     no legitimate admin script needs them; subprocess covers every use case.
#
# If this endpoint is ever made accessible to non-Admin roles or external users,
# this policy MUST be revisited and tightened significantly.
_ALLOWED_MODULES = frozenset({
    "pandas", "openpyxl", "numpy", "pdfplumber", "fitz", "pypdf",
    "PIL", "Pillow", "pytesseract", "os", "sys", "json", "csv", "re",
    "datetime", "pathlib", "zipfile", "xml", "glob", "shutil", "subprocess",
    "collections", "io", "copy", "tempfile", "math", "typing", "traceback",
})

_FORBIDDEN_BUILTINS = frozenset({"eval", "exec", "__import__", "input", "compile"})
_FORBIDDEN_ATTRS = frozenset({
    "fork", "execve",  # C-level process replacement — subprocess covers all legitimate use cases
})


def _static_screen(script: str) -> None:
    """Best-effort static screen. NOT a real sandbox — a ``getattr(__builtins__, ...)``
    chain bypasses this check trivially. The real isolation is in ``sandbox.py``
    (scrubbed env, rlimits, process-group kill). This screen exists only to reject
    obvious misuse early with a clear error message."""
    try:
        tree = ast.parse(script)
    except SyntaxError as e:
        raise HTTPException(status_code=400, detail=f"Syntax Error in script: {e}")

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            module = node.names[0].name if isinstance(node, ast.Import) else (node.module or "")
            base = module.split(".")[0] if module else ""
            if base and base not in _ALLOWED_MODULES:
                raise HTTPException(status_code=400, detail=f"Forbidden module import: {module}")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_BUILTINS:
                raise HTTPException(status_code=400, detail=f"Forbidden built-in function call: {node.func.id}")
            if isinstance(node.func, ast.Attribute) and node.func.attr in _FORBIDDEN_ATTRS:
                raise HTTPException(status_code=400, detail=f"Forbidden attribute call: {node.func.attr}")


def _ocr_single_page(page, dpi: int = 150):
    """OCR a single pdfplumber page, retrying at lower DPI on memory errors."""
    for attempt_dpi in (dpi, 100):
        try:
            img = page.to_image(resolution=attempt_dpi).original
            try:
                return pytesseract.image_to_string(img, lang="spa+eng")
            except pytesseract.TesseractError:
                return pytesseract.image_to_string(img)
        except MemoryError:
            print(f"[OCR] OOM at {attempt_dpi} DPI, retrying lower...")
            continue
        except Exception as e:
            if "calloc" in str(e).lower() or "memory" in str(e).lower():
                print(f"[OCR] Memory error at {attempt_dpi} DPI, retrying lower...")
                continue
            raise
    return ""


def _ocr_preprocess_pdfs(input_dir: str) -> int:
    """Convert scanned PDFs in input_dir to text files via OCR.

    For each PDF, checks if it has extractable text. If a page has little or no
    digital text, it renders the page as an image and runs Tesseract OCR.
    The extracted text is saved as a .txt file alongside the original PDF so the
    user's script can read either format.

    Returns the number of PDFs that were OCR-processed.
    """
    ocr_count = 0
    pdf_paths = [
        os.path.join(input_dir, f)
        for f in os.listdir(input_dir)
        if f.lower().endswith(".pdf")
    ]

    for pdf_path in pdf_paths:
        try:
            all_text = []
            needs_ocr = False

            with pdfplumber.open(pdf_path) as pdf:
                for page in pdf.pages:
                    text = page.extract_text() or ""
                    # Detect garbled text: custom font encoding produces
                    # (cid:XXX) sequences that look like text but are unreadable
                    is_garbled = "(cid:" in text or len(re.findall(r'[a-zA-Z0-9]', text)) < 30
                    if len(text.strip()) < 50 or is_garbled:
                        needs_ocr = True
                        ocr_text = _ocr_single_page(page, dpi=150)
                        all_text.append(ocr_text)
                    else:
                        all_text.append(text)

            if needs_ocr and all_text:
                txt_path = pdf_path.rsplit(".", 1)[0] + "_OCR.txt"
                with open(txt_path, "w", encoding="utf-8") as f:
                    f.write("\n\n--- PAGE BREAK ---\n\n".join(all_text))
                ocr_count += 1

        except Exception as e:
            print(f"[OCR] Failed on {os.path.basename(pdf_path)}: {e}")
            # Fallback: try fitz-based text extraction if pdfplumber fails entirely
            try:
                import fitz
                doc = fitz.open(pdf_path)
                fallback_text = []
                for page in doc:
                    fallback_text.append(page.get_text())
                doc.close()
                if any(t.strip() for t in fallback_text):
                    txt_path = pdf_path.rsplit(".", 1)[0] + "_OCR.txt"
                    with open(txt_path, "w", encoding="utf-8") as f:
                        f.write("\n\n--- PAGE BREAK ---\n\n".join(fallback_text))
                    ocr_count += 1
                    print(f"[OCR] Fallback text extraction succeeded for {os.path.basename(pdf_path)}")
            except Exception as fallback_err:
                print(f"[OCR] Fallback also failed for {os.path.basename(pdf_path)}: {fallback_err}")

    return ocr_count


@router.post("/run-script", dependencies=[Depends(require_handshake)])
async def run_custom_script(
    background_tasks: BackgroundTasks,
    script: str = Form(...),
    output_filename: str = Form("output.xlsx"),
    ocr_preprocess: str = Form("false"),
    files: List[UploadFile] = File(default=[]),
):
    """
    Execute a user-provided Python script inside a per-request session, save any uploaded input files, optionally OCR-process scanned PDFs, run the script in the sandboxed runner, and return the produced output file(s) or a JSON result.
    
    The endpoint:
    - Creates isolated session, input, and output directories.
    - Saves uploaded files into the session input directory.
    - Optionally OCRs scanned PDFs into sibling `_OCR.txt` files when `ocr_preprocess` is enabled.
    - Writes the provided `script` to the session and runs it via the sandbox runner.
    - On successful execution:
      - If no output files are produced, returns a JSON object with the script stdout or a completion message.
      - If a single output file is produced, returns it as a FileResponse with an appropriate content type.
      - If multiple output files are produced, packages them into a ZIP and returns that FileResponse.
    - File responses include `X-Worker-Version` and, when stdout contains content, `X-Script-Summary` (up to 500 chars of summarized stdout).
    
    Parameters:
        background_tasks (BackgroundTasks): FastAPI background task manager (used to create session lifecycle).
        script (str): The Python script source to execute. Markdown code fences are stripped if present.
        output_filename (str): Preferred output filename to select when multiple output files exist (default "output.xlsx").
        ocr_preprocess (str): Flag-like string enabling OCR preprocessing when one of "true", "1", or "yes" (case-insensitive).
        files (List[UploadFile]): Uploaded files to be placed into the session input directory.
    
    Returns:
        FileResponse | dict: A FileResponse for a single output file or a ZIP of multiple outputs, or a JSON-like dict when no files were produced.
    
    Raises:
        HTTPException: 
          - 400 for invalid scripts (too large, or rejected by static checks / syntax errors),
          - 408 if script execution times out,
          - 422 if the script exits with a non-zero status (stderr is included in the error detail).
    """
    session_dir = os.path.abspath(new_session_dir(background_tasks))
    input_dir = os.path.join(session_dir, "input")
    output_dir = os.path.join(session_dir, "output")
    os.makedirs(input_dir, exist_ok=True)
    os.makedirs(output_dir, exist_ok=True)

    # Strip markdown code fences that Gemini sometimes wraps around the script
    script = re.sub(r'^```(?:python|py)?\s*\n', '', script.strip())
    script = re.sub(r'\n```\s*$', '', script.strip())

    if len(script) > 100_000:
        raise HTTPException(status_code=400, detail="Script too large (max 100KB).")

    _static_screen(script)

    for f in files:
        if f.filename and f.size and f.size > 0:
            safe_name = os.path.basename(f.filename)
            dest = os.path.join(input_dir, safe_name)
            with open(dest, "wb") as out:
                shutil.copyfileobj(f.file, out)

    # OCR pre-processing: convert scanned PDFs to readable text files
    ocr_done = False
    if ocr_preprocess.lower() in ("true", "1", "yes"):
        ocr_count = _ocr_preprocess_pdfs(input_dir)
        if ocr_count > 0:
            ocr_done = True
            print(f"[OCR] Pre-processed {ocr_count} scanned PDF(s)")

    script_path = os.path.join(session_dir, "script.py")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(script)

    try:
        extra_env = {"OCR_DONE": "1"} if ocr_done else None
        returncode, stdout_bytes, stderr_bytes = await run_user_script(
            script_path=script_path,
            cwd=session_dir,
            input_dir=input_dir,
            output_dir=output_dir,
            extra_env=extra_env,
        )
    except asyncio.TimeoutError:
        raise HTTPException(
            status_code=408,
            detail=f"Script execution timed out ({int(WALL_CLOCK_TIMEOUT_SECONDS)}s limit).",
        )

    stdout_text = stdout_bytes.decode(errors="replace") if stdout_bytes else ""
    stderr_text = stderr_bytes.decode(errors="replace") if stderr_bytes else ""

    if returncode != 0:
        error_msg = stderr_text[-2000:] or "Script failed with no error output."
        # If the error looks like a missing file, append a listing of INPUT_DIR
        # so the diagnosis can suggest the right filename pattern.
        if "FileNotFoundError" in error_msg or "No such file" in error_msg:
            try:
                available = os.listdir(input_dir)
                error_msg += f"\n\n[DEBUG] Files available in INPUT_DIR: {available}"
            except Exception:
                pass
        raise HTTPException(status_code=422, detail=f"Script error (exit {returncode}):\n{error_msg}")

    output_files = [f for f in os.listdir(output_dir) if os.path.isfile(os.path.join(output_dir, f))]

    if not output_files:
        return {"result": stdout_text or "Script completed but produced no output files."}

    if len(output_files) == 1:
        target = output_files[0]
        target_path = os.path.join(output_dir, target)
        response = FileResponse(
            target_path,
            media_type=_content_type_for(target),
            filename=target,
        )
        if stdout_text.strip():
            summary = " | ".join(line.strip() for line in stdout_text.splitlines() if line.strip())[:500]
            response.headers["X-Script-Summary"] = summary
        response.headers["X-Worker-Version"] = WORKER_VERSION
        return response

    target = output_filename if output_filename in output_files else output_files[0]
    zip_name = os.path.splitext(target)[0] + "_output.zip"
    zip_path = os.path.join(session_dir, zip_name)

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fname in output_files:
            zf.write(os.path.join(output_dir, fname), fname)

    response = FileResponse(zip_path, media_type="application/zip", filename=zip_name)
    if stdout_text.strip():
        summary = " | ".join(line.strip() for line in stdout_text.splitlines() if line.strip())[:500]
        response.headers["X-Script-Summary"] = summary
    response.headers["X-Worker-Version"] = WORKER_VERSION
    return response
