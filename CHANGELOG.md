# Changelog

## [0.0.1] - 2026-12-05

### Added
- **Fast Incremental Directory Scanner (`mtime_ns` + Zero Write Amplification)**: Skip unchanged directories via nanosecond `mtime_ns` (with racy-write protection), diff only modified directories without rewriting unchanged media rows, aggregate dirty directories + ancestor chains incrementally, fix Apple Live Photo negative caching, and scan multiple physical volumes in parallel.
- **Real-Time Linux `inotify` Watcher (`watcher.py`)**: Pure stdlib `ctypes` Linux `inotify` watcher with media/ignore filtering, dynamic subtree registration, debouncing (default 3s), >50-dir burst collapse, ENOSPC quota detection, and `/api/watcher/*` management UI.
- **Library Ignore Rules & `.folioignore`**: Per-library wildcard ignore patterns (`libraries.ignore_patterns`) plus per-directory `.folioignore` files, with automatic deep-scan cleanup when ignore rules change.
- **Deferred Background Metadata Indexer (`meta_index`) & HDD I/O Yield**: Offload GPS EXIF/ISO-6709 and embedded Motion Photo probing from bulk root scans into a 4-thread sequential background job while pausing heavy background workers during active scans.
- **Multi-Folder Album Sources Management**: Track linked folder sources (`album_sources`) alongside manual albums; filter grids per source folder, detect & sync new files, follow folder renames automatically, and remove sources cleanly.
- **Offline GPS Footprint Map & Local ONNX AI / Face Clustering**: SigLIP 2 semantic search, similarity, smart categories & deduplication; SCRFD-500M + ArcFace face clustering; built-in city gazetteer & multi-source basemap auto-probe.
- **Full-Stack Live Photo & HEIC/HEIF Support**: Paired Apple `.heic/.jpg + .mov/.mp4` folding and Android embedded Motion Photos via HTTP `206 Range`, plus optional multi-user auth & per-library RBAC.
- **Refined Folio Shell UI**: Crisp boxed-`F` favicon (`/favicon.ico`), clean `Folio` title & morphing boxed brand mark (`Folio` ⇄ `F`), smooth sidebar collapse transitions, and single-line footer status bar.
