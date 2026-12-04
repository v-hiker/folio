# Changelog

## [2.5.4] - 2026-12-05

### Added
- **Multi-Folder Album Sources Management**: Track linked folder sources (`album_sources`) alongside legacy/manual folder groupings; filter album grids per source folder, detect & sync new files, follow folder renames automatically, and remove sources cleanly with overlap preservation and zero disk deletion.
- **High-Speed Legacy GPS Indexer (`gps_index`)**: Sequential `dir_path`-ordered disk scanning, 64KB JPEG/TIFF `0x8825`, PNG `eXIf`, WebP `VP8X` pre-filtering, 4-thread concurrent header probing, 256-item batched SQLite commits, and cooperative background thumbnail warmup yielding.
- **Concurrent Auto-Probe for Models & Maps**: Automatically benchmark Hugging Face, HF-Mirror, and ModelScope reachability on `auto` model downloads, and race `Carto` / `AMap` / `ArcGIS` basemap tiles client-side with built-in offline coastline vector fallback.

### Changed
- Standardized open-source packaging with `requirements.txt`, neutral default `Dockerfile` / `.env.example` / `docker-compose.example.yml`, bilingual `README.md` + `README.zh-CN.md`, CI & multi-arch GHCR workflows.
- Generalized UI copy and default `SMART_CATEGORIES` presets for broad personal photo/media collections.

## [2.5.0] - 2026-12-04

### Added
- Offline GPS Footprint Map (`geo.py`, EXIF + ISO-6709 parsing, built-in global city gazetteer, canvas map with cluster pins & GCJ-02 alignment).
- Local ONNX Face Detection & Person Clustering (`faces.py`, SCRFD-500M + ArcFace MobileFaceNet, person wall, rename & merge).
- Optional Multi-User Authentication & Per-Library RBAC (`auth.py`, `scrypt` password hashing, `HttpOnly` sessions, isolated user favorites & private albums).

## [2.4.0] - 2026-12-04

### Added
- Full-stack Live Photo support (paired Apple `.heic/.jpg + .mov/.mp4` folding & Android embedded MP4 Motion Photos via HTTP `206 Range` `/api/live/{id}`).
- Native HEIC/HEIF decoding via `pillow-heif` with transparent browser JPEG conversion and untouched original downloads.
