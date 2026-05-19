# syntax=docker/dockerfile:1.7
#
# HuggingFace Docker Space für die NiceGUI-Variante von Arten-Beobachter.
# Port 7860 ist HF-Spaces-Standard, das passt zur Lifecycle-Logik in
# app_nicegui.py (port=7860, wenn SPACE_ID gesetzt ist).

FROM python:3.13-slim

# ── System-Pakete (für geopandas / shapely / pyproj) ──────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libgeos-dev \
    libproj-dev \
    libgdal-dev \
    git \
    git-lfs \
    && rm -rf /var/lib/apt/lists/*

# ── HF-Spaces-Konvention: User 1000 ───────────────────────────────────────────
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user \
    PATH=/home/user/.local/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PORT=7860

WORKDIR $HOME/app

# ── Python-Abhängigkeiten ─────────────────────────────────────────────────────
COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

# ── App-Code ──────────────────────────────────────────────────────────────────
COPY --chown=user . .

EXPOSE 7860

# Wichtig: app_nicegui.py liest SPACE_ID/HOST/PORT aus env; HF Spaces setzen
# SPACE_ID automatisch, also bindet die App dort auf 0.0.0.0:7860.
CMD ["python", "app_nicegui.py"]
