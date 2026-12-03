import os
import uuid
import shutil
from fastapi import BackgroundTasks

from config import UPLOAD_DIR


def new_session_dir(background_tasks: BackgroundTasks) -> str:
    """Create a per-request scratch dir under UPLOAD_DIR and schedule its cleanup.

    Cleanup runs via BackgroundTasks, which fire *after* the response has streamed —
    avoiding the lifetime bug a `with`-style ctx manager would introduce with FileResponse.
    """
    session_dir = os.path.join(UPLOAD_DIR, str(uuid.uuid4()))
    os.makedirs(session_dir, exist_ok=True)
    background_tasks.add_task(shutil.rmtree, session_dir, True)
    return session_dir
