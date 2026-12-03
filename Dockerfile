# Native Python Base Image for a dedicated Python API
FROM python:3.11-slim-bookworm

# Unbuffer logs so we can see print statements in Railway immediately without delay
ENV PYTHONUNBUFFERED=1

# Create a non-root application user for strict security
RUN groupadd -r appgroup && useradd -r -g appgroup appuser

# 1. Install system dependencies needed for Python OCR and PDF processing
# This is WHY we use Railway: Vercel does not allow installing these system packages.
RUN apt-get update && apt-get install -y \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-spa \
    poppler-utils \
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Ensure correct permissions for the app and the upload directories BEFORE switching to user.
# chmod is required because COPY from a Windows host can strip the owner-write bit,
# leaving directories at mode 555 — appuser would own remote_uploads but be unable to write.
RUN mkdir -p /app/remote_uploads && \
    chown -R appuser:appgroup /app && \
    chmod -R u+w /app

# Switch to standard user to isolate permissions (Protection against Container-Escape RCE)
USER appuser

# 2. Setup Python Virtual Environment and Install Dependencies
# We use a venv to safely adhere to PEP-668 standards without global breaking args
RUN python -m venv /app/venv
ENV PATH="/app/venv/bin:$PATH"

COPY --chown=appuser:appgroup modules/backend-services/statement-tagger/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# 3. Copy the main statement-tagger microservice
COPY --chown=appuser:appgroup modules/backend-services/statement-tagger/ ./

# 4. Copy all other tool scripts into /app/tools/
COPY --chown=appuser:appgroup modules/backend-services/strip-formulas/main.py ./tools/strip_formulas/main.py
COPY --chown=appuser:appgroup modules/backend-services/uuid-consolidator/main.py ./tools/uuid_consolidator/main.py
COPY --chown=appuser:appgroup modules/backend-services/uuid-finder/extract_data.py ./tools/uuid_finder/extract_data.py
COPY --chown=appuser:appgroup modules/backend-services/excel-consolidator/main.py ./tools/excel_consolidator/main.py
COPY --chown=appuser:appgroup modules/backend-services/pdf-consolidator/main.py ./tools/pdf_consolidator/main.py
COPY --chown=appuser:appgroup modules/backend-services/sat-description-extractor/extract_data.py ./tools/sat_extractor/extract_data.py
COPY --chown=appuser:appgroup modules/backend-services/iva-import-generator/convert_asc_to_xlsx.py ./tools/iva_generator/convert_asc_to_xlsx.py
COPY --chown=appuser:appgroup modules/backend-services/iva-import-generator/generator_iva.py ./tools/iva_generator/generator_iva.py

# Note: No post-COPY permission fix is needed here. The mkdir+chown on line 23-24
# runs as root BEFORE the USER switch, setting /app/remote_uploads to appuser:appgroup.
# COPY --chown preserves ownership for all copied files, so no root re-escalation is required.

# 5. Configure Networking
# Railway provides the PORT env var. We MUST bind to 0.0.0.0
ENV PORT=8080
EXPOSE 8080

# 6. Start the FastAPI Server directly for proper termination signal handling
CMD ["python", "app.py"]
