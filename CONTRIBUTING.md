# Contributing to Folio

Thank you for your interest in contributing to **Folio**!

## Design Principles

1. **Zero Cloud Dependency**: Indexing, thumbnailing, reverse geocoding, multimodal semantic search (`SigLIP 2`), and face clustering (`InsightFace buffalo_sc`) all execute strictly locally without uploading media or metadata externally.
2. **Disk & Boundary Safety**: Every filesystem read, rename, move, copy, recycle, and download operation must validate canonical paths via `assert_within_allowed_roots()` and never bypass per-library permissions.
3. **100k-Scale I/O Discipline**: Avoid redundant SSD caches or random-seek full-library passes on spinning disks; batch database writes and respect foreground user interactivity (`ThumbEngine.is_fg_busy()`).

## Local Development & Checks

1. Install Python dependencies and ensure `ffmpeg` is available on `PATH`, then run unit tests and JS syntax checks:

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
node --check app/static/icons.js
node --check app/static/app.js
```

2. When modifying static frontend assets, keep `VERSION` in `app/config.py` and the `?v=` query strings in `app/static/index.html` aligned.
