# Folio

[English](./README.md) · [简体中文](./README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%20%7C%20Starlette%20%7C%20SQLite%20WAL-green.svg)]()
[![Local AI](https://img.shields.io/badge/AI-Local%20ONNX%20Zero%20Upload-orange.svg)]()

**Folio** is a fast, self-hosted NAS photo and video gallery designed for 100k+ media libraries.  
It combines a **native folder tree experience**, **timeline & virtual albums with multi-folder source management**, **Live Photo & HEIC/HEIF support**, **offline GPS footprint map**, **100% local ONNX multimodal AI search & face clustering**, and **optional multi-user RBAC**.

---

## Previews

| Folder Tree & Masonry Photobook | HDR-Safe Lightbox, EXIF & GPS Drawer |
| :---: | :---: |
| ![Folder Tree & Photobook](docs/screenshots/folder-browse.jpg) | ![Lightbox & Info Drawer](docs/screenshots/lightbox-viewer.jpg) |

| Multi-Folder Album Source Manager | Offline GPS Footprint Map & Clustering |
| :---: | :---: |
| ![Album Source Management](docs/screenshots/album-sources.jpg) | ![GPS Footprint Map](docs/screenshots/gps-map.jpg) |

---

## Core Features

- **100k-Scale Indexing & Tiered Caching**
  - SQLite WAL + composite indexes + FTS5 full-text search + natural numeric sorting (`1, 2, 10, 12`).
  - Generates only lightweight `sm` WebP thumbnails on SSD (`480px`) while serving HD previews (`2048px`) from a bounded in-memory LRU cache with JPEG draft acceleration — zero redundant SSD bloat.
- **Dual Folder Tree + Timeline / Albums / Multi-Folder Source Management**
  - Native expandable directory tree with breadcrumbs, branch collapse, `[` / `]` sibling switching, scoped fast-lane scans, and persistent view/scroll restoration.
  - Custom virtual albums support **Multi-Folder Source Management** (`album_sources`): filter album views per source folder, detect and sync newly added disk files, follow folder renames automatically, and remove individual sources safely (preserving overlapping sub-sources and never deleting original disk files).
- **Viewers Built for Large Collections & HDR**
  - Seamless vertical reader with customizable width (`720` / `960` / `1200` / full-screen) and bottom/left/right lightbox thumbnail strips.
  - Fullscreen image viewer (edge-constrained zoom & pan, slideshow) and custom HDR-safe `<video>` player (PiP, playback speed & scrub, auto-next, on-demand H.264 compatibility transcode).
- **Live Photo & Native HEIC/HEIF Support**
  - Detects and folds **Apple Live Photos** (paired `.heic/.jpg + .mov/.mp4` via QuickTime metadata & duration checks) and **Android Motion Photos** (embedded XMP/MP4 streams via zero-copy HTTP `206 Range` `/api/live/{id}`), syncing companion files on rename, move, or recycle.
  - Built-in `pillow-heif` decodes `.heic/.heif` seamlessly for browser viewing while preserving untouched originals on download.
- **Offline GPS Footprint Map (High-Speed HDD Pipeline)**
  - Extracts EXIF GPS (`0x8825`) and QuickTime/MP4 ISO-6709 atoms into a built-in global city gazetteer (zero external geocoding API calls).
  - Optimized legacy `gps_index` pipeline: 64KB fast header/EXIF pre-filter, sequential directory-ordered reads, 4-worker concurrency, 256-item SQLite batch commits, and automatic yielding to background thumbnail warmup.
  - Browser canvas map with concurrent auto-probed basemaps (`Carto`, `AMap` with automatic WGS-84 → GCJ-02 alignment, `ArcGIS`, `OSM`) plus built-in offline vector coastline fallback.
- **100% Local ONNX Multimodal AI & Face Clustering**
  - **Semantic Search, Visual Similarity, Smart Categories & Near-Duplicate Finder** powered locally by `SigLIP 2 Base-256 INT8` (multilingual text-to-image & image-to-image vector retrieval).
  - **People Albums** powered locally by lightweight `InsightFace buffalo_sc` (`det_500m.onnx` + `w600k_mbf.onnx`, ~15.4 MB total, pure-NumPy SCRFD + 5-point ArcFace alignment — no PyTorch or OpenCV needed), supporting face clustering, person renaming, and multi-select merging.
  - Built-in **concurrent source probe & auto-selection** (`auto` / Hugging Face / HF-Mirror / ModelScope) plus offline pre-download manifest and local verification.
- **File Operations & Optional Multi-User RBAC**
  - Hardlink-safe atomic 30-day Recycle Bin (preserves hardlinks on the same volume), file/folder rename, move, copy, and EXIF inspector.
  - Open single-user LAN mode by default (`FOLIO_AUTH_ENABLED=0`); optionally initialize an admin account and per-user library read/write permissions with `scrypt` password hashes and `HttpOnly` session cookies.

---

## Quick Start (Docker Compose)

1. Copy the template configuration files:

```bash
cp .env.example .env
cp docker-compose.example.yml docker-compose.yml
```

2. Edit `.env` (or `docker-compose.yml`) to point `MEDIA_HOST_PATH` to your photo/video directory:

```env
FOLIO_PORT=9096
FOLIO_TZ=UTC
MEDIA_HOST_PATH=/path/to/your/photos
FOLIO_ALLOWED_ROOTS=/media
FOLIO_DEFAULT_LIBRARY=/media
FOLIO_AUTH_ENABLED=0
```

3. Build and start the container (or uncomment `image: ghcr.io/v-hiker/folio:latest` in `docker-compose.yml`):

```bash
docker compose up -d --build
```

4. Open `http://<server-ip>:9096/` in your browser. You can add additional mounted libraries visually under **Settings → Libraries**.

---

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `FOLIO_HOST` | `0.0.0.0` | HTTP bind address inside container |
| `FOLIO_PORT` | `9096` | HTTP listen port |
| `FOLIO_TZ` | `UTC` | Timezone for timeline date grouping and daily schedules (e.g. `Asia/Shanghai`, `America/New_York`) |
| `FOLIO_DATA_DIR` | `/data` | SQLite index, WebP thumbnail cache, and local ONNX models directory |
| `FOLIO_ALLOWED_ROOTS` | `/media` | Comma-separated container mount roots permitted for library browsing |
| `FOLIO_DEFAULT_LIBRARY` | _(empty)_ | Optional path to auto-register as the initial library on first boot |
| `FOLIO_VOLUME_LABELS` | _(empty)_ | Optional display aliases for mount paths (e.g. `/media=Family Photos`) |
| `FOLIO_AUTH_ENABLED` | `0` | Enforce multi-user login (`0` = open single-user mode, `1` = require sign-in) |

---

## Offline AI Model Pre-Download (Optional)

You can download models directly inside **Settings → AI & Recognition** (with automatic latency probing across official & mirror sources), or pre-place the files manually inside `$FOLIO_DATA_DIR/models` and click **Recheck Local Files**:

### Multimodal Search (`SigLIP 2 Base-256 INT8`)
Directory: `data/models/siglip2-base-patch16-256/`

| File | Approx Size | Official URL |
| --- | --- | --- |
| `tokenizer.model` | ~4.2 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/tokenizer.model |
| `vision_model_int8.onnx` | ~95 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/onnx/vision_model_int8.onnx |
| `text_model_int8.onnx` | ~284 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/onnx/text_model_int8.onnx |

### Face Detection & Recognition (`InsightFace buffalo_sc`)
Directory: `data/models/buffalo_sc/`

| File | Approx Size | Official URL |
| --- | --- | --- |
| `det_500m.onnx` | ~2.5 MB | https://huggingface.co/deepghs/insightface/resolve/main/buffalo_s/det_500m.onnx |
| `w600k_mbf.onnx` | ~13.6 MB | https://huggingface.co/deepghs/insightface/resolve/main/buffalo_s/w600k_mbf.onnx |

*(Mirror URLs on `hf-mirror.com` and `modelscope.cn` are also linked directly in the Settings UI.)*

---

## Tech Stack

- **Backend**: Python 3.12 + Starlette + Uvicorn + SQLite WAL / FTS5
- **Media Engine**: Pillow + `pillow-heif` + FFmpeg / FFprobe
- **Local AI**: ONNX Runtime + NumPy + SentencePiece
- **Frontend**: Vanilla HTML5 / CSS3 / JS + Canvas Web Mercator map + vendored Lucide SVG icons

---

## Local Development & Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
node --check app/static/icons.js
node --check app/static/app.js
```

Run locally with custom paths:

```bash
FOLIO_ALLOWED_ROOTS=/tmp/photos FOLIO_DEFAULT_LIBRARY=/tmp/photos FOLIO_DATA_DIR=/tmp/folio_data python -m app.server
```

---

## License

[MIT License](./LICENSE)
