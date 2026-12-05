(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));
  const icon = (name, size = 16, cls = "") =>
    window.FolioIcons ? window.FolioIcons.svg(name, size, cls) : "";

  const UI_STATE_KEY = "folio_ui_state_v1";
  const UI_STATE_ENABLED_KEY = "folio_ui_state_enabled";
  const UI_VIEWS = ["timeline", "browse", "favorites", "recent", "albums", "people", "map", "smart", "ai_duplicates", "trash"];
  const UI_SORTS = ["name", "mtime", "count", "size"];
  const UI_ORDERS = ["asc", "desc"];
  const UI_MEDIA_KINDS = ["all", "image", "video", "live"];
  const UI_COVER_STYLES = ["single", "collage"];
  const UI_RECENT_SUBS = ["dirs", "files"];
  const UI_ALBUM_VIEW_MODES = ["photos", "sources"];
  const UI_SEARCH_MODES = ["name", "ai"];
  const UI_PREVIEW_MODES = ["off", "bottom", "left", "right"];
  const UI_READER_WIDTHS = ["720px", "960px", "1200px", "100%"];
  const UI_THEMES = ["light", "dark", "auto"];
  const UI_ACCENTS = ["cobalt", "pine", "terracotta", "slate", "indigo"];
  const UI_FONTS = ["editorial", "sans", "system"];
  const UI_DENSITIES = ["compact", "comfortable", "spacious"];

  function clampScroll(v) {
    const n = Number(v);
    return Number.isFinite(n) && n > 0 ? Math.floor(n) : 0;
  }

  function clampPages(v) {
    const n = Number(v);
    return Number.isFinite(n) && n >= 1 ? Math.min(6, Math.floor(n)) : 1;
  }

  function clampTreeWidth(v) {
    const n = Number(v);
    return Number.isFinite(n) && n >= 180 && n <= 540 ? Math.round(n) : 256;
  }

  function clampGridSize(v) {
    const n = Number(v);
    return Number.isFinite(n) && n >= 120 && n <= 380 ? Math.round(n / 10) * 10 : 180;
  }

  function pickEnum(val, list, fallback) {
    return list.includes(val) ? val : fallback;
  }

  function cleanStrList(arr, max = 150) {
    if (!Array.isArray(arr)) return [];
    const out = [];
    for (const item of arr) {
      if (typeof item !== "string") continue;
      if (!out.includes(item)) out.push(item);
      if (out.length >= max) break;
    }
    return out;
  }

  function normalizeFolderScrolls(rawMap) {
    if (!rawMap || typeof rawMap !== "object" || Array.isArray(rawMap)) return {};
    const entries = [];
    for (const [k, v] of Object.entries(rawMap)) {
      if (typeof k !== "string" || k.length > 512) continue;
      if (typeof v === "number") {
        entries.push([k, { y: clampScroll(v), pages: 1, ts: 0 }]);
      } else if (v && typeof v === "object" && !Array.isArray(v)) {
        const y = clampScroll(v.y);
        const pages = clampPages(v.pages);
        const ts = Number.isFinite(Number(v.ts)) ? Number(v.ts) : 0;
        if (y > 0 || pages > 1) entries.push([k, { y, pages, ts }]);
      }
    }
    entries.sort((a, b) => (b[1].ts || 0) - (a[1].ts || 0));
    return Object.fromEntries(entries.slice(0, 80));
  }

  function normalizeVideoPositions(rawMap) {
    if (!rawMap || typeof rawMap !== "object" || Array.isArray(rawMap)) return {};
    const entries = [];
    for (const [k, v] of Object.entries(rawMap)) {
      if (!/^\d+$/.test(String(k))) continue;
      if (v && typeof v === "object" && !Array.isArray(v)) {
        const t = Number(v.t);
        const ts = Number.isFinite(Number(v.ts)) ? Number(v.ts) : 0;
        if (Number.isFinite(t) && t >= 3) entries.push([String(k), { t: Number(t.toFixed(1)), ts }]);
      }
    }
    entries.sort((a, b) => (b[1].ts || 0) - (a[1].ts || 0));
    return Object.fromEntries(entries.slice(0, 60));
  }

  function normalizeUiState(raw) {
    if (!raw || typeof raw !== "object" || Array.isArray(raw) || !raw.v) return null;
    const vs = raw.viewScrolls && typeof raw.viewScrolls === "object" ? raw.viewScrolls : {};
    const vp = raw.viewPages && typeof raw.viewPages === "object" ? raw.viewPages : {};
    const updatedAtNum = Number(raw.updatedAt);
    let normView = raw.view;
    if (normView === "albums" && raw.albumsSub === "smart") normView = "smart";
    else if (normView === "albums" && raw.albumsSub === "favs") normView = "favorites";
    else if (normView === "albums" && raw.albumsSub === "random") normView = "albums";
    return {
      v: 1,
      updatedAt: Number.isFinite(updatedAtNum) && updatedAtNum > 0 ? updatedAtNum : 0,
      view: pickEnum(normView, UI_VIEWS, "browse"),
      path: typeof raw.path === "string" ? raw.path : "",
      sort: pickEnum(raw.sort, UI_SORTS, "name"),
      order: pickEnum(raw.order, UI_ORDERS, "asc"),
      mediaKind: pickEnum(raw.mediaKind, UI_MEDIA_KINDS, "all"),
      coverStyle: pickEnum(raw.coverStyle, UI_COVER_STYLES, "single"),
      gridSize: clampGridSize(raw.gridSize),
      recentSub: pickEnum(raw.recentSub, UI_RECENT_SUBS, "dirs"),
      albumViewMode: pickEnum(raw.albumViewMode, UI_ALBUM_VIEW_MODES, "photos"),
      curAlbumId: Number.isFinite(Number(raw.curAlbumId)) && Number(raw.curAlbumId) > 0 ? Number(raw.curAlbumId) : null,
      curPersonId: Number.isFinite(Number(raw.curPersonId)) && Number(raw.curPersonId) > 0 ? Number(raw.curPersonId) : null,
      mapLocation: typeof raw.mapLocation === "string" && raw.mapLocation ? raw.mapLocation : null,
      smartCat: typeof raw.smartCat === "string" && raw.smartCat ? raw.smartCat : null,
      searchMode: pickEnum(raw.searchMode, UI_SEARCH_MODES, "name"),
      timelineDay: typeof raw.timelineDay === "string" && raw.timelineDay ? raw.timelineDay : null,
      timelineMonth: typeof raw.timelineMonth === "string" && raw.timelineMonth ? raw.timelineMonth : null,
      navCollapsed: Boolean(raw.navCollapsed),
      treeCollapsed: Boolean(raw.treeCollapsed),
      treeWidth: clampTreeWidth(raw.treeWidth),
      treeSort: pickEnum(raw.treeSort, UI_SORTS, "name"),
      treeOrder: pickEnum(raw.treeOrder, UI_ORDERS, "asc"),
      treeFilter: typeof raw.treeFilter === "string" ? raw.treeFilter.slice(0, 120) : "",
      treeExpanded: cleanStrList(raw.treeExpanded, 150),
      treeScrollTop: clampScroll(raw.treeScrollTop),
      treeScrollLeft: clampScroll(raw.treeScrollLeft),
      viewScrolls: {
        browse: clampScroll(vs.browse),
        timeline: clampScroll(vs.timeline),
        favorites: clampScroll(vs.favorites),
        recent: clampScroll(vs.recent),
        albums: clampScroll(vs.albums),
        people: clampScroll(vs.people),
        map: clampScroll(vs.map),
        smart: clampScroll(vs.smart),
        ai_duplicates: clampScroll(vs.ai_duplicates),
        trash: clampScroll(vs.trash),
      },
      viewPages: {
        timeline: clampPages(vp.timeline),
        recent: clampPages(vp.recent),
        albums: clampPages(vp.albums),
        smart: clampPages(vp.smart),
      },
      folderScrolls: normalizeFolderScrolls(raw.folderScrolls),
      videoPositions: normalizeVideoPositions(raw.videoPositions),
      lbPreviewMode: pickEnum(raw.lbPreviewMode, UI_PREVIEW_MODES, "off"),
      lbPaper: Boolean(raw.lbPaper),
      lbFitFill: raw.lbFitFill === undefined ? true : Boolean(raw.lbFitFill),
      theme: pickEnum(raw.theme, UI_THEMES, "light"),
      accent: pickEnum(raw.accent, UI_ACCENTS, "cobalt"),
      font: pickEnum(raw.font, UI_FONTS, "editorial"),
      density: pickEnum(raw.density, UI_DENSITIES, "comfortable"),
      vpAutoNext: Boolean(raw.vpAutoNext),
      vpVolume: Number.isFinite(Number(raw.vpVolume)) ? Math.max(0, Math.min(1, Number(raw.vpVolume))) : 1,
      vpSpeed: Number.isFinite(Number(raw.vpSpeed)) && Number(raw.vpSpeed) > 0 ? Number(raw.vpSpeed) : 1,
      vpLoop: Boolean(raw.vpLoop),
      readerWidth: pickEnum(raw.readerWidth, UI_READER_WIDTHS, "960px"),
      readerSeamless: Boolean(raw.readerSeamless),
    };
  }

  function loadLocalUiState() {
    try {
      const raw = localStorage.getItem(UI_STATE_KEY);
      if (!raw) return null;
      return normalizeUiState(JSON.parse(raw));
    } catch (_) {
      return null;
    }
  }

  function writeLocalUiState(snap) {
    try {
      localStorage.setItem(UI_STATE_KEY, JSON.stringify(snap));
    } catch (_) {}
  }

  function clearLocalUiState() {
    try {
      localStorage.removeItem(UI_STATE_KEY);
    } catch (_) {}
  }

  function pickLatestUiState(localUi, serverUi) {
    const l = normalizeUiState(localUi);
    const s = normalizeUiState(serverUi);
    if (l && s) return (s.updatedAt || 0) > (l.updatedAt || 0) ? s : l;
    return l || s || null;
  }

  function buildAncestorCandidates(savedPath) {
    if (!savedPath || typeof savedPath !== "string") return [""];
    const norm = savedPath.replace(/\/+$/, "");
    if (!norm) return [""];
    const parts = norm.split("/").filter(Boolean);
    const out = [];
    for (let i = parts.length; i >= 1; i -= 1) {
      out.push("/" + parts.slice(0, i).join("/"));
    }
    out.push("");
    return out;
  }

  const state = {
    view: "browse", // timeline | browse | recent | albums | trash
    path: "",
    sort: localStorage.getItem("folio_sort") || "name",
    order: localStorage.getItem("folio_order") || "asc",
    mediaKind: "all",
    coverStyle: localStorage.getItem("folio_cover_style") || "single",
    // Sub-tabs & filters
    recentSub: "dirs",
    curAlbumId: null,
    curAlbum: null,
    albumSources: [],
    albumSourceFilter: null,
    albumViewMode: pickEnum(localStorage.getItem("folio_album_view_mode"), UI_ALBUM_VIEW_MODES, "photos"),
    albumCache: { albumId: null, sourcesLoaded: false, allPhotos: null, bySource: new Map(), sourcesScrollY: 0 },
    albumTreeFilter: "",
    albumSourceGridState: { query: "", sort: "name" },
    albumSourceModalState: { query: "", tab: "all", sort: "grouped", selectedKeys: new Set() },
    curPersonId: null,
    curPerson: null,
    peopleList: [],
    peopleMergeMode: false,
    peopleMergeSelected: new Set(),
    mapSummary: null,
    mapLocation: null,
    mapBbox: null,
    mapSource: localStorage.getItem("folio_map_source") || "auto",
    resolvedMapSource: null,
    mapAutoProbing: false,
    mapCam: { lat: 34.0, lon: 108.0, zoom: 3.3 },
    mapScreenClusters: [],
    mapTileCache: new Map(),
    smartCat: null,
    searchMode: localStorage.getItem("folio_search_mode") || "name",
    aiSearchQuery: "",
    aiSimilarTarget: null,
    aiReturnView: null,
    dupGroups: [],
    timelineDay: null,
    timelineMonth: null,
    timelineMonthsList: [],
    // Pagination & items
    page: 1,
    hasMore: false,
    loadingMore: false,
    curDir: null,
    siblings: { prev: null, next: null, prev_cross_level: false, next_cross_level: false, index: 0, total: 0 },
    subdirs: [],
    media: [],
    totalMedia: 0,
    // Selection
    selectMode: false,
    selectedIds: new Set(),
    selectedDirs: new Set(),
    lastSelectedDirIdx: -1,
    // Tree
    treeChildren: new Map(),
    treeExpanded: new Set([""]),
    treeFilter: "",
    treeSort: localStorage.getItem("folio_tree_sort") || "name",
    treeOrder: localStorage.getItem("folio_tree_order") || "asc",
    treeCollapsed: false,
    treeWidth: clampTreeWidth(localStorage.getItem("folio_tree_width") || 256),
    treeScrollTop: 0,
    treeScrollLeft: 0,
    // UI State & Scroll Caches
    uiStateEnabled: localStorage.getItem(UI_STATE_ENABLED_KEY) !== "0",
    restoringUiState: true,
    viewScrolls: { browse: 0, timeline: 0, favorites: 0, recent: 0, albums: 0, people: 0, map: 0, smart: 0, ai_duplicates: 0, trash: 0 },
    viewPages: { timeline: 1, recent: 1, albums: 1, people: 1, map: 1, smart: 1 },
    folderScrolls: {},
    videoPositions: {},
    // Lightbox & Progressive Viewer
    lbOpen: false,
    lbIndex: 0,
    lbLoadToken: 0,
    lbPreferOriginal: false,
    lbViewingOrig: false,
    lbZoom: 1,
    lbPanX: 0,
    lbPanY: 0,
    lbPaper: false,
    lbFitFill: localStorage.getItem("folio_lb_fit_fill") !== "0",
    lbSessionFitOverride: null,
    luckyScope: null,
    locatedMediaId: null,
    theme: pickEnum(localStorage.getItem("folio_theme") || "light", UI_THEMES, "light"),
    accent: pickEnum(localStorage.getItem("folio_accent") || "cobalt", UI_ACCENTS, "cobalt"),
    font: pickEnum(localStorage.getItem("folio_font") || "editorial", UI_FONTS, "editorial"),
    density: pickEnum(localStorage.getItem("folio_density") || "comfortable", UI_DENSITIES, "comfortable"),
    lbTranscode: false,
    lbTranscodeMode: "auto",
    lbTranscodeSeek: 0,
    vpScrubbing: false,
    lbPreviewMode: pickEnum(localStorage.getItem("folio_preview_mode") || "off", UI_PREVIEW_MODES, "off"),
    lbLastPreviewPos: pickEnum(localStorage.getItem("folio_last_preview_pos") || "bottom", ["bottom", "left", "right"], "bottom"),
    lbStripHover: false,
    lbBoundaryPrompt: null,
    lbSwitchingDir: false,
    gridSize: clampGridSize(localStorage.getItem("folio_grid_size") || 180),
    lbInfoOpen: false,
    lbHudTimer: null,
    lbSlideTimer: null,
    lbSlideActive: false,
    navCollapsed: localStorage.getItem("folio_nav_collapsed") === "1",
    // Video player prefs & hold-right 3x state
    vpAutoNext: localStorage.getItem("folio_autonext") === "1",
    vpVolume: Number(localStorage.getItem("folio_volume") ?? "1"),
    vpSpeed: Number(localStorage.getItem("folio_speed") ?? "1") || 1,
    vpLoop: localStorage.getItem("folio_vid_loop") === "1",
    vpHasStarted: false,
    vpOsdTimer: null,
    vpHoldTimer: null,
    vpFastForward: false,
    vpSavedRate: 1,
    // Reader & Tasks
    readerOpen: false,
    readerWidth: localStorage.getItem("folio_reader_width") || "960px",
    readerSeamless: localStorage.getItem("folio_reader_seamless") === "1",
    readerObserver: null,
    scanPollTimer: null,
    scanLaunching: false,
    tasksPollTimer: null,
    aiPollTimer: null,
    taskDragging: false,
    lastHealth: null,
    lastAiStatus: null,
    lastFaceStatus: null,
    auth: { enabled: false, has_users: false, needs_setup: false, user: null },
    editingUserId: null,
    userLibsCache: [],
  };

  let uiDebounceTimer = null;
  let uiServerSyncTimer = null;
  let uiStateInputDirty = false;
  let uiStateServerDirty = false;
  let lastSavedUiSnapshot = null;
  let lastSavedUiContentStr = "";
  let lastVidPosSaveAt = 0;

  function getRawDirectLimit() {
    const mb = Number(state.lastHealth && state.lastHealth.cache ? state.lastHealth.cache.raw_direct_mb : 8);
    if (mb >= 9999) return Infinity;
    if (Number.isFinite(mb) && mb > 0) return mb * 1024 * 1024;
    return 2 * 1024 * 1024;
  }

  // --- LAN-First Streaming Batch Thumbnails + Shared Memory LRU + IndexedDB Cache ---
  const BROKEN_THUMB_SVG_URI =
    "data:image/svg+xml;charset=utf-8," +
    encodeURIComponent(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 400">' +
        '<rect width="320" height="400" fill="#F1F3F5"/>' +
        '<rect x="24" y="24" width="272" height="352" rx="6" fill="none" stroke="#D5DAE1" stroke-width="2"/>' +
        '<path d="M120 175h80v55h-80z" fill="none" stroke="#9AA3AF" stroke-width="3"/>' +
        '<circle cx="144" cy="194" r="7" fill="#9AA3AF"/>' +
        '<path d="M126 224l24-22 18 15 12-10 14 17" fill="none" stroke="#9AA3AF" stroke-width="3" stroke-linecap="round"/>' +
        "</svg>"
    );

  function detectHttp2Or3() {
    try {
      const nav = performance.getEntriesByType?.("navigation")?.[0];
      const proto = (nav && nav.nextHopProtocol) || "";
      return /^(h2|h3)/i.test(proto);
    } catch (_) {
      return false;
    }
  }

  function parseBatchThumbUrl(url) {
    if (typeof url !== "string") return null;
    const m = /^\/api\/thumb\/(\d+)\?size=(sm|md)$/.exec(url);
    if (!m) return null;
    const id = Number(m[1]);
    if (!Number.isSafeInteger(id) || id <= 0) return null;
    const size = m[2];
    return { id, size, key: `${size}:${id}` };
  }

  class ThumbDiskCache {
    constructor(dbName = "folio_thumbs_v1", maxEntries = 4000, dropCount = 600) {
      this.dbName = dbName;
      this.storeName = "thumbs";
      this.maxEntries = maxEntries;
      this.dropCount = dropCount;
      this._dbPromise = null;
      this._pendingPuts = new Map();
      this._flushTimer = null;
      this._writeCount = 0;
      this._pruning = false;
      this._disabled = typeof indexedDB === "undefined";
    }

    _open() {
      if (this._disabled) return Promise.resolve(null);
      if (this._dbPromise) return this._dbPromise;
      this._dbPromise = new Promise((resolve) => {
        try {
          const req = indexedDB.open(this.dbName, 1);
          req.onupgradeneeded = () => {
            const db = req.result;
            if (!db.objectStoreNames.contains(this.storeName)) {
              const store = db.createObjectStore(this.storeName, { keyPath: "k" });
              store.createIndex("ts", "ts", { unique: false });
            }
          };
          req.onsuccess = () => resolve(req.result);
          req.onerror = () => {
            this._disabled = true;
            resolve(null);
          };
          req.onblocked = () => resolve(null);
        } catch (_) {
          this._disabled = true;
          resolve(null);
        }
      });
      return this._dbPromise;
    }

    async getMany(entries) {
      const out = new Map();
      if (!entries || !entries.length || this._disabled) return out;
      const db = await this._open();
      if (!db) return out;
      return new Promise((resolve) => {
        try {
          const tx = db.transaction(this.storeName, "readonly");
          const store = tx.objectStore(this.storeName);
          let remaining = entries.length;
          for (const ent of entries) {
            const req = store.get(ent.k);
            req.onsuccess = () => {
              const rec = req.result;
              if (rec && rec.blob && (!ent.sig || !rec.sig || rec.sig === ent.sig)) {
                out.set(ent.k, rec.blob);
              }
              remaining -= 1;
              if (remaining === 0) resolve(out);
            };
            req.onerror = () => {
              remaining -= 1;
              if (remaining === 0) resolve(out);
            };
          }
          tx.onerror = () => resolve(out);
          tx.onabort = () => resolve(out);
        } catch (_) {
          resolve(out);
        }
      });
    }

    queuePut(k, blob, sig = "") {
      if (this._disabled || !k || !blob) return;
      this._pendingPuts.set(k, { k, sig: sig || "", blob, ts: Date.now() });
      if (!this._flushTimer) {
        this._flushTimer = setTimeout(() => {
          this._flushTimer = null;
          this._flushPuts();
        }, 160);
      }
    }

    async _flushPuts() {
      if (this._disabled || !this._pendingPuts.size) return;
      const items = Array.from(this._pendingPuts.values());
      this._pendingPuts.clear();
      const db = await this._open();
      if (!db) return;
      await new Promise((resolve) => {
        try {
          const tx = db.transaction(this.storeName, "readwrite");
          const store = tx.objectStore(this.storeName);
          for (const rec of items) {
            store.put(rec);
          }
          tx.oncomplete = () => {
            this._writeCount += items.length;
            resolve();
          };
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch (_) {
          resolve();
        }
      });
      if (this._writeCount >= 200) {
        this._writeCount = 0;
        this._pruneIfNeeded();
      }
    }

    async _pruneIfNeeded() {
      if (this._disabled || this._pruning) return;
      this._pruning = true;
      try {
        const db = await this._open();
        if (!db) return;
        const count = await new Promise((resolve) => {
          try {
            const tx = db.transaction(this.storeName, "readonly");
            const req = tx.objectStore(this.storeName).count();
            req.onsuccess = () => resolve(Number(req.result) || 0);
            req.onerror = () => resolve(0);
          } catch (_) {
            resolve(0);
          }
        });
        if (count <= this.maxEntries) return;
        const toDrop = Math.max(this.dropCount, count - this.maxEntries);
        await new Promise((resolve) => {
          try {
            const tx = db.transaction(this.storeName, "readwrite");
            const idx = tx.objectStore(this.storeName).index("ts");
            let deleted = 0;
            const req = idx.openCursor();
            req.onsuccess = () => {
              const cursor = req.result;
              if (!cursor || deleted >= toDrop) {
                resolve();
                return;
              }
              cursor.delete();
              deleted += 1;
              cursor.continue();
            };
            req.onerror = () => resolve();
            tx.oncomplete = () => resolve();
            tx.onabort = () => resolve();
          } catch (_) {
            resolve();
          }
        });
      } finally {
        this._pruning = false;
      }
    }

    async deleteByMediaId(mediaId) {
      const kSm = `sm:${mediaId}`;
      const kMd = `md:${mediaId}`;
      this._pendingPuts.delete(kSm);
      this._pendingPuts.delete(kMd);
      if (this._disabled) return;
      const db = await this._open();
      if (!db) return;
      await new Promise((resolve) => {
        try {
          const tx = db.transaction(this.storeName, "readwrite");
          const store = tx.objectStore(this.storeName);
          store.delete(kSm);
          store.delete(kMd);
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch (_) {
          resolve();
        }
      });
    }

    async clear() {
      this._pendingPuts.clear();
      if (this._flushTimer) {
        clearTimeout(this._flushTimer);
        this._flushTimer = null;
      }
      if (this._disabled) return;
      const db = await this._open();
      if (!db) return;
      await new Promise((resolve) => {
        try {
          const tx = db.transaction(this.storeName, "readwrite");
          tx.objectStore(this.storeName).clear();
          tx.oncomplete = () => resolve();
          tx.onerror = () => resolve();
          tx.onabort = () => resolve();
        } catch (_) {
          resolve();
        }
      });
    }
  }

  class ThumbBlobStore {
    constructor(maxEntries = 1000) {
      this.maxEntries = maxEntries;
      this.map = new Map();
    }

    get(url) {
      if (!url) return "";
      const val = this.map.get(url);
      if (!val) return "";
      this.map.delete(url);
      this.map.set(url, val);
      return val;
    }

    set(url, blob) {
      if (!url || !blob) return "";
      const existing = this.map.get(url);
      if (existing) {
        this.map.delete(url);
        this.map.set(url, existing);
        return existing;
      }
      const objUrl = URL.createObjectURL(blob);
      this.map.set(url, objUrl);
      while (this.map.size > this.maxEntries) {
        const oldestKey = this.map.keys().next().value;
        const oldestUrl = this.map.get(oldestKey);
        this.map.delete(oldestKey);
        if (oldestUrl && oldestUrl.startsWith("blob:")) {
          setTimeout(() => {
            try {
              URL.revokeObjectURL(oldestUrl);
            } catch (_) {}
          }, 5000);
        }
      }
      return objUrl;
    }

    deleteByMediaId(mediaId) {
      for (const size of ["sm", "md"]) {
        const url = `/api/thumb/${mediaId}?size=${size}`;
        const objUrl = this.map.get(url);
        if (objUrl) {
          this.map.delete(url);
          if (objUrl.startsWith("blob:")) {
            try {
              URL.revokeObjectURL(objUrl);
            } catch (_) {}
          }
        }
      }
    }

    clear() {
      for (const objUrl of this.map.values()) {
        if (objUrl && objUrl.startsWith("blob:")) {
          try {
            URL.revokeObjectURL(objUrl);
          } catch (_) {}
        }
      }
      this.map.clear();
    }
  }

  class ThumbStreamParser {
    constructor(onFrame) {
      this.onFrame = onFrame;
      this.headerChecked = false;
      this.buf = new Uint8Array(0);
    }

    push(chunk) {
      if (!chunk || !chunk.length) return;
      if (this.buf.length === 0) {
        this.buf = chunk;
      } else {
        const next = new Uint8Array(this.buf.length + chunk.length);
        next.set(this.buf, 0);
        next.set(chunk, this.buf.length);
        this.buf = next;
      }
      let pos = 0;
      if (!this.headerChecked) {
        if (this.buf.length - pos < 8) {
          if (pos > 0) this.buf = this.buf.slice(pos);
          return;
        }
        if (
          this.buf[pos] !== 0x46 ||
          this.buf[pos + 1] !== 0x54 ||
          this.buf[pos + 2] !== 0x48 ||
          this.buf[pos + 3] !== 0x42 ||
          this.buf[pos + 4] !== 1
        ) {
          throw new Error("Invalid batch thumbnail header");
        }
        pos += 8;
        this.headerChecked = true;
      }
      const view = new DataView(this.buf.buffer, this.buf.byteOffset, this.buf.byteLength);
      while (this.buf.length - pos >= 12) {
        const mediaId = view.getUint32(pos, false);
        const status = view.getUint8(pos + 4);
        const cacheHit = view.getUint8(pos + 5);
        const payloadLen = view.getUint32(pos + 8, false);
        if (payloadLen > 8 * 1024 * 1024) {
          throw new Error("Batch thumbnail frame too large");
        }
        if (this.buf.length - pos < 12 + payloadLen) {
          break;
        }
        const payload = this.buf.slice(pos + 12, pos + 12 + payloadLen);
        pos += 12 + payloadLen;
        this.onFrame({ mediaId, status, cacheHit, payload });
      }
      this.buf = pos < this.buf.length ? this.buf.slice(pos) : new Uint8Array(0);
    }
  }

  const thumbDiskCache = new ThumbDiskCache();
  const sharedThumbStore = new ThumbBlobStore(1000);

  class ThumbScheduler {
    constructor(
      maxConcurrent = 4,
      {
        batchMode = true,
        maxBatchStreams = 2,
        batchSize = 28,
        coalesceMs = 12,
        pruneOffscreen = false,
        store = sharedThumbStore,
        diskCache = thumbDiskCache,
      } = {}
    ) {
      this.maxConcurrent = maxConcurrent;
      this.batchMode = batchMode;
      this.maxBatchStreams = maxBatchStreams;
      this.batchSize = batchSize;
      this.coalesceMs = coalesceMs;
      this.pruneOffscreen = pruneOffscreen;
      this.store = store;
      this.diskCache = diskCache;
      this.active = 0;
      this.activeBatches = 0;
      this.paused = false;
      this.queue = [];
      this.inflight = new Set();
      this.io = null;
      this._flushTimer = null;
      this._ensureObserver();
    }

    _ensureObserver() {
      if (this.io) return;
      this.io = new IntersectionObserver(
        (entries) => {
          for (const ent of entries) {
            if (!ent.isIntersecting) continue;
            const img = ent.target;
            this.io.unobserve(img);
            if (!img.dataset.src || img.dataset.queued === "1") continue;
            img.dataset.queued = "1";
            this.queue.push(img);
          }
          this.pump();
        },
        { rootMargin: "240px 0px" }
      );
    }

    getLoadedUrl(url) {
      return this.store.get(url);
    }

    invalidate(mediaId) {
      if (!mediaId) return;
      this.store.deleteByMediaId(mediaId);
      this.diskCache.deleteByMediaId(mediaId);
    }

    _applyImgSrc(img, srcUrl) {
      if (!img || !img.isConnected) return;
      img.src = srcUrl;
      img.classList.add("loaded");
      if (img._folioBox) img._folioBox.classList.remove("shimmer-box");
    }

    observe(img, box, url, sig = "") {
      const mem = this.store.get(url);
      if (mem) {
        img.classList.add("img-fade", "loaded");
        img.src = mem;
        if (box) box.classList.remove("shimmer-box");
        return;
      }
      if (box) box.classList.add("shimmer-box");
      img.classList.add("img-fade");
      img.dataset.src = url;
      if (sig) img.dataset.thumbSig = String(sig);
      else delete img.dataset.thumbSig;
      img._folioBox = box || null;
      this._ensureObserver();
      this.io.observe(img);
    }

    abortInFlight(requeue = true) {
      if (this._flushTimer) {
        clearTimeout(this._flushTimer);
        this._flushTimer = null;
      }
      for (const job of Array.from(this.inflight)) {
        job.aborted = true;
        job.requeue = requeue;
        try {
          job.controller.abort();
        } catch (_) {}
        if (job.kind === "batch") {
          if (requeue && job.targetsById && job.remainingIds) {
            const toRequeue = [];
            for (const mid of job.remainingIds) {
              const list = job.targetsById.get(mid) || [];
              for (const t of list) {
                if (t.img && t.img.isConnected && !t.img.src) {
                  t.img.dataset.src = t.url;
                  if (t.sig) t.img.dataset.thumbSig = t.sig;
                  t.img.dataset.queued = "1";
                  toRequeue.push(t.img);
                }
              }
            }
            if (toRequeue.length) this.queue.unshift(...toRequeue);
          }
        } else if (requeue && job.img && job.img.isConnected && !job.img.src) {
          job.img.dataset.src = job.url;
          if (job.sig) job.img.dataset.thumbSig = job.sig;
          job.img.dataset.queued = "1";
          this.queue.unshift(job.img);
        }
      }
    }

    reset() {
      this.abortInFlight(false);
      this.queue.length = 0;
      if (this.io) {
        this.io.disconnect();
        this.io = null;
      }
      this._ensureObserver();
    }

    pause() {
      this.paused = true;
      this.abortInFlight(true);
    }

    resume() {
      this.paused = false;
      this.pump();
    }

    prioritizeElements(imgs) {
      this.abortInFlight(true);
      const prioSet = new Set(imgs.filter(Boolean));
      for (const oldImg of this.queue) {
        if (!prioSet.has(oldImg) && oldImg && oldImg.isConnected && oldImg.dataset.src) {
          oldImg.dataset.queued = "";
          delete oldImg.dataset.prio;
          if (this.io) this.io.observe(oldImg);
        }
      }
      this.queue.length = 0;
      for (const img of imgs) {
        if (!img || !img.isConnected || !img.dataset.src) continue;
        const mem = this.store.get(img.dataset.src);
        if (mem) {
          this._applyImgSrc(img, mem);
          delete img.dataset.src;
          delete img.dataset.prio;
          continue;
        }
        if (this.io) this.io.unobserve(img);
        img.dataset.queued = "1";
        img.dataset.prio = "1";
        this.queue.push(img);
      }
      this.paused = false;
      this.pump(true);
    }

    _drainMemoryHits() {
      if (!this.queue.length) return;
      const kept = [];
      for (const img of this.queue) {
        if (!img || !img.isConnected || !img.dataset.src) continue;
        const mem = this.store.get(img.dataset.src);
        if (mem) {
          this._applyImgSrc(img, mem);
          delete img.dataset.src;
          delete img.dataset.prio;
          continue;
        }
        kept.push(img);
      }
      this.queue = kept;
    }

    _scheduleFlush(delayMs) {
      if (delayMs === 0) {
        if (this._flushTimer) {
          clearTimeout(this._flushTimer);
          this._flushTimer = null;
        }
        this._flush();
        return;
      }
      if (this._flushTimer) return;
      this._flushTimer = setTimeout(() => {
        this._flushTimer = null;
        this._flush();
      }, delayMs);
    }

    pump(immediate = false) {
      if (this.paused) return;
      this._drainMemoryHits();
      if (!this.queue.length) return;

      if (!this.batchMode) {
        while (this.active < this.maxConcurrent && this.queue.length > 0) {
          const img = this.queue.shift();
          if (!img || !img.isConnected || !img.dataset.src) continue;
          const url = img.dataset.src;
          const sig = img.dataset.thumbSig || "";
          delete img.dataset.src;
          delete img.dataset.prio;
          const mem = this.store.get(url);
          if (mem) {
            this._applyImgSrc(img, mem);
            continue;
          }
          this._startSingleFetch(img, url, sig);
        }
        return;
      }

      if (this.activeBatches >= this.maxBatchStreams) return;
      const hasPrio = immediate || this.queue.some((img) => img && img.dataset.prio === "1");
      const delay = hasPrio || this.queue.length >= this.batchSize ? 0 : this.coalesceMs;
      this._scheduleFlush(delay);
    }

    _startSingleFetch(img, url, sig = "") {
      if (!img || !img.isConnected || !url) return;
      const mem = this.store.get(url);
      if (mem) {
        this._applyImgSrc(img, mem);
        return;
      }
      const controller = new AbortController();
      const job = { kind: "single", controller, img, url, sig, aborted: false, requeue: true };
      this.inflight.add(job);
      this.active += 1;

      fetch(url, { signal: controller.signal })
        .then((res) => (res.ok ? res.blob() : Promise.reject(new Error(`HTTP ${res.status}`))))
        .then((blob) => {
          const objUrl = this.store.set(url, blob);
          this._applyImgSrc(img, objUrl);
          const parsed = parseBatchThumbUrl(url);
          if (parsed && blob.type !== "image/svg+xml") {
            this.diskCache.queuePut(parsed.key, blob, sig);
          }
        })
        .catch((err) => {
          if (err && err.name === "AbortError") return;
          if (img.isConnected) {
            img.classList.add("loaded");
            if (img._folioBox) img._folioBox.classList.remove("shimmer-box");
          }
        })
        .finally(() => {
          this.inflight.delete(job);
          this.active = Math.max(0, this.active - 1);
          if (!this.paused) this.pump();
        });
    }

    _pruneQueueToViewport() {
      const vh = window.innerHeight || 800;
      const margin = 320;
      const centerY = vh / 2;
      const prioItems = [];
      const inView = [];
      const offscreen = [];
      for (const img of this.queue) {
        if (!img || !img.isConnected || !img.dataset.src) continue;
        if (img.dataset.prio === "1") {
          prioItems.push(img);
          continue;
        }
        const rect = img.getBoundingClientRect();
        if (rect.bottom >= -margin && rect.top <= vh + margin) {
          inView.push({ img, dist: Math.abs((rect.top + rect.bottom) / 2 - centerY) });
        } else {
          offscreen.push(img);
        }
      }
      if (!inView.length && !prioItems.length) return;
      inView.sort((a, b) => a.dist - b.dist);
      for (const img of offscreen) {
        img.dataset.queued = "";
        if (this.io) this.io.observe(img);
      }
      this.queue = [...prioItems, ...inView.map((x) => x.img)];
    }

    _flush() {
      if (this.paused || !this.queue.length) return;
      this._drainMemoryHits();
      if (!this.queue.length) return;

      if (this.pruneOffscreen && this.queue.length > this.batchSize) {
        this._pruneQueueToViewport();
      }

      while (this.activeBatches < this.maxBatchStreams && this.queue.length > 0) {
        let targetTier = null;
        const batchTargets = [];
        const singles = [];
        const leftover = [];

        for (const img of this.queue) {
          if (!img || !img.isConnected || !img.dataset.src) continue;
          const url = img.dataset.src;
          const sig = img.dataset.thumbSig || "";
          const parsed = parseBatchThumbUrl(url);
          if (!parsed) {
            if (this.active + singles.length < this.maxConcurrent) {
              delete img.dataset.src;
              delete img.dataset.prio;
              singles.push({ img, url, sig });
            } else {
              leftover.push(img);
            }
            continue;
          }
          if (targetTier === null) targetTier = parsed.size;
          if (parsed.size === targetTier && batchTargets.length < this.batchSize) {
            delete img.dataset.src;
            delete img.dataset.prio;
            batchTargets.push({ img, url, sig, parsed });
          } else {
            leftover.push(img);
          }
        }
        this.queue = leftover;

        for (const s of singles) {
          this._startSingleFetch(s.img, s.url, s.sig);
        }

        if (!batchTargets.length) break;
        this._startBatch(batchTargets, targetTier || "sm");
      }
    }

    async _startBatch(batchTargets, sizeTier) {
      const controller = new AbortController();
      const targetsById = new Map();
      const idEntries = [];
      for (const t of batchTargets) {
        let list = targetsById.get(t.parsed.id);
        if (!list) {
          list = [];
          targetsById.set(t.parsed.id, list);
          idEntries.push({ id: t.parsed.id, k: t.parsed.key, url: t.url, sig: t.sig });
        }
        list.push(t);
      }

      const remainingIds = new Set(targetsById.keys());
      const job = {
        kind: "batch",
        controller,
        targetsById,
        remainingIds,
        aborted: false,
        requeue: true,
      };
      this.inflight.add(job);
      this.activeBatches += 1;

      const fallbackUndelivered = () => {
        for (const mid of Array.from(remainingIds)) {
          remainingIds.delete(mid);
          const list = targetsById.get(mid) || [];
          for (const t of list) {
            if (t.img && t.img.isConnected && !t.img.src) {
              this._startSingleFetch(t.img, t.url, t.sig);
            }
          }
        }
      };

      const deliverBlob = (mid, blob, status = 0) => {
        remainingIds.delete(mid);
        const list = targetsById.get(mid) || [];
        const sig = list[0]?.sig || "";
        const url = list[0]?.url || `/api/thumb/${mid}?size=${sizeTier}`;
        let objUrl = BROKEN_THUMB_SVG_URI;
        if (status !== 2 && blob && blob.size > 0) {
          objUrl = this.store.set(url, blob);
          this.diskCache.queuePut(`${sizeTier}:${mid}`, blob, sig);
        }
        for (const t of list) {
          this._applyImgSrc(t.img, objUrl);
        }
      };

      try {
        const idbHits = await this.diskCache.getMany(idEntries);
        if (job.aborted || this.paused) return;

        const missIds = [];
        for (const ent of idEntries) {
          const hitBlob = idbHits.get(ent.k);
          if (hitBlob) {
            deliverBlob(ent.id, hitBlob, 0);
          } else {
            missIds.push(ent.id);
          }
        }

        if (!missIds.length) return;

        const res = await fetch("/api/thumbs/batch", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ids: missIds, size: sizeTier }),
          signal: controller.signal,
        });
        if (!res.ok || !res.body) {
          if (!job.aborted && !this.paused) fallbackUndelivered();
          return;
        }

        const parser = new ThumbStreamParser(({ mediaId, status, payload }) => {
          const mime = status === 1 ? "image/jpeg" : "image/webp";
          const blob = status === 2 ? null : new Blob([payload], { type: mime });
          deliverBlob(mediaId, blob, status);
        });

        const reader = res.body.getReader();
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          if (value && value.length) parser.push(value);
        }

        if (remainingIds.size > 0 && !job.aborted && !this.paused) {
          fallbackUndelivered();
        }
      } catch (err) {
        if (err && err.name === "AbortError") return;
        if (!job.aborted && !this.paused) fallbackUndelivered();
      } finally {
        this.inflight.delete(job);
        this.activeBatches = Math.max(0, this.activeBatches - 1);
        if (!this.paused) this.pump();
      }
    }
  }

  const isH2OrH3 = detectHttp2Or3();
  const thumbLoader = new ThumbScheduler(isH2OrH3 ? 12 : 4, {
    batchMode: true,
    maxBatchStreams: isH2OrH3 ? 3 : 2,
    batchSize: 20,
    coalesceMs: 12,
    pruneOffscreen: true,
  });
  const uiThumbLoader = new ThumbScheduler(isH2OrH3 ? 8 : 4, {
    batchMode: true,
    maxBatchStreams: 2,
    batchSize: 24,
    coalesceMs: 10,
    pruneOffscreen: false,
  });

  // --- Utilities ---
  function toast(msg, ms = 2600) {
    const el = document.createElement("div");
    el.className = "toast";
    el.textContent = msg;
    $("#toast-stack").appendChild(el);
    setTimeout(() => el.remove(), ms);
  }

  async function copyTextToClipboard(text) {
    if (!text) return false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (_) {}
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.cssText = "position:fixed;left:-9999px;top:-9999px;opacity:0;";
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      return Boolean(ok);
    } catch (_) {
      return false;
    }
  }

  function isTimeBuffered(vidEl, targetSec) {
    try {
      const ranges = vidEl && vidEl.buffered;
      if (!ranges || !ranges.length) return false;
      for (let i = 0; i < ranges.length; i += 1) {
        if (targetSec >= ranges.start(i) && targetSec <= ranges.end(i)) return true;
      }
    } catch (_) {}
    return false;
  }

  function fmtBytes(n) {
    if (!n || n <= 0) return "0 B";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    let v = Number(n);
    while (v >= 1024 && i < units.length - 1) {
      v /= 1024;
      i += 1;
    }
    return `${v >= 100 || i === 0 ? v.toFixed(0) : v.toFixed(1)} ${units[i]}`;
  }

  function fmtDuration(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "";
    const s = Math.max(0, Math.round(Number(sec)));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const mm = String(m).padStart(2, "0");
    const rr = String(r).padStart(2, "0");
    return h > 0 ? `${h}:${mm}:${rr}` : `${mm}:${rr}`;
  }

  function fmtDate(ts) {
    if (!ts || Number(ts) <= 86400) return "--";
    const d = new Date(Number(ts) * 1000);
    if (Number.isNaN(d.getTime())) return "--";
    const pad = (x) => String(x).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  }

  function fmtDayPretty(dayKey) {
    if (!dayKey || !/^\d{4}-\d{2}-\d{2}$/.test(dayKey)) return dayKey || "未知日期";
    const [y, m, d] = dayKey.split("-").map(Number);
    const dt = new Date(y, m - 1, d);
    const w = ["日", "一", "二", "三", "四", "五", "六"][dt.getDay()];
    return `${y}年${m}月${d}日 星期${w}`;
  }

  function videoResLabel(h) {
    const height = Number(h || 0);
    if (!height) return "";
    if (height >= 2100) return "4K";
    if (height >= 1400) return "1440p";
    if (height >= 1000) return "1080p";
    if (height >= 700) return "720p";
    if (height >= 450) return "480p";
    return `${height}p`;
  }

  async function apiReq(url, opts = {}) {
    const res = await fetch(url, opts);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        if (j && j.error) msg = j.error;
      } catch (_) {}
      if (res.status === 401 && !String(url).startsWith("/api/auth/")) {
        applyAuthUi({ ...state.auth, enabled: true, user: null });
      }
      throw new Error(msg);
    }
    return res.json();
  }

  const apiGet = (u, opts) => apiReq(u, opts);
  const apiJson = (u, method, body) =>
    apiReq(u, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });

  function isMobile() {
    return window.innerWidth <= 960;
  }

  function bindSmoothImage(img, box) {
    box.classList.add("shimmer-box");
    img.classList.add("img-fade");
    const done = () => {
      img.classList.add("loaded");
      box.classList.remove("shimmer-box");
    };
    if (img.complete && img.naturalWidth > 0) done();
    else {
      img.addEventListener("load", done, { once: true });
      img.addEventListener("error", done, { once: true });
    }
  }

  function syncUrlHash() {
    const params = new URLSearchParams();
    params.set("v", state.view);
    if (state.view === "browse" && state.path) params.set("p", state.path);
    if (state.view === "timeline" && state.timelineDay) params.set("day", state.timelineDay);
    if (state.view === "albums" && state.curAlbumId) params.set("aid", String(state.curAlbumId));
    if (state.view === "people" && state.curPersonId) params.set("pid", String(state.curPersonId));
    if (state.view === "map" && state.mapLocation) params.set("loc", state.mapLocation);
    if (state.view === "smart" && state.smartCat) params.set("cat", state.smartCat);
    const h = "#" + params.toString();
    if (location.hash !== h) history.replaceState(null, "", h);
  }

  function readUrlHashParams() {
    const raw = (location.hash || "").replace(/^#/, "");
    const params = new URLSearchParams(raw);
    const v = params.get("v");
    const hasView = Boolean(v && UI_VIEWS.includes(v));
    const hasPath = params.has("p");
    const hasDay = params.has("day");
    const hasAid = params.has("aid");
    const hasPid = params.has("pid");
    const hasLoc = params.has("loc");
    const hasCat = params.has("cat");
    return {
      hasExplicit: hasView || hasPath || hasDay || hasAid || hasPid || hasLoc || hasCat,
      view: hasView ? v : null,
      path: hasPath ? (params.get("p") || "") : null,
      timelineDay: hasDay ? (params.get("day") || null) : null,
      curAlbumId: hasAid && params.get("aid") ? Number(params.get("aid")) : null,
      curPersonId: hasPid && params.get("pid") ? Number(params.get("pid")) : null,
      mapLocation: hasLoc ? (params.get("loc") || null) : null,
      smartCat: hasCat ? (params.get("cat") || null) : null,
    };
  }

  // --- Dual-Layer UI State & Scroll Position Cache ---
  function getCurrentWindowScrollY() {
    return clampScroll(window.scrollY || window.pageYOffset || document.documentElement.scrollTop || 0);
  }

  function captureCurrentVideoPosition(forceDelete = false) {
    if (!state.lbOpen) return;
    const m = state.media[state.lbIndex];
    if (!m || m.kind !== "video") return;
    const vidEl = $("#lb-video");
    if (!vidEl) return;
    const key = String(m.id);
    if (forceDelete) {
      delete state.videoPositions[key];
      return;
    }
    const dur = state.lbTranscode && m.duration ? Number(m.duration) : (Number.isFinite(vidEl.duration) ? vidEl.duration : Number(m.duration || 0));
    const cur = state.lbTranscode ? ((state.lbTranscodeSeek || 0) + (vidEl.currentTime || 0)) : (vidEl.currentTime || 0);
    if (!dur || dur < 15) return;
    if (cur >= dur * 0.95) {
      delete state.videoPositions[key];
    } else if (cur >= 3) {
      state.videoPositions[key] = { t: Number(cur.toFixed(1)), ts: Date.now() };
      state.videoPositions = normalizeVideoPositions(state.videoPositions);
    }
  }

  function captureActivePositions() {
    if (!state.lbOpen && !state.readerOpen) {
      const y = getCurrentWindowScrollY();
      if (UI_VIEWS.includes(state.view)) {
        state.viewScrolls[state.view] = y;
      }
      if (state.view === "browse") {
        const key = state.path || "";
        const nextMap = { ...state.folderScrolls, [key]: { y, pages: clampPages(state.page), ts: Date.now() } };
        state.folderScrolls = normalizeFolderScrolls(nextMap);
      } else if (["timeline", "recent", "albums", "people", "map", "smart"].includes(state.view)) {
        state.viewPages[state.view] = clampPages(state.page);
      }
    }
    const treeEl = $("#tree-root");
    if (treeEl && state.view === "browse" && !state.treeCollapsed && !isMobile()) {
      state.treeScrollTop = clampScroll(treeEl.scrollTop);
      state.treeScrollLeft = clampScroll(treeEl.scrollLeft);
    }
    if (state.lbOpen) {
      captureCurrentVideoPosition();
    }
  }

  function collectUiStateSnapshot(ts = Date.now()) {
    captureActivePositions();
    const expanded = cleanStrList(Array.from(state.treeExpanded), 150);
    if (!expanded.includes("")) expanded.unshift("");
    const persistedView = UI_VIEWS.includes(state.view)
      ? state.view
      : (state.aiReturnView && UI_VIEWS.includes(state.aiReturnView.view) ? state.aiReturnView.view : "browse");
    return {
      v: 1,
      updatedAt: ts,
      view: persistedView,
      path: state.path || "",
      sort: pickEnum(state.sort, UI_SORTS, "name"),
      order: pickEnum(state.order, UI_ORDERS, "asc"),
      mediaKind: pickEnum(state.mediaKind, UI_MEDIA_KINDS, "all"),
      coverStyle: pickEnum(state.coverStyle, UI_COVER_STYLES, "single"),
      gridSize: clampGridSize(state.gridSize),
      recentSub: pickEnum(state.recentSub, UI_RECENT_SUBS, "dirs"),
      albumViewMode: pickEnum(state.albumViewMode, UI_ALBUM_VIEW_MODES, "photos"),
      curAlbumId: state.curAlbumId ? Number(state.curAlbumId) : null,
      curPersonId: state.curPersonId ? Number(state.curPersonId) : null,
      mapLocation: state.mapLocation || null,
      smartCat: state.smartCat || null,
      searchMode: pickEnum(state.searchMode, UI_SEARCH_MODES, "name"),
      timelineDay: state.timelineDay || null,
      timelineMonth: state.timelineMonth || null,
      navCollapsed: Boolean(state.navCollapsed),
      treeCollapsed: Boolean(state.treeCollapsed),
      treeWidth: clampTreeWidth(state.treeWidth),
      treeSort: pickEnum(state.treeSort, UI_SORTS, "name"),
      treeOrder: pickEnum(state.treeOrder, UI_ORDERS, "asc"),
      treeFilter: String(state.treeFilter || "").slice(0, 120),
      treeExpanded: expanded,
      treeScrollTop: clampScroll(state.treeScrollTop),
      treeScrollLeft: clampScroll(state.treeScrollLeft),
      viewScrolls: {
        browse: clampScroll(state.viewScrolls.browse),
        timeline: clampScroll(state.viewScrolls.timeline),
        favorites: clampScroll(state.viewScrolls.favorites),
        recent: clampScroll(state.viewScrolls.recent),
        albums: clampScroll(state.viewScrolls.albums),
        people: clampScroll(state.viewScrolls.people),
        map: clampScroll(state.viewScrolls.map),
        smart: clampScroll(state.viewScrolls.smart),
        ai_duplicates: clampScroll(state.viewScrolls.ai_duplicates),
        trash: clampScroll(state.viewScrolls.trash),
      },
      viewPages: {
        timeline: clampPages(state.viewPages.timeline),
        recent: clampPages(state.viewPages.recent),
        albums: clampPages(state.viewPages.albums),
        smart: clampPages(state.viewPages.smart),
      },
      folderScrolls: normalizeFolderScrolls(state.folderScrolls),
      videoPositions: normalizeVideoPositions(state.videoPositions),
      lbPreviewMode: pickEnum(state.lbPreviewMode, UI_PREVIEW_MODES, "off"),
      lbPaper: Boolean(state.lbPaper),
      lbFitFill: Boolean(state.lbFitFill),
      theme: pickEnum(state.theme, UI_THEMES, "light"),
      accent: pickEnum(state.accent, UI_ACCENTS, "cobalt"),
      font: pickEnum(state.font, UI_FONTS, "editorial"),
      density: pickEnum(state.density, UI_DENSITIES, "comfortable"),
      vpAutoNext: Boolean(state.vpAutoNext),
      vpVolume: Number.isFinite(Number(state.vpVolume)) ? Math.max(0, Math.min(1, Number(state.vpVolume))) : 1,
      vpSpeed: Number.isFinite(Number(state.vpSpeed)) && Number(state.vpSpeed) > 0 ? Number(state.vpSpeed) : 1,
      vpLoop: Boolean(state.vpLoop),
      readerWidth: pickEnum(state.readerWidth, UI_READER_WIDTHS, "960px"),
      readerSeamless: Boolean(state.readerSeamless),
    };
  }

  function flushUiStateToServer({ useBeacon = false } = {}) {
    if (state.restoringUiState || !state.uiStateEnabled) return;
    if (uiStateInputDirty || useBeacon) {
      clearTimeout(uiDebounceTimer);
      uiDebounceTimer = null;
      uiStateInputDirty = false;
      const snap = collectUiStateSnapshot(Date.now());
      const contentStr = JSON.stringify({ ...snap, updatedAt: 0 });
      if (contentStr !== lastSavedUiContentStr) {
        lastSavedUiContentStr = contentStr;
        lastSavedUiSnapshot = snap;
        writeLocalUiState(snap);
        uiStateServerDirty = true;
      }
    }
    if (!uiStateServerDirty || !lastSavedUiSnapshot) return;
    clearTimeout(uiServerSyncTimer);
    uiServerSyncTimer = null;
    uiStateServerDirty = false;
    const body = JSON.stringify(lastSavedUiSnapshot);
    if (useBeacon && navigator.sendBeacon) {
      try {
        const ok = navigator.sendBeacon("/api/ui-state", new Blob([body], { type: "application/json" }));
        if (ok) return;
      } catch (_) {}
    }
    fetch("/api/ui-state", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body,
      keepalive: true,
    }).catch(() => {});
  }

  function persistUiState({ immediateServer = false } = {}) {
    if (state.restoringUiState || !state.uiStateEnabled) return;
    clearTimeout(uiDebounceTimer);
    uiDebounceTimer = null;
    uiStateInputDirty = false;
    const snap = collectUiStateSnapshot(Date.now());
    const contentStr = JSON.stringify({ ...snap, updatedAt: 0 });
    if (contentStr === lastSavedUiContentStr && !immediateServer) return;
    lastSavedUiContentStr = contentStr;
    lastSavedUiSnapshot = snap;
    writeLocalUiState(snap);
    uiStateServerDirty = true;
    clearTimeout(uiServerSyncTimer);
    if (immediateServer) {
      uiServerSyncTimer = null;
      flushUiStateToServer({ useBeacon: false });
    } else {
      uiServerSyncTimer = setTimeout(() => {
        uiServerSyncTimer = null;
        flushUiStateToServer({ useBeacon: false });
      }, 400);
    }
  }

  function debouncedPersistUiState(delay = 280) {
    if (state.restoringUiState || !state.uiStateEnabled) return;
    uiStateInputDirty = true;
    clearTimeout(uiDebounceTimer);
    uiDebounceTimer = setTimeout(() => {
      uiDebounceTimer = null;
      persistUiState();
    }, delay);
  }

  function applyUiSnapshotToState(ui, { preserveNav = false } = {}) {
    if (!ui) return;
    if (!preserveNav) {
      state.view = ui.view;
      state.path = ui.path;
      state.curAlbumId = ui.curAlbumId;
      state.curPersonId = ui.curPersonId || null;
      state.mapLocation = ui.mapLocation || null;
      state.timelineDay = ui.timelineDay;
      state.smartCat = ui.smartCat;
      state.timelineMonth = ui.timelineMonth;
      state.recentSub = ui.recentSub;
    }
    state.sort = ui.sort;
    state.order = ui.order;
    state.albumViewMode = pickEnum(
      ui.albumViewMode || localStorage.getItem("folio_album_view_mode"),
      UI_ALBUM_VIEW_MODES,
      state.albumViewMode || "photos"
    );
    try { localStorage.setItem("folio_album_view_mode", state.albumViewMode); } catch (_) {}
    state.mediaKind = ui.mediaKind;
    state.coverStyle = ui.coverStyle;
    state.gridSize = ui.gridSize;
    state.searchMode = ui.searchMode;
    state.navCollapsed = ui.navCollapsed;
    state.treeCollapsed = ui.treeCollapsed;
    state.treeWidth = ui.treeWidth;
    state.treeSort = ui.treeSort;
    state.treeOrder = ui.treeOrder;
    state.treeFilter = ui.treeFilter;
    state.treeExpanded = new Set(["", ...(ui.treeExpanded || [])]);
    state.treeScrollTop = ui.treeScrollTop;
    state.treeScrollLeft = ui.treeScrollLeft;
    state.viewScrolls = { ...ui.viewScrolls };
    state.viewPages = { ...ui.viewPages };
    state.folderScrolls = { ...ui.folderScrolls };
    state.videoPositions = { ...ui.videoPositions };
    state.lbPreviewMode = ui.lbPreviewMode;
    if (ui.lbPreviewMode && ui.lbPreviewMode !== "off") {
      state.lbLastPreviewPos = ui.lbPreviewMode;
    }
    state.lbPaper = ui.lbPaper;
    state.lbFitFill = ui.lbFitFill !== false;
    state.theme = pickEnum(ui.theme, UI_THEMES, state.theme);
    state.accent = pickEnum(ui.accent, UI_ACCENTS, state.accent);
    state.font = pickEnum(ui.font, UI_FONTS, state.font);
    state.density = pickEnum(ui.density, UI_DENSITIES, state.density);
    localStorage.setItem("folio_lb_fit_fill", state.lbFitFill ? "1" : "0");
    localStorage.setItem("folio_theme", state.theme);
    localStorage.setItem("folio_accent", state.accent);
    localStorage.setItem("folio_font", state.font);
    localStorage.setItem("folio_density", state.density);
    state.vpAutoNext = ui.vpAutoNext;
    state.vpVolume = ui.vpVolume;
    state.vpSpeed = ui.vpSpeed;
    state.vpLoop = ui.vpLoop;
    state.readerWidth = ui.readerWidth;
    state.readerSeamless = ui.readerSeamless;
  }

  function syncTreeSortUi() {
    const sel = $("#tree-sort-select");
    const btn = $("#btn-tree-sort-order");
    if (sel) sel.value = state.treeSort;
    if (btn) {
      btn.innerHTML = icon(state.treeOrder === "asc" ? "arrow-up" : "arrow-down", 13);
      btn.title = state.treeOrder === "asc" ? "当前：升序（点击切换降序）" : "当前：降序（点击切换升序）";
    }
  }

  function resolveEffectiveTheme(t = state.theme) {
    if (t === "auto") {
      return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    }
    return t === "dark" ? "dark" : "light";
  }

  function applyAppearanceUi() {
    const root = document.documentElement;
    const eff = resolveEffectiveTheme(state.theme);
    root.dataset.theme = eff;
    root.dataset.accent = pickEnum(state.accent, UI_ACCENTS, "cobalt");
    root.dataset.font = pickEnum(state.font, UI_FONTS, "editorial");
    root.dataset.density = pickEnum(state.density, UI_DENSITIES, "comfortable");

    const qBtn = $("#btn-theme-quick");
    if (qBtn) {
      const ico = qBtn.querySelector(".theme-quick-ico");
      const lbl = $("#theme-quick-lbl");
      if (ico) ico.innerHTML = icon(eff === "dark" ? "moon" : "sun", 15);
      if (lbl) lbl.textContent = state.theme === "auto" ? (eff === "dark" ? "深色·自动" : "浅色·自动") : (eff === "dark" ? "深色" : "浅色");
      qBtn.title = eff === "dark" ? "切换为浅色主题（更多外观选项见系统设置）" : "切换为深色主题（更多外观选项见系统设置）";
    }
    $$("#pref-theme-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.themeVal === state.theme));
    $$("#pref-accent-group .accent-swatch").forEach((b) => b.classList.toggle("active", b.dataset.accentVal === state.accent));
    $$("#pref-font-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.fontVal === state.font));
    $$("#pref-density-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.densityVal === state.density));
  }

  function applyGridSize() {
    const s = clampGridSize(state.gridSize);
    state.gridSize = s;
    const densDelta = state.density === "compact" ? -4 : (state.density === "spacious" ? 6 : 0);
    const rootStyle = document.documentElement.style;
    rootStyle.setProperty("--media-card-min", `${s}px`);
    rootStyle.setProperty("--dir-card-min", `${Math.round(s * 1.18)}px`);
    rootStyle.setProperty("--grid-gap", `${Math.max(6, (s <= 150 ? 8 : s >= 280 ? 16 : 12) + densDelta)}px`);
    rootStyle.setProperty("--dir-grid-gap", `${Math.max(8, (s <= 150 ? 10 : s >= 280 ? 18 : 15) + densDelta)}px`);
    const sl = $("#grid-size-slider");
    if (sl && Number(sl.value) !== s) sl.value = String(s);
    const pv = $("#pref-grid-size-val");
    if (pv) pv.textContent = `${s} px`;
  }

  function applyLayoutAndControlsUi() {
    document.documentElement.style.setProperty("--rail-w", `${clampTreeWidth(state.treeWidth)}px`);
    applyAppearanceUi();
    applyGridSize();
    applyDesktopNavCollapsed();
    const ws = $("#workspace");
    if (ws && !isMobile()) {
      ws.classList.toggle("rail-collapsed", !!state.treeCollapsed);
      $("#btn-toggle-tree")?.classList.toggle("active-toggle", !state.treeCollapsed);
    }
    const tf = $("#tree-filter");
    if (tf && tf.value !== state.treeFilter) tf.value = state.treeFilter;
    syncTreeSortUi();
    $$("#cover-style-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.coverStyle === state.coverStyle));
    $$("#media-kind-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.kind === state.mediaKind));
    if ($("#sort-select")) $("#sort-select").value = state.sort;
    if ($("#btn-sort-order")) $("#btn-sort-order").innerHTML = icon(state.order === "asc" ? "arrow-up" : "arrow-down", 14);
    $("#lightbox")?.classList.toggle("paper", !!state.lbPaper);
    applyLbFitUi();
    applySearchModeUi();
    applyReaderPrefs();
  }

  async function restoreWindowScroll(targetY, targetPages = 1) {
    const pages = clampPages(targetPages);
    while (state.hasMore && state.page < pages) {
      const beforePage = state.page;
      await loadNextPage();
      if (state.page === beforePage) break;
    }
    const y = clampScroll(targetY);
    await new Promise((resolve) => {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => {
          window.scrollTo(0, y);
          resolve();
        });
      });
    });
  }

  function restoreTreeScroll(top, left) {
    const el = $("#tree-root");
    if (!el) return;
    requestAnimationFrame(() => {
      el.scrollTop = clampScroll(top);
      el.scrollLeft = clampScroll(left);
    });
  }

  // --- Health, Auth & Scan ---
  function applyAuthUi(authInfo) {
    const auth = authInfo || { enabled: false, has_users: false, needs_setup: false, user: null };
    state.auth = auth;
    const isAuthed = !!(auth.enabled && auth.user);
    const pill = $("#btn-account-pill");
    if (pill) {
      pill.classList.toggle("hidden", !isAuthed);
      if (isAuthed) {
        const lbl = $("#account-pill-lbl");
        if (lbl) lbl.textContent = auth.user.display_name || auth.user.username;
        pill.title = `当前账号：${auth.user.username} (${auth.user.role === "admin" ? "管理员" : "普通用户"})`;
      }
    }
    const overlay = $("#auth-overlay");
    if (overlay) {
      const needGate = Boolean(auth.enabled && !auth.user);
      overlay.classList.toggle("hidden", !needGate);
      if (needGate) {
        const isSetup = !!auth.needs_setup;
        $("#auth-subtitle").textContent = isSetup ? "首次启用安全验证：请设置管理员账号" : "输入用户名与密码访问私密画册";
        $("#auth-setup-name-row")?.classList.toggle("hidden", !isSetup);
        $("#auth-submit-btn").textContent = isSetup ? "创建管理员并登录" : "登录进入画册";
        $("#auth-err")?.classList.add("hidden");
      }
    }
    const nonAdminLocked = Boolean(auth.enabled && (!auth.user || auth.user.role !== "admin"));
    $$(".settings-tab").forEach((t) => {
      const st = t.dataset.stab;
      if (["libraries", "storage", "tasks", "ai"].includes(st)) {
        t.classList.toggle("hidden", nonAdminLocked);
      }
    });
  }

  async function refreshHealth() {
    try {
      const data = await apiGet("/api/health");
      state.lastHealth = data;
      if (data && data.auth) applyAuthUi(data.auth);
      if (data && data.auth && data.auth.enabled && !data.auth.user) {
        return data;
      }
      updateScanPill(data.scan, data.stats, data.warmup, data.tasks);
      if (!$("#settings-overlay").classList.contains("hidden")) {
        renderSettingsStorage();
      }
      return data;
    } catch (_) {
      return null;
    }
  }

  function setScanUiActive(active, { scopePath = "", scan = null } = {}) {
    $("#topbar-scan-bar")?.classList.toggle("hidden", !active);
    const dirBtn = $("#btn-scan-dir");
    const dirLbl = $("#btn-scan-dir-lbl") || dirBtn?.querySelector("span:last-child");
    const idleDirText = state.path ? "扫描本目录" : "全库扫描";

    if (!active) {
      dirBtn?.classList.remove("btn-scanning", "is-spinning");
      $$(".is-spinning").forEach((el) => el.classList.remove("is-spinning"));
      if (dirLbl) dirLbl.textContent = idleDirText;
      return;
    }

    const scanned = scan && scan.files_scanned ? scan.files_scanned : 0;
    const isCurrentMatch = (!!scopePath && !!state.path && scopePath === state.path) || (!scopePath && !state.path);
    if (isCurrentMatch && dirBtn && state.view === "browse") {
      dirBtn.classList.add("btn-scanning");
      if (dirLbl) dirLbl.textContent = scanned ? `扫描中 ${scanned.toLocaleString()}…` : "扫描中…";
    } else {
      dirBtn?.classList.remove("btn-scanning");
      if (dirLbl) dirLbl.textContent = idleDirText;
    }
  }

  function updateScanPill(scan, stats, warmup, tasks) {
    const card = $("#btn-global-scan");
    const lbl = $("#scan-label");
    const tInfo = tasks || (state.lastHealth && state.lastHealth.tasks);
    if (stats) {
      const statsText = `${stats.total_images.toLocaleString()} 图 · ${stats.total_videos.toLocaleString()} 视频`;
      const railStats = $("#rail-stats");
      if (railStats) railStats.textContent = statsText;
      if (card) card.title = `点击查看扫描任务队列与后台进度（${statsText}）`;
      $("#tree-dir-count").textContent = `${stats.media_dirs} 册`;
      const tb = $("#nav-trash-badge");
      if (stats.trash_count > 0) {
        tb.textContent = String(stats.trash_count);
        tb.classList.remove("hidden");
      } else {
        tb.classList.add("hidden");
      }
    }
    setScanUiActive(!!(scan && scan.running), { scopePath: (scan && scan.scope_path) || "", scan });
    if (scan && scan.running) {
      card.classList.add("scanning");
      lbl.textContent = `扫描中 ${(scan.files_scanned || 0).toLocaleString()}…`;
      if (!state.scanPollTimer) {
        state.scanPollTimer = setInterval(async () => {
          try {
            const st = await apiGet("/api/scan/status");
            if (state.lastHealth) {
              state.lastHealth.scan = st.scan;
              state.lastHealth.warmup = st.warmup;
              state.lastHealth.tasks = st.tasks;
            }
            updateScanPill(st.scan, null, st.warmup, st.tasks);
            if (!st.scan.running) {
              clearInterval(state.scanPollTimer);
              state.scanPollTimer = null;
              setScanUiActive(false);
              const newCnt = Number(st.scan.new_files || 0);
              const filesCnt = Number(st.scan.files_scanned || 0);
              const skipCnt = Number(st.scan.dirs_skipped || 0);
              const skipNote = skipCnt > 0 ? `（跳过 ${skipCnt.toLocaleString()} 个未变目录）` : "";
              toast(
                newCnt > 0
                  ? `扫描完成：共 ${filesCnt.toLocaleString()} 项${skipNote}，发现 ${newCnt} 个新增/变更 (${st.scan.elapsed_sec}s)`
                  : `扫描完成：共 ${filesCnt.toLocaleString()} 项${skipNote}，暂无变化 (${st.scan.elapsed_sec}s)`
              );
              await applyPostScanRefresh((st.scan && st.scan.scope_path) || "");
            }
          } catch (_) {}
        }, 700);
      }
    } else if (tInfo && tInfo.running_job) {
      card.classList.add("scanning");
      const rj = tInfo.running_job;
      lbl.textContent = rj.total > 0 ? `${rj.title.slice(0, 8)} ${rj.progress}/${rj.total}` : `${rj.title.slice(0, 12)}…`;
    } else {
      card.classList.remove("scanning");
      if ((tInfo && tInfo.paused) || (warmup && warmup.paused)) {
        lbl.textContent = "后台队列已暂停";
      } else if (warmup && warmup.active) {
        lbl.textContent = `预热中 ${(warmup.cached || 0).toLocaleString()}/${(warmup.total || 0).toLocaleString()}`;
      } else if (stats) {
        lbl.textContent = `${stats.media_dirs} 画册就绪`;
      } else {
        lbl.textContent = "索引就绪";
      }
    }
  }

  async function triggerScan(scopePath = "", triggerBtn = null, mode = "fast") {
    if (state.scanLaunching) return;
    state.scanLaunching = true;
    setScanUiActive(true, { scopePath });
    if (triggerBtn) triggerBtn.classList.add("is-spinning");
    const t0 = performance.now();
    try {
      const res = await apiJson("/api/scan", "POST", { path: scopePath, mode });
      if (res.completed) {
        const remain = 240 - (performance.now() - t0);
        if (remain > 0) await new Promise((r) => setTimeout(r, remain));
        setScanUiActive(false);
        const sc = res.scan || {};
        const newCnt = Number(res.new_files ?? sc.new_files ?? 0);
        const filesCnt = Number(sc.files_scanned || 0);
        const skipCnt = Number(sc.dirs_skipped || 0);
        const skipNote = skipCnt > 0 ? `（跳过 ${skipCnt.toLocaleString()} 个未变目录）` : "";
        const sec = sc.elapsed_sec ?? 0;
        const prefix = mode === "deep" ? "全库深度校验完成" : (scopePath ? "目录扫描完成" : "全库快速扫描完成");
        toast(
          newCnt > 0
            ? `${prefix}：发现 ${newCnt} 个新增/变更${skipNote} (${sec}s)`
            : `${scopePath ? "目录已是最新" : "全库已是最新"}：共核对 ${filesCnt.toLocaleString()} 项${skipNote} (${sec}s)`
        );
        await applyPostScanRefresh(scopePath);
      } else {
        if (res.already_running) {
          toast("已有扫描任务正在运行，请稍候…");
        }
        updateScanPill(res.scan, null, null);
      }
    } catch (e) {
      setScanUiActive(false);
      toast(`扫描失败：${e.message}`);
    } finally {
      state.scanLaunching = false;
    }
  }

  // --- Modals & Full-Screen Settings ---
  function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("hidden");
  }

  function showTrashConfirm(msg, onConfirm, opts = {}) {
    const title = (opts && opts.title) || "删除内容";
    const okLabel = (opts && opts.okLabel) || "移到回收站";
    const tEl = $("#confirm-title");
    const okEl = $("#confirm-ok");
    if (tEl) tEl.textContent = title;
    if (okEl) okEl.textContent = okLabel;
    $("#confirm-msg").textContent = msg || "确定要删除所选内容吗？删除后将在回收站中保留 30 天，期间可还原。";
    $("#modal-confirm").classList.remove("hidden");
    $("#confirm-ok").onclick = async () => {
      closeModal("modal-confirm");
      await onConfirm();
    };
  }

  function showPrompt(title, defaultVal, onSubmit) {
    $("#prompt-title").textContent = title;
    const inp = $("#prompt-input");
    inp.value = defaultVal || "";
    $("#modal-prompt").classList.remove("hidden");
    setTimeout(() => {
      inp.focus();
      inp.select();
    }, 40);
    $("#prompt-form").onsubmit = async (ev) => {
      ev.preventDefault();
      const val = inp.value.trim();
      if (!val) return;
      closeModal("modal-prompt");
      await onSubmit(val);
    };
  }

  const pickerState = {
    path: "",
    showWritable: false,
    mode: "fs",
    continuous: false,
    filter: "",
    items: [],
    busyPaths: new Set(),
    sessionAdded: 0,
    sessionRemoved: 0,
    onConfirm: null,
    getLinkState: null,
    onToggleDir: null,
    getStatusText: null,
  };

  function renderPickerBreadcrumbs(curPath) {
    const el = $("#picker-cur");
    if (!el) return;
    if (pickerState.mode !== "gallery") {
      el.textContent = curPath || "存储挂载根目录";
      return;
    }
    el.innerHTML = "";
    const addCrumb = (label, targetPath, isLast) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "picker-crumb-btn" + (isLast ? " is-cur" : "");
      btn.textContent = label;
      btn.disabled = isLast;
      btn.addEventListener("click", () => loadPickerDir(targetPath));
      el.appendChild(btn);
    };
    const norm = (curPath || "").replace(/\/+$/, "");
    if (!norm) {
      addCrumb("全部图库", "", true);
      return;
    }
    addCrumb("全部图库", "", false);
    const parts = norm.split("/").filter(Boolean);
    let acc = "";
    parts.forEach((part, idx) => {
      acc += "/" + part;
      const sep = document.createElement("span");
      sep.className = "picker-crumb-sep";
      sep.textContent = "/";
      el.appendChild(sep);
      addCrumb(part, acc, idx === parts.length - 1);
    });
  }

  function updatePickerContinuousUI() {
    const confirmBtn = $("#picker-confirm");
    const closeBtn = $("#picker-close-btn");
    const statusEl = $("#picker-status");
    if (!pickerState.continuous || pickerState.mode !== "gallery") {
      if (closeBtn) closeBtn.textContent = "取消";
      if (statusEl) {
        statusEl.textContent = "";
        statusEl.classList.add("hidden");
      }
      if (confirmBtn) {
        confirmBtn.className = "btn btn-primary";
        confirmBtn.textContent = pickerState.mode === "gallery" ? "导入当前打开目录" : "确定选择当前目录";
        confirmBtn.disabled = !pickerState.path;
      }
      return;
    }

    if (closeBtn) closeBtn.textContent = "完成";
    if (statusEl) {
      statusEl.classList.remove("hidden");
      const baseText = pickerState.getStatusText ? pickerState.getStatusText() : "";
      const deltaParts = [];
      if (pickerState.sessionAdded > 0) deltaParts.push(`+${pickerState.sessionAdded} 项`);
      if (pickerState.sessionRemoved > 0) deltaParts.push(`-${pickerState.sessionRemoved} 项`);
      statusEl.textContent = deltaParts.length ? `${baseText} · 本次 ${deltaParts.join(" / ")}` : baseText;
    }

    if (!confirmBtn) return;
    if (!pickerState.path) {
      confirmBtn.className = "btn btn-primary";
      confirmBtn.textContent = "导入当前打开目录";
      confirmBtn.disabled = true;
      return;
    }
    const busy = pickerState.busyPaths.has(pickerState.path);
    const linkInfo = pickerState.getLinkState ? pickerState.getLinkState(pickerState.path) : { state: "none" };
    if (linkInfo.state === "linked") {
      confirmBtn.className = "btn btn-danger-soft";
      confirmBtn.textContent = busy ? "处理中…" : "取消关联当前目录";
      confirmBtn.disabled = busy;
    } else if (linkInfo.state === "covered") {
      confirmBtn.className = "btn";
      confirmBtn.textContent = "上级目录已包含";
      confirmBtn.disabled = true;
    } else {
      confirmBtn.className = "btn btn-primary";
      confirmBtn.textContent = busy ? "导入中…" : "+ 导入当前打开目录";
      confirmBtn.disabled = busy;
    }
  }

  async function openFolderPicker({
    title,
    startPath = "",
    showWritable = false,
    mode = "fs",
    continuous = false,
    onConfirm = null,
    getLinkState = null,
    onToggleDir = null,
    getStatusText = null,
  }) {
    pickerState.path = startPath;
    pickerState.showWritable = showWritable;
    pickerState.mode = mode;
    pickerState.continuous = Boolean(continuous && mode === "gallery");
    pickerState.filter = "";
    pickerState.items = [];
    pickerState.busyPaths = new Set();
    pickerState.sessionAdded = 0;
    pickerState.sessionRemoved = 0;
    pickerState.onConfirm = onConfirm;
    pickerState.getLinkState = getLinkState;
    pickerState.onToggleDir = onToggleDir;
    pickerState.getStatusText = getStatusText;
    $("#picker-title").textContent = title;
    $("#picker-dialog")?.classList.toggle("modal-gallery-picker", mode === "gallery");
    const pf = $("#picker-filter");
    if (pf) {
      pf.classList.toggle("hidden", mode !== "gallery");
      pf.value = "";
    }
    $("#picker-writable-wrap").classList.toggle("hidden", !showWritable);
    $("#picker-writable").checked = true;
    updatePickerContinuousUI();
    $("#modal-picker").classList.remove("hidden");
    await loadPickerDir(startPath);
  }

  function renderGalleryPickerList() {
    const list = $("#picker-list");
    if (!list) return;
    list.classList.add("picker-gallery-grid");
    list.innerHTML = "";
    const kw = (pickerState.filter || "").trim().toLowerCase();
    const items = kw
      ? pickerState.items.filter((d) => (d.name || "").toLowerCase().includes(kw))
      : pickerState.items;

    if (!items.length) {
      const msg = kw
        ? "没有匹配的目录"
        : (pickerState.path ? "此目录不含子目录，可直接点右下角导入当前目录" : "暂无已索引图库目录");
      list.innerHTML = `<div class="album-pick-empty" style="grid-column:1/-1">${msg}</div>`;
      return;
    }

    const frag = document.createDocumentFragment();
    for (const d of items) {
      const linkInfo = (pickerState.continuous && pickerState.getLinkState)
        ? pickerState.getLinkState(d.path)
        : { state: "none" };
      const isLinked = linkInfo.state === "linked";
      const isCovered = linkInfo.state === "covered";
      const isBusy = pickerState.busyPaths.has(d.path);

      const card = document.createElement("div");
      card.className = "picker-gal-card" + (isLinked ? " is-picked" : "") + (isCovered ? " is-covered" : "");
      const covers = d.covers || [];
      if (covers.length && covers[0].thumb_sm) {
        const img = document.createElement("img");
        img.className = "picker-gal-thumb";
        img.decoding = "async";
        img.alt = d.name;
        uiThumbLoader.observe(img, null, covers[0].thumb_sm);
        card.appendChild(img);
      } else {
        const empty = document.createElement("div");
        empty.className = "picker-gal-empty";
        empty.innerHTML = icon("folder", 18);
        card.appendChild(empty);
      }

      const body = document.createElement("div");
      body.className = "picker-gal-body";
      const tt = document.createElement("div");
      tt.className = "picker-gal-title";
      tt.textContent = d.name;
      tt.title = d.path;
      const mt = document.createElement("div");
      mt.className = "picker-gal-meta mono";
      mt.textContent = formatDirBrief(d);
      body.append(tt, mt);
      if (d.direct_subdirs > 0) {
        const subHint = document.createElement("div");
        subHint.className = "picker-gal-sub-hint";
        subHint.textContent = `含 ${d.direct_subdirs} 个子目录 · 点击进入`;
        body.appendChild(subHint);
      }
      card.appendChild(body);

      const impBtn = document.createElement("button");
      impBtn.type = "button";
      if (pickerState.continuous) {
        impBtn.disabled = isBusy || isCovered;
        if (isLinked) {
          impBtn.className = "btn btn-xs picker-gal-import picker-gal-toggle is-checked";
          impBtn.innerHTML = isBusy
            ? `<span>…</span>`
            : `${icon("check", 12)}<span class="lbl-checked">已选</span><span class="lbl-uncheck">取消</span>`;
          impBtn.title = `点击取消关联「${d.name}」`;
          impBtn.addEventListener("click", async (ev) => {
            ev.stopPropagation();
            if (pickerState.onToggleDir) await pickerState.onToggleDir(d, false);
          });
        } else if (isCovered) {
          impBtn.className = "btn btn-xs picker-gal-import picker-gal-toggle is-covered";
          impBtn.textContent = "上级已含";
          impBtn.title = `已被上级目录「${linkInfo.ancestor || ""}」递归包含`;
        } else {
          impBtn.className = "btn btn-xs btn-primary picker-gal-import picker-gal-toggle";
          impBtn.textContent = isBusy ? "…" : "+ 添加";
          impBtn.title = `将「${d.name}」连续加入当前相册`;
          impBtn.addEventListener("click", async (ev) => {
            ev.stopPropagation();
            if (pickerState.onToggleDir) await pickerState.onToggleDir(d, true);
          });
        }
      } else {
        impBtn.className = "btn btn-xs btn-primary picker-gal-import";
        impBtn.textContent = "导入";
        impBtn.title = `将「${d.name}」全部内容虚拟导入当前相册`;
        impBtn.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          const fn = pickerState.onConfirm;
          closeModal("modal-picker");
          if (fn) await fn(d.path);
        });
      }
      card.appendChild(impBtn);

      card.addEventListener("click", () => loadPickerDir(d.path));
      frag.appendChild(card);
    }
    list.appendChild(frag);
  }

  async function loadPickerDir(p) {
    uiThumbLoader.reset();
    if (pickerState.mode === "gallery") {
      const data = await apiGet(`/api/browse?path=${encodeURIComponent(p || "")}&sort=name&order=asc&page=1&page_size=1`);
      const dir = data.directory || {};
      pickerState.path = dir.path || "";
      pickerState.items = data.subdirs || [];
      renderPickerBreadcrumbs(pickerState.path);
      $("#picker-up").disabled = !pickerState.path;
      $("#picker-up").onclick = () => loadPickerDir(dir.parent_path || "");
      updatePickerContinuousUI();
      renderGalleryPickerList();
      return;
    }

    const data = await apiGet(`/api/fs/dirs?path=${encodeURIComponent(p || "")}`);
    pickerState.path = data.path || "";
    renderPickerBreadcrumbs(pickerState.path);
    $("#picker-up").disabled = !data.path;
    $("#picker-up").onclick = () => loadPickerDir(data.parent || "");
    updatePickerContinuousUI();
    const list = $("#picker-list");
    list.classList.remove("picker-gallery-grid");
    list.innerHTML = "";
    if (!(data.items || []).length) {
      list.innerHTML = `<div class="picker-row"><span style="color:var(--muted)">此目录下没有子目录</span></div>`;
      return;
    }
    for (const it of data.items) {
      const row = document.createElement("div");
      row.className = "picker-row";
      const nm = document.createElement("span");
      nm.className = "picker-name-wrap";
      nm.innerHTML = icon("folder", 15);
      const t = document.createElement("span");
      t.textContent = it.name;
      nm.appendChild(t);
      row.appendChild(nm);
      if (it.is_library) {
        const tag = document.createElement("span");
        tag.className = "picker-tag";
        tag.textContent = "已入库";
        row.appendChild(tag);
      }
      row.addEventListener("click", () => loadPickerDir(it.path));
      list.appendChild(row);
    }
  }

  let albumPickSource = { mediaIds: [], dirPaths: [] };
  async function openAlbumPicker(target) {
    if (Array.isArray(target)) {
      albumPickSource = { mediaIds: target, dirPaths: [] };
    } else if (target && typeof target === "object") {
      const dirs = [];
      if (target.dirPath) dirs.push(target.dirPath);
      if (Array.isArray(target.dirPaths)) {
        for (const dp of target.dirPaths) {
          if (dp && !dirs.includes(dp)) dirs.push(dp);
        }
      }
      albumPickSource = {
        mediaIds: Array.isArray(target.mediaIds) ? target.mediaIds : [],
        dirPaths: dirs,
      };
    } else {
      return;
    }
    if (!albumPickSource.mediaIds.length && !albumPickSource.dirPaths.length) return;
    $("#modal-album-pick").classList.remove("hidden");
    await refreshAlbumPickList();
  }

  async function refreshAlbumPickList() {
    const res = await apiGet("/api/albums");
    const list = $("#album-pick-list");
    list.innerHTML = "";
    const albums = res.albums || [];
    if (!albums.length) {
      list.innerHTML = `<div class="album-pick-empty">还没有自定义相册，请在上方输入名称快速创建并加入</div>`;
      return;
    }
    for (const alb of albums) {
      const row = document.createElement("div");
      row.className = "album-pick-row";

      if (alb.cover && alb.cover.thumb_sm) {
        const img = document.createElement("img");
        img.className = "album-pick-thumb";
        img.decoding = "async";
        img.alt = alb.name;
        uiThumbLoader.observe(img, null, alb.cover.thumb_sm);
        row.appendChild(img);
      } else {
        const empty = document.createElement("div");
        empty.className = "album-pick-thumb-empty";
        empty.innerHTML = icon("book-image", 18);
        row.appendChild(empty);
      }

      const body = document.createElement("div");
      body.className = "album-pick-body";
      const nm = document.createElement("div");
      nm.className = "album-pick-title";
      nm.textContent = alb.name;
      const cnt = document.createElement("div");
      cnt.className = "album-pick-meta mono";
      cnt.textContent = alb.item_count > 0 ? `共 ${alb.item_count} 项` : "空相册";
      body.append(nm, cnt);

      const act = document.createElement("span");
      act.className = "album-pick-action";
      act.textContent = "加入";

      row.append(body, act);
      row.addEventListener("click", async () => {
        try {
          const payload = { recursive: true };
          if (albumPickSource.mediaIds.length) payload.media_ids = albumPickSource.mediaIds;
          if (albumPickSource.dirPaths.length) payload.dir_paths = albumPickSource.dirPaths;
          const dirCnt = albumPickSource.dirPaths.length;
          const r = await apiJson(`/api/albums/${alb.id}/media`, "POST", payload);
          if (state.curAlbumId === alb.id) invalidateAlbumCache();
          closeModal("modal-album-pick");
          if (state.selectMode) setSelectMode(false);
          const prefix = dirCnt > 0 ? `已将 ${dirCnt} 个文件夹` : "已";
          toast(
            r.added > 0
              ? `${prefix}加入相册「${alb.name}」（新增 ${r.added} 项，不占额外空间）`
              : `所选内容已全部在相册「${alb.name}」中`
          );
          if (state.view === "albums") loadAlbumsView(true, { forceRefresh: state.curAlbumId === alb.id });
        } catch (e) {
          toast(e.message);
        }
      });
      list.appendChild(row);
    }
  }

  async function openSettingsOverlay(tabName = "libraries") {
    $("#settings-overlay").classList.remove("hidden");
    switchSettingsTab(tabName);
    await Promise.all([renderSettingsLibraries(), refreshHealth()]);
  }

  function closeSettingsOverlay() {
    clearInterval(state.tasksPollTimer);
    state.tasksPollTimer = null;
    clearInterval(state.aiPollTimer);
    state.aiPollTimer = null;
    $("#settings-overlay").classList.add("hidden");
  }

  function switchSettingsTab(tab) {
    const nonAdminLocked = Boolean(state.auth && state.auth.enabled && (!state.auth.user || state.auth.user.role !== "admin"));
    if (nonAdminLocked && ["libraries", "storage", "tasks", "ai"].includes(tab)) {
      tab = "users";
    }
    $$(".settings-tab").forEach((t) => t.classList.toggle("active", t.dataset.stab === tab));
    $("#settings-pane-libraries").classList.toggle("hidden", tab !== "libraries");
    $("#settings-pane-general").classList.toggle("hidden", tab !== "general");
    $("#settings-pane-tasks").classList.toggle("hidden", tab !== "tasks");
    $("#settings-pane-storage").classList.toggle("hidden", tab !== "storage");
    $("#settings-pane-ai").classList.toggle("hidden", tab !== "ai");
    $("#settings-pane-users")?.classList.toggle("hidden", tab !== "users");
    clearInterval(state.tasksPollTimer);
    state.tasksPollTimer = null;
    clearInterval(state.aiPollTimer);
    state.aiPollTimer = null;
    if (tab === "general") renderSettingsGeneral();
    if (tab === "storage") renderSettingsStorage();
    if (tab === "users") renderUsersSettingsPane();
    if (tab === "tasks") {
      renderTasksPane();
      state.tasksPollTimer = setInterval(() => {
        if (!state.taskDragging && !$("#settings-overlay").classList.contains("hidden") && !$("#settings-pane-tasks").classList.contains("hidden")) {
          renderTasksPane(false);
        }
      }, 2000);
    }
    if (tab === "ai") {
      renderAiSettingsPane(true);
      state.aiPollTimer = setInterval(() => {
        if (!$("#settings-overlay").classList.contains("hidden") && !$("#settings-pane-ai").classList.contains("hidden")) {
          renderAiSettingsPane(false);
        }
      }, 2000);
    }
  }

  function renderOfflineGuide(prefix, statusObj) {
    const pathEl = $(`#${prefix}-offline-path`);
    const listEl = $(`#${prefix}-offline-files`);
    if (!statusObj) return;
    if (pathEl && statusObj.model_dir) pathEl.textContent = statusObj.model_dir;
    if (!listEl) return;
    listEl.innerHTML = "";
    const files = statusObj.files || [];
    for (const f of files) {
      const row = document.createElement("div");
      row.className = "offline-file-row";
      const meta = document.createElement("div");
      meta.className = "offline-file-meta";
      const badge = document.createElement("span");
      badge.className = `offline-file-badge ${f.present ? "ok" : "missing"}`;
      badge.textContent = f.present ? "已就绪" : "缺失";
      const nameEl = document.createElement("strong");
      nameEl.className = "mono";
      nameEl.textContent = f.filename;
      const szEl = document.createElement("span");
      szEl.className = "mono";
      szEl.style.color = "var(--muted)";
      szEl.textContent = f.present ? fmtBytes(f.local_bytes) : `约 ${fmtBytes(f.approx_bytes)}`;
      meta.append(badge, nameEl, szEl);

      const links = document.createElement("div");
      links.className = "offline-links-group";
      const urls = f.urls || {};
      const linkSpecs = [
        ["hf", "Hugging Face 官方"],
        ["hf-mirror", "HF-Mirror"],
        ["modelscope", "ModelScope"],
      ];
      for (const [k, label] of linkSpecs) {
        if (!urls[k]) continue;
        const a = document.createElement("a");
        a.className = "offline-link";
        a.href = urls[k];
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.download = f.filename;
        a.textContent = label;
        links.appendChild(a);
      }
      row.append(meta, links);
      listEl.appendChild(row);
    }
  }

  async function runModelProbe(prefix, probeUrl, cfgUrl, selectId, resultsId, btnId) {
    const btn = $(btnId);
    const box = $(resultsId);
    if (btn) btn.disabled = true;
    if (box) {
      box.classList.remove("hidden");
      box.innerHTML = `<span class="probe-pill">正在从 NAS 探测各线路连通性与延迟…</span>`;
    }
    try {
      const res = await apiJson(probeUrl, "POST", {});
      if (!box) return;
      box.innerHTML = "";
      const list = res.results || [];
      for (const r of list) {
        const pill = document.createElement("button");
        pill.type = "button";
        pill.className = `probe-pill ${r.ok ? "ok" : "fail"}`;
        const isRec = res.recommended && res.recommended === r.id;
        pill.textContent = r.ok
          ? `${r.label} · ${r.latency_ms}ms${isRec ? " ★最快" : ""}`
          : `${r.label} · 不可达 (${r.error || "超时"})`;
        if (r.ok) {
          pill.title = "点击切换到此下载源";
          pill.addEventListener("click", async () => {
            const sel = $(selectId);
            if (sel) sel.value = r.id;
            await apiJson(cfgUrl, "PATCH", { mirror: r.id });
            if (prefix === "ai" && $("#ai-cfg-mirror")) $("#ai-cfg-mirror").value = r.id;
            toast(`已切换${prefix === "ai" ? "智能识别" : "人脸"}下载源：${r.label}`);
          });
        }
        box.appendChild(pill);
      }
      if (!res.recommended) {
        const tip = document.createElement("span");
        tip.className = "probe-pill fail";
        tip.textContent = "NAS 当前无法直连在线源，请点右侧「官方直链 / 离线下载」用本机下载后放入目录";
        box.appendChild(tip);
      }
    } catch (e) {
      if (box) box.innerHTML = `<span class="probe-pill fail">探测失败：${e.message}</span>`;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function renderAiSettingsPane(syncAdvanced = false) {
    try {
      const st = await apiGet("/api/ai/status");
      state.lastAiStatus = st;
      const cfg = st.config || {};
      const counts = st.counts || {};
      const dl = st.download || {};

      $("#ai-enabled-switch").checked = cfg.enabled !== false;
      $("#ai-video-enhanced").checked = !!cfg.video_enhanced;
      const dlMir = $("#ai-dl-mirror");
      if (dlMir && (syncAdvanced || document.activeElement !== dlMir)) {
        dlMir.value = cfg.mirror || "auto";
      }
      if (syncAdvanced) {
        $("#ai-cfg-threads").value = String(cfg.threads || 4);
        $("#ai-cfg-batch").value = String(cfg.batch_size || 8);
        $("#ai-cfg-minscore").value = String(cfg.min_score ?? 0.055);
        $("#ai-cfg-catthresh").value = String(cfg.cat_threshold ?? 0.095);
        $("#ai-cfg-dupthresh").value = String(cfg.dup_threshold ?? 0.96);
        $("#ai-cfg-mirror").value = cfg.mirror || "auto";
      }
      renderOfflineGuide("ai", st);

      const dlBtn = $("#btn-ai-download");
      const dlTrack = $("#ai-dl-track");
      const dlFill = $("#ai-dl-fill");
      if (st.model_ready) {
        $("#ai-model-title").textContent = "多模态识别模型：已就绪（SigLIP 2 Base-256 INT8）";
        $("#ai-model-sub").textContent = `本地模型体积 ${fmtBytes(st.model_bytes)} · 路径：${st.model_dir}`;
        dlBtn.classList.add("hidden");
        dlTrack.classList.add("hidden");
      } else if (dl.downloading) {
        const pct = dl.total_bytes > 0 ? Math.min(100, Math.round((dl.downloaded_bytes / dl.total_bytes) * 100)) : 0;
        const srcTag = dl.active_source ? ` · ${dl.active_source}` : "";
        $("#ai-model-title").textContent = `正在下载模型文件（${dl.files_done}/${dl.files_total}${srcTag}）: ${dl.current_file || "连接中…"}`;
        $("#ai-model-sub").textContent = `${fmtBytes(dl.downloaded_bytes)} / ${fmtBytes(dl.total_bytes)} (${pct}%)`;
        dlBtn.classList.add("hidden");
        dlTrack.classList.remove("hidden");
        dlFill.style.width = `${pct}%`;
      } else {
        $("#ai-model-title").textContent = "多模态识别模型：尚未下载";
        $("#ai-model-sub").textContent = dl.error ? `上次下载失败：${dl.error}` : `模型仓库 ${st.model_repo}（约 365 MB，一次性保存到 SSD）`;
        dlBtn.classList.remove("hidden");
        dlTrack.classList.add("hidden");
      }

      const idxTot = counts.indexed_total || 0;
      const totM = counts.total_media || 0;
      const pctIdx = totM > 0 ? Math.min(100, Math.round((idxTot / totM) * 100)) : 0;
      $("#ai-idx-label").textContent = `全库识别覆盖率 (${pctIdx}%) · 已生成 ${counts.categories_count || 0} 个智能分类`;
      $("#ai-idx-stats").textContent = `${idxTot.toLocaleString()} / ${totM.toLocaleString()}（图 ${counts.indexed_images || 0} · 视频 ${counts.indexed_videos || 0} · 增强视频 ${counts.enhanced_videos || 0}）`;
      $("#ai-idx-fill").style.width = `${pctIdx}%`;

      $("#btn-ai-index-all").disabled = !st.model_ready;
      $("#btn-ai-index-dir").disabled = !st.model_ready;
      $("#btn-ai-classify").disabled = idxTot === 0;
      $("#btn-ai-duplicates").disabled = idxTot < 2;
      $("#btn-ai-enhance-videos").disabled = !st.model_ready;
    } catch (_) {}

    try {
      const fst = await apiGet("/api/faces/status");
      state.lastFaceStatus = fst;
      const fcfg = fst.config || {};
      const fcnt = fst.counts || {};
      const fdl = fst.download || {};

      if ($("#face-enabled-switch")) $("#face-enabled-switch").checked = fcfg.enabled !== false;
      const fDlMir = $("#face-dl-mirror");
      if (fDlMir && (syncAdvanced || document.activeElement !== fDlMir)) {
        fDlMir.value = fcfg.mirror || "auto";
      }
      if (syncAdvanced) {
        if ($("#face-cfg-det")) $("#face-cfg-det").value = String(fcfg.det_threshold ?? 0.5);
        if ($("#face-cfg-cluster")) $("#face-cfg-cluster").value = String(fcfg.cluster_threshold ?? 0.45);
      }
      renderOfflineGuide("face", fst);

      const fDlBtn = $("#btn-face-download");
      const fDlTrack = $("#face-dl-track");
      const fDlFill = $("#face-dl-fill");
      if (fst.model_ready) {
        $("#face-model-title").textContent = "本地人脸识别与人物聚类：已就绪（InsightFace buffalo_sc）";
        $("#face-model-sub").textContent = `本地模型体积 ${fmtBytes(fst.model_bytes)} · 共识别出 ${fcnt.people_count || 0} 位人物 / ${fcnt.faces_count || 0} 张人脸`;
        fDlBtn?.classList.add("hidden");
        fDlTrack?.classList.add("hidden");
      } else if (fdl.downloading) {
        const fpct = fdl.total_bytes > 0 ? Math.min(100, Math.round((fdl.downloaded_bytes / fdl.total_bytes) * 100)) : 0;
        const fsrcTag = fdl.active_source ? ` · ${fdl.active_source}` : "";
        $("#face-model-title").textContent = `正在下载人脸模型（${fdl.files_done}/${fdl.files_total}${fsrcTag}）: ${fdl.current_file || "连接中…"}`;
        $("#face-model-sub").textContent = `${fmtBytes(fdl.downloaded_bytes)} / ${fmtBytes(fdl.total_bytes)} (${fpct}%)`;
        fDlBtn?.classList.add("hidden");
        fDlTrack?.classList.remove("hidden");
        if (fDlFill) fDlFill.style.width = `${fpct}%`;
      } else {
        $("#face-model-title").textContent = "本地人脸识别与人物聚类：模型尚未下载";
        $("#face-model-sub").textContent = fdl.error ? `上次下载失败：${fdl.error}` : `仅 ~15.4 MB（${fst.model_repo}），纯本地 ONNX 人脸检测与同人聚类`;
        fDlBtn?.classList.remove("hidden");
        fDlTrack?.classList.add("hidden");
      }

      const fScanned = fcnt.scanned_total || 0;
      const fTotal = fcnt.total_images || 0;
      const fPct = fTotal > 0 ? Math.min(100, Math.round((fScanned / fTotal) * 100)) : 0;
      $("#face-idx-label").textContent = `人脸扫描进度 (${fPct}%) · ${fcnt.people_count || 0} 位人物`;
      $("#face-idx-stats").textContent = `${fScanned.toLocaleString()} / ${fTotal.toLocaleString()}（人脸 ${fcnt.faces_count || 0}）`;
      $("#face-idx-fill").style.width = `${fPct}%`;
      if ($("#btn-face-index")) $("#btn-face-index").disabled = !fst.model_ready;
      if ($("#btn-face-cluster")) $("#btn-face-cluster").disabled = (fcnt.faces_count || 0) === 0;
    } catch (_) {}
  }

  async function renderUsersSettingsPane() {
    try {
      const [authSt, libsRes] = await Promise.all([
        apiGet("/api/auth/status"),
        apiGet("/api/libraries"),
      ]);
      applyAuthUi(authSt);
      state.userLibsCache = libsRes.libraries || [];

      const sw = $("#auth-enabled-switch");
      if (sw) sw.checked = !!authSt.enabled;
      const setupCard = $("#auth-setup-inline-card");
      if (setupCard) setupCard.classList.toggle("hidden", !!authSt.has_users);

      const isAuthed = !!(authSt.enabled && authSt.user);
      const isAdmin = !authSt.enabled || (authSt.user && authSt.user.role === "admin");
      if (sw) sw.disabled = authSt.enabled && !isAdmin;
      $("#btn-user-add")?.classList.toggle("hidden", !isAdmin);
      $("#btn-change-my-pw")?.classList.toggle("hidden", !isAuthed);

      const sumSub = $("#users-summary-sub");
      if (sumSub) {
        if (isAuthed) {
          sumSub.textContent = `当前登录：${authSt.user.display_name} (@${authSt.user.username} · ${authSt.user.role === "admin" ? "管理员" : "普通用户"})`;
        } else if (authSt.has_users) {
          sumSub.textContent = "登录验证当前为关闭状态（默认单用户免密访问）";
        } else {
          sumSub.textContent = "单用户免密模式 · 尚未配置账号";
        }
      }

      const listEl = $("#settings-users-list");
      if (!listEl) return;
      listEl.innerHTML = "";

      if (isAuthed) {
        const selfRow = document.createElement("div");
        selfRow.className = "user-row";
        selfRow.innerHTML = `<div class="user-row-main"><strong>当前会话</strong><span class="mono" style="color:var(--muted)">@${authSt.user.username}</span></div>`;
        const loBtn = document.createElement("button");
        loBtn.type = "button";
        loBtn.className = "btn btn-sm";
        loBtn.innerHTML = icon("log-out", 13) + "<span>退出登录</span>";
        loBtn.addEventListener("click", async () => {
          sharedThumbStore.clear();
          await thumbDiskCache.clear();
          await apiJson("/api/auth/logout", "POST", {});
          window.location.reload();
        });
        selfRow.appendChild(loBtn);
        listEl.appendChild(selfRow);
      }

      if (!isAdmin) return;
      const uRes = await apiGet("/api/users");
      const users = uRes.users || [];
      if (!users.length) {
        const emp = document.createElement("div");
        emp.className = "ai-card-sub";
        emp.textContent = "暂无账号记录；建议先创建管理员再启用登录保护。";
        listEl.appendChild(emp);
        return;
      }

      const libNames = new Map((state.userLibsCache || []).map((l) => [String(l.id), l.name]));
      for (const u of users) {
        const row = document.createElement("div");
        row.className = "user-row";

        const main = document.createElement("div");
        main.className = "user-row-main";
        const nm = document.createElement("strong");
        nm.textContent = u.display_name || u.username;
        const un = document.createElement("span");
        un.className = "mono";
        un.style.color = "var(--muted)";
        un.textContent = `@${u.username}`;
        const rtag = document.createElement("span");
        rtag.className = "user-role-tag" + (u.role === "admin" ? " admin" : "");
        rtag.textContent = u.role === "admin" ? "管理员" : "普通用户";
        main.append(nm, un, rtag);
        if (!u.enabled) {
          const dtag = document.createElement("span");
          dtag.className = "user-role-tag";
          dtag.textContent = "已停用";
          main.appendChild(dtag);
        }
        const aclSpan = document.createElement("span");
        aclSpan.className = "mono";
        aclSpan.style.fontSize = "11px";
        aclSpan.style.color = "var(--muted)";
        if (u.role === "admin") {
          aclSpan.textContent = "全部图库（完全权限）";
        } else {
          const perms = u.library_permissions || {};
          const parts = Object.entries(perms).map(([lid, cw]) => `${libNames.get(String(lid)) || "#" + lid}(${cw ? "读写" : "只读"})`);
          aclSpan.textContent = parts.length ? parts.join(" · ") : "未授权任何图库";
        }
        main.appendChild(aclSpan);

        const acts = document.createElement("div");
        acts.className = "user-row-actions";
        const edBtn = document.createElement("button");
        edBtn.type = "button";
        edBtn.className = "btn btn-xs";
        edBtn.textContent = "编辑权限";
        edBtn.addEventListener("click", () => openUserModal(u));
        acts.appendChild(edBtn);
        if (!authSt.user || Number(authSt.user.id) !== Number(u.id)) {
          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "btn btn-xs btn-danger-soft";
          delBtn.textContent = "删除";
          delBtn.addEventListener("click", () => {
            showTrashConfirm(`确定删除账号「${u.username}」吗？`, async () => {
              await apiJson(`/api/users/${u.id}`, "DELETE", {});
              toast("账号已删除");
              renderUsersSettingsPane();
            });
          });
          acts.appendChild(delBtn);
        }
        row.append(main, acts);
        listEl.appendChild(row);
      }
    } catch (e) {
      toast(`加载账号信息失败：${e.message}`);
    }
  }

  function openUserModal(existingUser = null) {
    state.editingUserId = existingUser ? Number(existingUser.id) : null;
    $("#user-modal-title").textContent = existingUser ? `编辑用户：${existingUser.username}` : "新建用户";
    const unInput = $("#um-username");
    unInput.value = existingUser ? existingUser.username : "";
    unInput.disabled = !!existingUser;
    $("#um-display-name").value = existingUser ? (existingUser.display_name || "") : "";
    $("#um-role").value = existingUser ? (existingUser.role || "user") : "user";
    $("#um-password").value = "";
    $("#um-password").required = !existingUser;
    $("#um-pw-label").textContent = existingUser ? "重置密码（留空则不改）" : "登录密码";
    $("#um-enabled").checked = existingUser ? !!existingUser.enabled : true;

    const perms = (existingUser && existingUser.library_permissions) || {};
    const wrap = $("#um-libs-list");
    wrap.innerHTML = "";
    for (const lb of state.userLibsCache || []) {
      const lid = String(lb.id);
      const hasAccess = existingUser ? (lid in perms || Number(lid) in perms) : true;
      const canWrite = existingUser ? !!(perms[lid] ?? perms[Number(lid)]) : false;
      const item = document.createElement("div");
      item.className = "um-lib-item";
      item.innerHTML = `
        <label style="display:flex;align-items:center;gap:7px;cursor:pointer">
          <input type="checkbox" class="um-lib-read" data-lib-id="${lid}" ${hasAccess ? "checked" : ""} />
          <span>${lb.name}</span>
          <span class="mono" style="color:var(--muted);font-size:11px">${lb.root_path}</span>
        </label>
        <label style="display:flex;align-items:center;gap:5px;cursor:pointer;font-size:11.5px;color:var(--muted)">
          <input type="checkbox" class="um-lib-write" data-lib-id="${lid}" ${canWrite ? "checked" : ""} ${!lb.writable ? "disabled" : ""} />
          <span>允许修改删除</span>
        </label>
      `;
      wrap.appendChild(item);
    }
    const syncLibsVis = () => {
      const isAdm = $("#um-role").value === "admin";
      $("#um-libs-title").classList.toggle("hidden", isAdm);
      wrap.classList.toggle("hidden", isAdm);
    };
    $("#um-role").onchange = syncLibsVis;
    syncLibsVis();
    $("#modal-user-edit").classList.remove("hidden");
  }

  function syncSchedInputsVisibility() {
    const mode = $("#sched-mode").value;
    $("#sched-time-wrap").classList.toggle("hidden", mode !== "daily");
    $("#sched-hours-wrap").classList.toggle("hidden", mode !== "interval");
    $("#sched-daily-mode-wrap")?.classList.toggle("hidden", mode !== "daily");
  }

  function renderWatcherCard(w, syncForm = true) {
    if (!w || !$("#watcher-card")) return;
    const pill = $("#watcher-status-pill");
    const meta = $("#watcher-status-meta");
    if (syncForm) {
      if ($("#watcher-enabled")) $("#watcher-enabled").checked = !!w.enabled;
      if ($("#watcher-debounce")) $("#watcher-debounce").value = String(w.debounce_sec ?? 3);
    }
    if (!w.supported) {
      pill.className = "watcher-status-pill off mono";
      pill.textContent = "非 Linux 平台不可用";
      meta.textContent = `当前运行环境 (${w.platform || "unknown"}) 不支持内核 inotify，将依赖定时与手动快速增量扫描。`;
      return;
    }
    if (!w.enabled) {
      pill.className = "watcher-status-pill off mono";
      pill.textContent = "已关闭";
      meta.textContent = "开启后可毫秒级捕获 NAS 新增/删改文件，防抖后仅局部扫描对应目录。";
      return;
    }
    if (w.limit_reached) {
      pill.className = "watcher-status-pill warn mono";
      pill.textContent = `配额已满 (${(w.watches_count || 0).toLocaleString()})`;
      meta.textContent = w.last_error || "已达 inotify watch 上限，请在宿主机执行：sysctl -w fs.inotify.max_user_watches=524288";
      return;
    }
    if (w.running) {
      pill.className = "watcher-status-pill ok mono";
      pill.textContent = `监听中 · ${(w.watches_count || 0).toLocaleString()} 目录`;
      const hostMax = w.host_max_user_watches ? `内核上限 ${Number(w.host_max_user_watches).toLocaleString()}` : "";
      const parts = [
        `已捕获 ${Number(w.events_total || 0).toLocaleString()} 次变更`,
        `自动触发 ${Number(w.scans_triggered || 0).toLocaleString()} 次局部扫描`,
      ];
      if (Number(w.pending_dirs || 0) > 0) parts.push(`防抖排队 ${w.pending_dirs} 目录`);
      if (hostMax) parts.push(hostMax);
      meta.textContent = parts.join(" · ");
    } else {
      pill.className = "watcher-status-pill warn mono";
      pill.textContent = "未运行";
      meta.textContent = w.last_error || "等待监听服务启动…";
    }
  }

  async function renderTasksPane(syncForm = true) {
    try {
      const data = await apiGet("/api/tasks");
      const sched = data.schedule || {};
      if (syncForm) {
        $("#sched-mode").value = sched.enabled ? (sched.mode || "daily") : "off";
        $("#sched-time").value = sched.daily_time || "03:00";
        $("#sched-hours").value = String(sched.interval_hours || 12);
        if ($("#sched-daily-mode")) $("#sched-daily-mode").value = sched.daily_scan_mode || "deep";
        $("#pipe-thumb-sm").checked = sched.auto_thumb_sm !== false;
        if ($("#pipe-thumb-lg")) $("#pipe-thumb-lg").checked = !!sched.auto_thumb_lg;
        if ($("#pipe-meta")) $("#pipe-meta").checked = sched.auto_meta !== false;
        $("#pipe-ai").checked = !!sched.auto_ai;
        syncSchedInputsVisibility();
      }
      renderWatcherCard(data.watcher, syncForm);
      $("#sched-next-pill").textContent = `下次执行：${sched.next_run_at || "未开启"}`;

      const pBtn = $("#btn-tasks-pause");
      pBtn.innerHTML = data.paused
        ? icon("play", 14) + "<span>继续队列</span>"
        : icon("pause", 14) + "<span>暂停队列</span>";

      const list = $("#tasks-jobs-list");
      list.innerHTML = "";
      const jobs = data.jobs || [];
      if (!jobs.length) {
        list.innerHTML = `<div class="empty-state"><p class="empty-title">暂无历史或排队任务</p><p class="empty-desc">触发扫描或到达每日定时计划后，新发现的媒体会自动依次执行各阶段任务。</p></div>`;
        return;
      }
      const statusText = { running: "运行中", queued: "排队中", done: "已完成", cancelled: "已取消", failed: "失败" };
      let dragSrcRow = null;
      for (const j of jobs) {
        const row = document.createElement("div");
        const isQueued = j.status === "queued";
        row.className = "task-row" + (isQueued ? " draggable-task" : "");
        if (isQueued) {
          row.draggable = true;
          row.dataset.jobId = String(j.id);
          const grip = document.createElement("span");
          grip.className = "task-drag-handle";
          grip.title = "上下拖拽调整执行顺序";
          grip.innerHTML = icon("grip-vertical", 15);
          row.appendChild(grip);

          row.addEventListener("dragstart", (ev) => {
            dragSrcRow = row;
            state.taskDragging = true;
            row.classList.add("dragging");
            if (ev.dataTransfer) {
              ev.dataTransfer.effectAllowed = "move";
              ev.dataTransfer.setData("text/plain", String(j.id));
            }
          });
          row.addEventListener("dragover", (ev) => {
            if (!dragSrcRow || dragSrcRow === row) return;
            ev.preventDefault();
            const rect = row.getBoundingClientRect();
            const before = ev.clientY < rect.top + rect.height / 2;
            row.classList.toggle("drag-over-top", before);
            row.classList.toggle("drag-over-bottom", !before);
          });
          row.addEventListener("dragleave", () => {
            row.classList.remove("drag-over-top", "drag-over-bottom");
          });
          row.addEventListener("drop", async (ev) => {
            ev.preventDefault();
            const before = row.classList.contains("drag-over-top");
            row.classList.remove("drag-over-top", "drag-over-bottom");
            if (!dragSrcRow || dragSrcRow === row) return;
            if (before) list.insertBefore(dragSrcRow, row);
            else list.insertBefore(dragSrcRow, row.nextSibling);
            const orderedIds = Array.from(list.querySelectorAll(".task-row[data-job-id]")).map((el) => Number(el.dataset.jobId));
            try {
              await apiJson("/api/tasks/reorder", "POST", { job_ids: orderedIds });
              toast("已调整排队执行顺序");
              renderTasksPane(false);
            } catch (e) {
              toast(e.message);
            }
          });
          row.addEventListener("dragend", () => {
            state.taskDragging = false;
            row.classList.remove("dragging");
            list.querySelectorAll(".task-row").forEach((el) => el.classList.remove("drag-over-top", "drag-over-bottom"));
            dragSrcRow = null;
          });
        }

        const main = document.createElement("div");
        main.className = "task-main";

        const top = document.createElement("div");
        top.className = "task-top";
        const st = document.createElement("span");
        st.className = `task-status ${j.status}`;
        st.textContent = statusText[j.status] || j.status;
        const ttl = document.createElement("span");
        ttl.className = "task-title";
        ttl.textContent = j.title;
        top.append(st, ttl);
        if (j.scope_path) {
          const sc = document.createElement("span");
          sc.className = "mono";
          sc.style.fontSize = "11.5px";
          sc.style.color = "var(--muted)";
          sc.textContent = j.scope_path;
          top.appendChild(sc);
        }
        main.appendChild(top);

        const msg = document.createElement("div");
        msg.className = "task-msg mono";
        msg.textContent = `${j.message || ""}${j.total > 0 ? ` (${j.progress}/${j.total})` : ""}`;
        main.appendChild(msg);

        if ((j.status === "running" || j.status === "queued") && j.total > 0) {
          const pct = Math.min(100, Math.round((j.progress / j.total) * 100));
          const pb = document.createElement("div");
          pb.className = "task-pbar";
          pb.innerHTML = `<div class="task-pfill" style="width:${pct}%"></div>`;
          main.appendChild(pb);
        }
        row.appendChild(main);

        if (j.status === "running" || j.status === "queued") {
          const acts = document.createElement("div");
          acts.className = "task-row-actions";
          if (isQueued) {
            const pBtn = document.createElement("button");
            pBtn.type = "button";
            pBtn.className = "btn btn-xs";
            pBtn.title = "立即插队执行（当前大任务将在本批完成后自动让位续跑）";
            pBtn.innerHTML = icon("arrow-up", 12) + "<span>插队执行</span>";
            pBtn.addEventListener("click", async () => {
              await apiJson(`/api/tasks/${j.id}/promote`, "POST", { preempt: true });
              toast("已插队置顶，当前任务将在本批完成后自动让位");
              renderTasksPane(false);
            });
            acts.appendChild(pBtn);
          }
          const cBtn = document.createElement("button");
          cBtn.type = "button";
          cBtn.className = "btn btn-xs btn-danger-soft";
          cBtn.textContent = "取消";
          cBtn.addEventListener("click", async () => {
            await apiJson(`/api/tasks/${j.id}/cancel`, "POST", {});
            toast("已取消任务");
            renderTasksPane(false);
          });
          acts.appendChild(cBtn);
          row.appendChild(acts);
        }
        list.appendChild(row);
      }
    } catch (_) {}
  }

  async function renderSettingsLibraries() {
    const res = await apiGet("/api/libraries");
    const list = $("#libs-list");
    list.innerHTML = "";
    const libs = res.libraries || [];
    if (!libs.length) {
      list.innerHTML = `<div class="empty-state"><p class="empty-title">还没有接入任何图库目录</p><p class="empty-desc">点击右上角「添加媒体目录」选择一个目录开始索引。</p></div>`;
      return;
    }
    for (const lib of libs) {
      const card = document.createElement("div");
      card.className = "lib-card";
      const main = document.createElement("div");
      main.className = "lib-card-main";

      const top = document.createElement("div");
      top.className = "lib-card-top";
      const title = document.createElement("span");
      title.className = "lib-card-title";
      title.textContent = lib.name;
      top.appendChild(title);

      if (lib.volume_label) {
        const vp = document.createElement("span");
        vp.className = "lib-pill vol";
        vp.textContent = lib.volume_label;
        top.appendChild(vp);
      }
      if (lib.is_default) {
        const dp = document.createElement("span");
        dp.className = "lib-pill def";
        dp.textContent = "默认图库";
        top.appendChild(dp);
      }
      if (!lib.writable) {
        const ro = document.createElement("span");
        ro.className = "lib-pill ro";
        ro.textContent = "仅浏览 (只读)";
        top.appendChild(ro);
      }
      if (Number(lib.ignore_count || 0) > 0) {
        const ig = document.createElement("span");
        ig.className = "lib-pill vol";
        ig.title = lib.ignore_patterns || "";
        ig.textContent = `忽略 ${lib.ignore_count} 项`;
        top.appendChild(ig);
      }

      const renameLibBtn = document.createElement("button");
      renameLibBtn.type = "button";
      renameLibBtn.className = "link-btn";
      renameLibBtn.innerHTML = icon("pencil", 12) + "<span>改名</span>";
      renameLibBtn.addEventListener("click", () => {
        showPrompt("修改图库显示名称", lib.name, async (newName) => {
          await apiJson(`/api/libraries/${lib.id}`, "PATCH", { name: newName });
          toast(`图库名称已更新为「${newName}」`);
          state.treeChildren.clear();
          await Promise.all([renderSettingsLibraries(), reloadCurrentView(), revealTreeToPath(state.path)]);
        });
      });
      top.appendChild(renameLibBtn);

      const pathEl = document.createElement("div");
      pathEl.className = "lib-card-path mono";
      pathEl.textContent = lib.root_path;

      const statsEl = document.createElement("div");
      statsEl.className = "lib-card-stats mono";
      statsEl.textContent = `${lib.direct_subdirs || 0} 个一级子目录 · ${lib.total_images.toLocaleString()} 图 · ${lib.total_videos.toLocaleString()} 视频 · ${fmtBytes(lib.total_bytes)}`;

      main.append(top, pathEl, statsEl);

      const ctrl = document.createElement("div");
      ctrl.className = "lib-card-ctrl";

      const swLbl = document.createElement("label");
      swLbl.className = "switch-label";
      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.className = "switch-input";
      chk.checked = !!lib.writable;
      chk.addEventListener("change", async () => {
        await apiJson(`/api/libraries/${lib.id}`, "PATCH", { writable: chk.checked });
        toast(chk.checked ? `已开启「${lib.name}」文件管理权限` : `已将「${lib.name}」设为只读`);
        await Promise.all([renderSettingsLibraries(), reloadCurrentView()]);
      });
      const track = document.createElement("span");
      track.className = "switch-track";
      const txt = document.createElement("span");
      txt.textContent = "允许文件管理";
      swLbl.append(chk, track, txt);

      const ignoreBtn = document.createElement("button");
      ignoreBtn.type = "button";
      ignoreBtn.className = "btn btn-sm";
      ignoreBtn.title = "设置跳过不扫描的目录或文件名通配符（逗号分隔，如：cache, @Recycle, raw/*.tmp）";
      ignoreBtn.textContent = "忽略规则";
      ignoreBtn.addEventListener("click", () => {
        showPrompt(
          `图库「${lib.name}」忽略规则（逗号分隔，支持通配符）`,
          lib.ignore_patterns || "",
          async (val) => {
            await apiJson(`/api/libraries/${lib.id}`, "PATCH", { ignore_patterns: String(val || "").trim() });
            toast("忽略规则已保存，下次扫描将自动生效");
            await renderSettingsLibraries();
          }
        );
      });

      const scanBtn = document.createElement("button");
      scanBtn.type = "button";
      scanBtn.className = "btn btn-sm";
      scanBtn.innerHTML = icon("refresh-cw", 13) + "<span>扫描</span>";
      scanBtn.addEventListener("click", () => triggerScan(lib.root_path));

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-sm btn-danger-soft";
      delBtn.innerHTML = icon("trash-2", 13) + "<span>移除</span>";
      delBtn.addEventListener("click", () => {
        showTrashConfirm(`确定从 Folio 索引中移除图库「${lib.name}」(${lib.root_path}) 吗？此操作仅移除数据库记录，不会删除硬盘原文件。`, async () => {
          await apiJson(`/api/libraries/${lib.id}`, "DELETE");
          toast(`已移除图库索引：${lib.name}`);
          state.treeChildren.clear();
          if (state.path.startsWith(lib.root_path)) state.path = "";
          await Promise.all([renderSettingsLibraries(), refreshHealth(), reloadCurrentView(), revealTreeToPath(state.path)]);
        });
      });

      ctrl.append(swLbl, ignoreBtn, scanBtn, delBtn);
      card.append(main, ctrl);
      list.appendChild(card);
    }
  }

  function renderUiCacheCard() {
    const sw = $("#ui-state-enabled-switch");
    const lbl = $("#ui-state-enabled-lbl");
    const meta = $("#ui-cache-meta");
    if (sw) sw.checked = !!state.uiStateEnabled;
    if (lbl) lbl.textContent = state.uiStateEnabled ? "已启用" : "已关闭";
    if (!meta) return;
    if (!state.uiStateEnabled) {
      meta.textContent = "状态：已关闭（下次刷新将回到默认根目录首页，不再写入浏览位置缓存）";
      return;
    }
    const fCnt = Object.keys(state.folderScrolls || {}).length;
    const vCnt = Object.keys(state.videoPositions || {}).length;
    const eCnt = Math.max(0, (state.treeExpanded ? state.treeExpanded.size : 1) - 1);
    meta.textContent = `状态：已启用（浏览器本地 + 服务端 SQLite 双层同步） · 已记忆目录位置 ${fCnt} 个 · 展开树节点 ${eCnt} 个 · 视频播放断点 ${vCnt} 个`;
  }

  function renderSettingsGeneral() {
    applyAppearanceUi();
    renderUiCacheCard();
    const lp = $("#pref-lb-paper");
    if (lp) lp.value = state.lbPaper ? "paper" : "dark";
    const lf = $("#pref-lb-fit-fill");
    if (lf) lf.value = state.lbFitFill ? "fill" : "native";
    const an = $("#pref-vp-autonext");
    if (an) an.checked = !!state.vpAutoNext;
    const sp = $("#pref-strip-pos");
    if (sp) sp.value = pickEnum(state.lbPreviewMode, UI_PREVIEW_MODES, "off");
    const pv = $("#pref-grid-size-val");
    if (pv) pv.textContent = `${clampGridSize(state.gridSize)} px`;
  }

  function updateCacheStrategyHint(rawVal) {
    const el = $("#cache-strategy-hint");
    if (!el) return;
    const v = Number(rawVal);
    if (v >= 9999) {
      el.textContent = "当前策略：全部图片直接读取无损原片，完全跳过 2K 预览生成，适合局域网高速看图。";
    } else if (v <= 2) {
      el.textContent = "当前策略：仅 ≤ 2 MB 图片直出原图，其余先在服务端内存中按 2K 加载，显著节省远程或弱网带宽。";
    } else {
      el.textContent = "当前策略：≤ 8 MB 直接读取无损原图；超大图先在服务端内存中即时生成 2K 预览，放大或点「查看原图」无损加载。";
    }
  }

  function renderSettingsStorage() {
    const box = $("#settings-storage-cards");
    const toggleBtn = $("#btn-warmup-toggle");
    if (!box) return;
    const h = state.lastHealth;
    if (!h) {
      box.innerHTML = "";
      if ($("#warmup-label")) $("#warmup-label").textContent = "缩略图后台预热";
      if ($("#warmup-stats")) $("#warmup-stats").textContent = "-- / --";
      if ($("#warmup-fill")) $("#warmup-fill").style.width = "0%";
      return;
    }
    const stats = h.stats || {};
    const cache = h.cache || {};
    const warmup = h.warmup || {};
    const smCount = cache.sm_count ?? cache.thumbs_count ?? 0;
    const smBytes = cache.sm_bytes ?? cache.thumbs_bytes ?? 0;
    const ramCount = cache.ram_count || 0;
    const ramBytes = cache.ram_bytes || 0;
    const ramLimitMb = cache.ram_cache_mb ?? 512;
    const rawDirectMb = cache.raw_direct_mb ?? 8;
    const workers = cache.thumb_workers ?? 4;

    const rawSelVal = rawDirectMb >= 9999 ? 9999 : (rawDirectMb <= 2 ? 2 : 8);
    if ($("#cache-raw-direct")) $("#cache-raw-direct").value = String(rawSelVal);
    if ($("#cache-ram-limit")) $("#cache-ram-limit").value = String(ramLimitMb);
    if ($("#cache-thumb-workers")) $("#cache-thumb-workers").value = String(workers);
    updateCacheStrategyHint(rawSelVal);
    if ($("#cache-tier-meta")) {
      $("#cache-tier-meta").textContent =
        `网格缩略图 (sm)：${smCount.toLocaleString()} 张 (${fmtBytes(smBytes)}) · ` +
        `服务端内存热缓存 (RAM)：${ramCount.toLocaleString()} 张 (${fmtBytes(ramBytes)} / ${ramLimitMb} MB)`;
    }

    const totalItems = (stats.total_images || 0) + (stats.total_videos || 0);
    const cachedCount = smCount || cache.thumbs_count || 0;
    const pct = totalItems > 0 ? Math.min(100, Math.round((cachedCount / totalItems) * 100)) : 0;
    const phaseMap = {
      covers: "正在预热目录封面",
      folder: "正在优先预热当前打开文件夹",
      library: `正在 ${workers} 线程全库静默预热（前台浏览自动让路）`,
      paused: "后台预热已暂停",
      idle: cachedCount >= totalItems && totalItems > 0 ? "全库缩略图预热已完成" : "等待后台预热",
    };

    const label = phaseMap[warmup.phase] || (warmup.active ? "正在后台预热缩略图" : "就绪");
    if ($("#warmup-label")) $("#warmup-label").textContent = label;
    if ($("#warmup-stats")) $("#warmup-stats").textContent = `${cachedCount.toLocaleString()} / ${totalItems.toLocaleString()} (${pct}%)`;
    if ($("#warmup-fill")) $("#warmup-fill").style.width = `${pct}%`;
    if (toggleBtn) {
      toggleBtn.innerHTML = warmup.paused
        ? icon("play", 14) + "<span>继续预热</span>"
        : icon("pause", 14) + "<span>暂停预热</span>";
    }

    const cards = [
      {
        label: "已索引媒体总数",
        val: `${totalItems.toLocaleString()}`,
        sub: `${(stats.total_images || 0).toLocaleString()} 图 · ${(stats.total_videos || 0).toLocaleString()} 视频 · ${fmtBytes(stats.total_bytes || 0)}`,
      },
      {
        label: "SQLite 索引库",
        val: fmtBytes(cache.db_bytes || 0),
        sub: cache.fts_enabled ? "WAL 模式 · FTS5 Trigram 全文索引已就绪" : "WAL 模式",
      },
      {
        label: "永久缩略图缓存 (sm)",
        val: fmtBytes(cache.thumbs_bytes || 0),
        sub: `已缓存 ${cachedCount.toLocaleString()} 个轻量 WebP 文件`,
      },
      {
        label: "内存热缓存与退让策略",
        val: fmtBytes(ramBytes),
        sub: `上限 ${ramLimitMb} MB · ${workers} 线程并行 · 看图瞬停后台 2.5s`,
      },
    ];
    box.innerHTML = cards
      .map(
        (c) => `<div class="stat-card"><div class="stat-label">${c.label}</div><div class="stat-value mono">${c.val}</div><div class="stat-sub">${c.sub}</div></div>`
      )
      .join("");
  }

  // --- Contextual Folder Tree (ONLY in 'browse' view) ---
  async function loadTreeChildren(parentPath, force = false) {
    if (!force && state.treeChildren.has(parentPath)) return state.treeChildren.get(parentPath);
    const qs = new URLSearchParams({
      parent: parentPath,
      sort: state.treeSort || "name",
      order: state.treeOrder || "asc",
    });
    const res = await apiGet(`/api/tree?${qs.toString()}`);
    state.treeChildren.set(parentPath, res.children || []);
    return res.children || [];
  }

  async function reloadExpandedTree() {
    state.treeChildren.clear();
    await loadTreeChildren("", true);
    const expanded = Array.from(state.treeExpanded).filter(Boolean).sort((a, b) => a.length - b.length);
    for (const p of expanded) {
      try {
        await loadTreeChildren(p, true);
      } catch (_) {
        state.treeExpanded.delete(p);
      }
    }
    renderTree();
  }

  function isCurrentViewAffectedByScan(scopePath) {
    if (!scopePath) return true;
    if (state.view !== "browse") return true;
    if (!state.path) return true;
    return (
      state.path === scopePath ||
      state.path.startsWith(scopePath + "/") ||
      scopePath.startsWith(state.path + "/")
    );
  }

  async function refreshTreeScope(scopePath = "") {
    if (!scopePath) {
      await reloadExpandedTree();
      return;
    }
    const keys = new Set();
    if (state.treeChildren.has("")) keys.add("");
    const parts = scopePath.split("/").filter(Boolean);
    let acc = "";
    for (let i = 0; i < parts.length - 1; i += 1) {
      acc += "/" + parts[i];
      if (state.treeChildren.has(acc) || state.treeExpanded.has(acc)) keys.add(acc);
    }
    if (state.treeChildren.has(scopePath) || state.treeExpanded.has(scopePath)) {
      keys.add(scopePath);
    }
    const prefix = scopePath + "/";
    for (const k of state.treeChildren.keys()) {
      if (k.startsWith(prefix)) keys.add(k);
    }
    await Promise.all(
      Array.from(keys).map((k) =>
        loadTreeChildren(k, true).catch(() => {
          state.treeChildren.delete(k);
          state.treeExpanded.delete(k);
        })
      )
    );
    renderTree();
  }

  async function applyPostScanRefresh(scopePath = "") {
    const tasks = [refreshHealth(), refreshTreeScope(scopePath)];
    if (isCurrentViewAffectedByScan(scopePath)) {
      tasks.push(reloadCurrentView());
    }
    await Promise.all(tasks);
  }

  async function revealTreeToPath(targetPath, { expandTarget = false, scrollToActive = true, forceScroll = false, flash = false } = {}) {
    const libs = await loadTreeChildren("");
    if (targetPath) {
      const matchLib = libs.find((l) => targetPath === l.path || targetPath.startsWith(l.path + "/"));
      if (matchLib) {
        if (targetPath !== matchLib.path || expandTarget) {
          state.treeExpanded.add(matchLib.path);
          await loadTreeChildren(matchLib.path);
        }
        const tail = targetPath.slice(matchLib.path.length).replace(/^\/+/, "");
        let acc = matchLib.path;
        if (tail) {
          const parts = tail.split("/");
          for (let i = 0; i < parts.length; i += 1) {
            acc = `${acc}/${parts[i]}`;
            const isTarget = i === parts.length - 1;
            if (!isTarget || expandTarget) {
              state.treeExpanded.add(acc);
              await loadTreeChildren(acc);
            }
          }
        }
      }
    }
    renderTree();
    if (scrollToActive && !state.restoringUiState) {
      requestAnimationFrame(() =>
        requestAnimationFrame(() => scrollActiveTreeRowIntoView({ smooth: true, force: forceScroll, flash }))
      );
    }
  }

  function scrollTreeRowIntoView(targetPath, { smooth = true, force = false, flash = false, align = "center" } = {}) {
    const container = $("#tree-root");
    if (!container) return;
    const rows = container.querySelectorAll(".tree-row");
    let row = null;
    for (const r of rows) {
      if ((r.dataset.path ?? "") === (targetPath || "")) {
        row = r;
        break;
      }
    }
    if (!row) return;
    const cRect = container.getBoundingClientRect();
    const rRect = row.getBoundingClientRect();
    if (!cRect.height || !rRect.height) return;
    const pad = 28;
    if (force || rRect.top < cRect.top + pad || rRect.bottom > cRect.bottom - pad) {
      const targetTop = align === "top"
        ? Math.max(0, row.offsetTop - 8)
        : Math.max(0, row.offsetTop - cRect.height / 2 + rRect.height / 2);
      container.scrollTo({ top: targetTop, behavior: smooth ? "smooth" : "auto" });
      if (!smooth) {
        state.treeScrollTop = clampScroll(targetTop);
        updateTreeScrollChrome();
      } else {
        setTimeout(updateTreeScrollChrome, 320);
      }
    } else {
      updateTreeScrollChrome();
    }
    if (flash) {
      row.classList.remove("locate-flash");
      void row.offsetWidth;
      row.classList.add("locate-flash");
      setTimeout(() => row.classList.remove("locate-flash"), 1900);
    }
  }

  function scrollActiveTreeRowIntoView({ smooth = true, force = false, flash = false } = {}) {
    const active = $("#tree-root .tree-row.active");
    if (!active) return;
    scrollTreeRowIntoView(active.dataset.path ?? "", { smooth, force, flash });
  }

  function updateTreeScrollChrome() {
    const container = $("#tree-root");
    const bar = $("#tree-sticky-bar");
    const topFab = $("#btn-tree-top");
    if (!container || !bar) return;
    if (topFab) topFab.classList.toggle("hidden", container.scrollTop <= 220);

    const cRect = container.getBoundingClientRect();
    const cTop = cRect.top;
    const cBottom = cRect.bottom;
    const rows = Array.from(container.querySelectorAll(".tree-row"));
    let stickyRow = null;

    const activeEl = container.querySelector(".tree-row.active");
    if (activeEl && container.scrollTop > 8) {
      const aRect = activeEl.getBoundingClientRect();
      const activePath = activeEl.dataset.path ?? "";
      if (activePath && aRect.height > 0 && aRect.bottom > cTop + 6 && aRect.top < cBottom - 6) {
        for (const r of rows) {
          const p = r.dataset.path;
          if (!p || !state.treeExpanded.has(p)) continue;
          if (activePath.startsWith(p + "/")) {
            stickyRow = r;
          }
        }
      }
    }

    if (!stickyRow) {
      let firstVisibleIdx = -1;
      for (let i = 0; i < rows.length; i += 1) {
        const rr = rows[i].getBoundingClientRect();
        if (rr.height > 0 && rr.bottom > cTop + 6) {
          firstVisibleIdx = i;
          break;
        }
      }
      if (firstVisibleIdx >= 0) {
        const firstRow = rows[firstVisibleIdx];
        const firstPath = firstRow.dataset.path ?? "";
        const nextRow = rows[firstVisibleIdx + 1];
        const nextPath = nextRow ? (nextRow.dataset.path ?? "") : "";
        const isContextDirectParent =
          !!firstPath &&
          state.treeExpanded.has(firstPath) &&
          container.scrollTop > 8 &&
          nextPath.startsWith(firstPath + "/");
        const contextPath = isContextDirectParent ? nextPath : firstPath;
        if (contextPath) {
          for (const r of rows) {
            const p = r.dataset.path;
            if (!p || !state.treeExpanded.has(p)) continue;
            if (
              contextPath.startsWith(p + "/") &&
              ((isContextDirectParent && p === firstPath) || r.getBoundingClientRect().top < cTop - 2)
            ) {
              stickyRow = r;
            }
          }
        }
      }
    }

    if (stickyRow) {
      bar.dataset.path = stickyRow.dataset.path;
      $("#tree-sticky-name").textContent = stickyRow.dataset.name || stickyRow.dataset.path;
      bar.classList.remove("hidden");
    } else {
      bar.dataset.path = "";
      bar.classList.add("hidden");
    }
  }

  function updateWindowScrollTopFab() {
    const fab = $("#btn-scroll-top");
    if (!fab) return;
    const overlayOpen = state.lbOpen || state.readerOpen || !$("#settings-overlay").classList.contains("hidden");
    const show = !overlayOpen && getCurrentWindowScrollY() > 420;
    fab.classList.toggle("hidden", !show);
    const batchVisible = !$("#batch-bar").classList.contains("hidden");
    fab.classList.toggle("lift", batchVisible);
  }

  function renderTree({ anchorPath = null, anchorMode = null, anchorOffset = 8, flashAnchor = false } = {}) {
    const container = $("#tree-root");
    const prevTop = container.scrollTop;
    const prevLeft = container.scrollLeft;
    container.innerHTML = "";
    const filter = state.treeFilter.trim().toLowerCase();

    const rootRow = document.createElement("div");
    rootRow.className = "tree-row" + (state.view === "browse" && state.path === "" ? " active" : "");
    rootRow.dataset.path = "";
    rootRow.dataset.name = "全部图库目录";
    rootRow.innerHTML = `<span class="tree-caret leaf"></span><span class="tree-folder-ico">${icon("hard-drive", 14)}</span><span class="tree-name">全部图库目录</span>`;
    rootRow.addEventListener("click", () => openFolder(""));
    container.appendChild(rootRow);

    function appendBranch(parentPath, depth) {
      const children = state.treeChildren.get(parentPath) || [];
      for (const ch of children) {
        if (filter && !ch.name.toLowerCase().includes(filter) && !state.treeExpanded.has(ch.path)) {
          continue;
        }
        const row = document.createElement("div");
        const isOpen = state.treeExpanded.has(ch.path);
        const isActive = state.view === "browse" && state.path === ch.path;
        const hasActiveChild = !isOpen && state.view === "browse" && !!state.path && state.path.startsWith(ch.path + "/");
        row.className = "tree-row" + (isActive ? " active" : "") + (hasActiveChild ? " has-active-child" : "");
        row.dataset.path = ch.path;
        row.dataset.name = ch.name;
        row.style.paddingLeft = `${6 + depth * 12}px`;

        const caret = document.createElement("button");
        caret.type = "button";
        caret.className = "tree-caret" + (ch.direct_subdirs > 0 ? "" : " leaf") + (isOpen ? " open" : "");
        caret.innerHTML = icon("chevron-right", 13);
        caret.title = isOpen ? "收起子目录" : "展开子目录";
        caret.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          const visualOffset = row.getBoundingClientRect().top - container.getBoundingClientRect().top;
          if (state.treeExpanded.has(ch.path)) {
            state.treeExpanded.delete(ch.path);
          } else {
            state.treeExpanded.add(ch.path);
            await loadTreeChildren(ch.path);
          }
          renderTree({
            anchorPath: ch.path,
            anchorMode: "keep",
            anchorOffset: Math.max(6, visualOffset),
          });
          persistUiState();
        });

        const fico = document.createElement("span");
        fico.className = "tree-folder-ico";
        fico.innerHTML = icon(isOpen || isActive ? "folder-open" : "folder", 14);

        const nm = document.createElement("span");
        nm.className = "tree-name";
        nm.textContent = ch.name;
        nm.title = ch.path;

        const cnt = document.createElement("span");
        cnt.className = "tree-count mono";
        if (state.treeSort === "size") {
          cnt.textContent = fmtBytes(ch.total_bytes || 0);
        } else if (state.treeSort === "mtime") {
          cnt.textContent = fmtDate(ch.latest_mtime);
        } else {
          cnt.textContent = String((ch.total_images || 0) + (ch.total_videos || 0));
        }

        const scanBtn = document.createElement("button");
        scanBtn.type = "button";
        scanBtn.className = "tree-scan-btn";
        scanBtn.innerHTML = icon("refresh-cw", 12);
        scanBtn.title = `增量扫描「${ch.name}」（不排队）`;
        scanBtn.setAttribute("aria-label", `增量扫描 ${ch.name}`);
        scanBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          triggerScan(ch.path, scanBtn);
        });

        row.append(caret, fico, nm, scanBtn, cnt);
        row.addEventListener("click", async () => {
          if (state.view === "browse" && state.path === ch.path && ch.direct_subdirs > 0) {
            const visualOffset = row.getBoundingClientRect().top - container.getBoundingClientRect().top;
            if (state.treeExpanded.has(ch.path)) state.treeExpanded.delete(ch.path);
            else {
              state.treeExpanded.add(ch.path);
              await loadTreeChildren(ch.path);
            }
            renderTree({
              anchorPath: ch.path,
              anchorMode: "keep",
              anchorOffset: Math.max(6, visualOffset),
            });
            persistUiState();
          } else {
            await openFolder(ch.path, { expandTarget: ch.direct_subdirs > 0 });
          }
        });
        container.appendChild(row);

        if (isOpen && ch.direct_subdirs > 0) appendBranch(ch.path, depth + 1);
      }
    }

    appendBranch("", 0);
    if (anchorPath !== null && anchorMode) {
      let anchorRow = null;
      for (const r of container.querySelectorAll(".tree-row")) {
        if ((r.dataset.path ?? "") === anchorPath) {
          anchorRow = r;
          break;
        }
      }
      if (anchorRow) {
        const nextTop = Math.max(0, anchorRow.offsetTop - anchorOffset);
        container.scrollTop = nextTop;
        container.scrollLeft = prevLeft;
        state.treeScrollTop = clampScroll(nextTop);
        if (flashAnchor) {
          anchorRow.classList.remove("locate-flash");
          void anchorRow.offsetWidth;
          anchorRow.classList.add("locate-flash");
          setTimeout(() => anchorRow.classList.remove("locate-flash"), 1900);
        }
      } else {
        container.scrollTop = 0;
        container.scrollLeft = prevLeft;
      }
    } else {
      container.scrollTop = prevTop;
      container.scrollLeft = prevLeft;
    }
    updateTreeScrollChrome();
  }

  // --- Selection & Batch Operations ---
  function setSelectMode(on) {
    state.selectMode = !!on;
    if (!on) {
      state.selectedIds.clear();
      state.selectedDirs.clear();
      state.lastSelectedDirIdx = -1;
    }
    $("#btn-select-mode").classList.toggle("active-mode", state.selectMode);
    $("#btn-tl-select").classList.toggle("active-mode", state.selectMode);
    $("#btn-favs-select")?.classList.toggle("active-mode", state.selectMode);
    $("#btn-album-select")?.classList.toggle("active-mode", state.selectMode);
    $("#btn-smart-select")?.classList.toggle("active-mode", state.selectMode);
    updateBatchBar();
    rerenderSelectionDecorations();
  }

  function toggleSelectMedia(id) {
    if (state.selectedIds.has(id)) state.selectedIds.delete(id);
    else state.selectedIds.add(id);
    updateBatchBar();
    rerenderSelectionDecorations();
  }

  function toggleSelectDir(dirPath, shiftKey = false, idx = -1) {
    if (!dirPath) return;
    const dirs = state.subdirs || [];
    if (shiftKey && state.lastSelectedDirIdx >= 0 && idx >= 0 && idx < dirs.length) {
      const lo = Math.min(state.lastSelectedDirIdx, idx);
      const hi = Math.max(state.lastSelectedDirIdx, idx);
      const wantAdd = !state.selectedDirs.has(dirPath);
      for (let i = lo; i <= hi; i += 1) {
        const dp = dirs[i] && dirs[i].path;
        if (!dp) continue;
        if (wantAdd) state.selectedDirs.add(dp);
        else state.selectedDirs.delete(dp);
      }
      state.lastSelectedDirIdx = idx;
    } else {
      if (state.selectedDirs.has(dirPath)) state.selectedDirs.delete(dirPath);
      else state.selectedDirs.add(dirPath);
      if (idx >= 0) state.lastSelectedDirIdx = idx;
    }
    updateBatchBar();
    rerenderSelectionDecorations();
  }

  function updateBatchBar() {
    const bar = $("#batch-bar");
    const mediaCnt = state.selectedIds.size;
    const dirCnt = state.selectedDirs.size;
    const totalCnt = mediaCnt + dirCnt;
    if (!state.selectMode && totalCnt === 0) {
      bar.classList.add("hidden");
      updateWindowScrollTopFab();
      return;
    }
    const inCustomAlbum = state.view === "albums" && !!state.curAlbumId;
    bar.classList.remove("hidden");
    let countText = `已选 ${mediaCnt} 项`;
    if (dirCnt > 0 && mediaCnt > 0) countText = `已选 ${dirCnt} 个文件夹 · ${mediaCnt} 项`;
    else if (dirCnt > 0) countText = `已选 ${dirCnt} 个文件夹`;
    $("#batch-count").textContent = countText;

    const allDirsSelected = state.subdirs.length > 0 && state.subdirs.every((d) => state.selectedDirs.has(d.path));
    const allMediaSelected = state.media.length > 0 && state.media.every((m) => state.selectedIds.has(m.id));
    const hasVisibleItems = state.subdirs.length > 0 || state.media.length > 0;
    const everythingSelected =
      hasVisibleItems &&
      (state.subdirs.length === 0 || allDirsSelected) &&
      (state.media.length === 0 || allMediaSelected);
    if ($("#batch-select-all")) {
      $("#batch-select-all").textContent = everythingSelected ? "取消全选" : "全选当前";
    }

    $("#batch-add-album").disabled = totalCnt === 0;
    $("#batch-remove-album")?.classList.toggle("hidden", !inCustomAlbum);
    if ($("#batch-remove-album")) $("#batch-remove-album").disabled = mediaCnt === 0;

    const hideMediaOnly = dirCnt > 0 && mediaCnt === 0;
    $("#batch-move").classList.toggle("hidden", hideMediaOnly);
    $("#batch-copy").classList.toggle("hidden", hideMediaOnly);
    $("#batch-trash").classList.toggle("hidden", hideMediaOnly);
    $("#batch-move").disabled = mediaCnt === 0;
    $("#batch-copy").disabled = mediaCnt === 0;
    $("#batch-trash").disabled = mediaCnt === 0;
    updateWindowScrollTopFab();
  }

  function rerenderSelectionDecorations() {
    $("#dir-grid")?.classList.toggle("is-select-mode", state.selectMode);
    $$(".dir-card[data-dir-path]").forEach((card) => {
      const dp = card.dataset.dirPath;
      const sel = state.selectedDirs.has(dp);
      card.classList.toggle("selected", sel);
      const wrap = card.querySelector(".dir-cover-wrap");
      if (!wrap) return;
      let chk = wrap.querySelector(".select-check");
      if (state.selectMode) {
        if (!chk) {
          chk = document.createElement("span");
          chk.className = "select-check";
          wrap.appendChild(chk);
        }
        chk.innerHTML = sel ? icon("check", 13) : "";
      } else if (chk) {
        chk.remove();
      }
    });

    $$(".media-card").forEach((card) => {
      const mid = Number(card.dataset.mediaId);
      const sel = state.selectedIds.has(mid);
      card.classList.toggle("selected", sel);
      let chk = card.querySelector(".select-check");
      if (state.selectMode) {
        if (!chk) {
          chk = document.createElement("span");
          chk.className = "select-check";
          card.querySelector(".media-thumb-box").appendChild(chk);
        }
        chk.innerHTML = sel ? icon("check", 13) : "";
      } else if (chk) {
        chk.remove();
      }
    });
  }

  async function handleTrashMedia(mediaIds) {
    if (!mediaIds.length) return;
    showTrashConfirm(
      `确定要删除所选的 ${mediaIds.length} 项内容吗？删除后将在回收站中保留 30 天，期间可还原。`,
      async () => {
        try {
          await apiJson("/api/trash/move", "POST", { media_ids: mediaIds });
          toast(`已移入回收站 (${mediaIds.length} 项)`);
          setSelectMode(false);
          if (state.lbOpen) {
            state.media = state.media.filter((x) => !mediaIds.includes(x.id));
            if (!state.media.length) closeLightbox();
            else {
              state.lbIndex = Math.min(state.lbIndex, state.media.length - 1);
              showLightboxItem(0);
            }
          }
          await Promise.all([refreshHealth(), reloadCurrentView()]);
        } catch (e) {
          toast(e.message);
        }
      }
    );
  }

  async function handleMoveOrCopy(mode, mediaIds) {
    if (!mediaIds.length) return;
    openFolderPicker({
      title: mode === "move" ? `移动 ${mediaIds.length} 项到目标目录` : `复制 ${mediaIds.length} 项到目标目录`,
      startPath: state.path || (state.media[0] ? state.media[0].dir_path : ""),
      showWritable: false,
      onConfirm: async (targetDir) => {
        try {
          const ep = mode === "move" ? "/api/media/move" : "/api/media/copy";
          const res = await apiJson(ep, "POST", { media_ids: mediaIds, target_dir: targetDir });
          toast(mode === "move" ? `已移动 ${res.moved} 项` : `已复制 ${res.copied} 项`);
          setSelectMode(false);
          if (mode === "move" && state.lbOpen) closeLightbox();
          await Promise.all([refreshHealth(), reloadCurrentView()]);
        } catch (e) {
          toast(e.message);
        }
      },
    });
  }

  function syncCoverStyleVisibility() {
    const showCoverToggle = state.view === "browse" && state.subdirs.length > 0;
    $("#cover-style-group")?.classList.toggle("hidden", !showCoverToggle);
  }

  // --- View Switching & Chrome ---
  function updateViewChrome() {
    const isBrowse = state.view === "browse";
    const isAiSearchRes = ["ai_search", "ai_similar"].includes(state.view);
    $$(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === state.view));

    // Directory tree appears in 'browse', and Album tree appears in 'albums' directory mode
    $("#tree-rail").classList.toggle("hidden", !isBrowse);
    syncAlbumTreeVisibility();
    $("#folder-nav-bar").classList.toggle("hidden", !isBrowse);
    if (!isBrowse) {
      $("#sibling-mini-group")?.classList.add("hidden");
      if (state.view !== "albums") $("#sibling-nav-footer")?.classList.add("hidden");
      $("#dir-more-menu")?.classList.add("hidden");
      $("#btn-dir-rename")?.classList.add("hidden");
      $("#btn-dir-fav")?.classList.add("hidden");
    } else if (state.path && state.siblings) {
      renderSiblingNav();
    }
    if (state.view !== "albums") {
      $("#btn-album-rename")?.classList.add("hidden");
    }
    if (state.view !== "albums" || !state.curAlbumId) {
      state.albumSources = [];
      state.albumSourceFilter = null;
      $("#album-sources-bar")?.classList.add("hidden");
      $("#album-sources-grid-bar")?.classList.add("hidden");
    }

    $("#dir-actions").classList.toggle("hidden", state.view !== "browse");
    $("#timeline-actions").classList.toggle("hidden", state.view !== "timeline");
    $("#favorites-actions")?.classList.toggle("hidden", state.view !== "favorites");
    $("#albums-actions").classList.toggle("hidden", state.view !== "albums");
    $("#people-actions")?.classList.toggle("hidden", state.view !== "people");
    $("#map-actions")?.classList.toggle("hidden", state.view !== "map");
    $("#smart-actions")?.classList.toggle("hidden", state.view !== "smart");
    $("#dup-actions")?.classList.toggle("hidden", state.view !== "ai_duplicates");
    $("#trash-actions").classList.toggle("hidden", state.view !== "trash");
    $("#ai-results-actions").classList.toggle("hidden", !isAiSearchRes);
    if (state.view !== "people") {
      $("#btn-person-rename")?.classList.add("hidden");
    }

    const showControls = state.view === "browse" || state.view === "timeline" || state.view === "ai_search";
    $("#browse-controls").classList.toggle("hidden", !showControls);
    syncCoverStyleVisibility();
    $("#grid-size-control")?.classList.toggle("hidden", state.view === "ai_duplicates");
    $("#sort-wrap").classList.toggle("hidden", !isBrowse);

    $("#map-section")?.classList.toggle("hidden", state.view !== "map");
    $("#people-section")?.classList.toggle("hidden", state.view !== "people" || !!state.curPersonId);
    $("#timeline-section").classList.toggle("hidden", state.view !== "timeline");
    $("#trash-section").classList.toggle("hidden", state.view !== "trash");
    $("#duplicates-section").classList.toggle("hidden", state.view !== "ai_duplicates");
    $("#subtabs-bar").classList.toggle("hidden", state.view !== "recent");

    if (state.view === "timeline" || state.view === "trash" || state.view === "ai_duplicates") {
      $("#dirs-section").classList.add("hidden");
      $("#media-section").classList.add("hidden");
    } else if (state.view === "map") {
      $("#dirs-section").classList.add("hidden");
    } else if (state.view === "people") {
      $("#dirs-section").classList.add("hidden");
      if (!state.curPersonId) $("#media-section").classList.add("hidden");
    }
    updateWindowScrollTopFab();
  }

  async function switchView(view, { restoreScroll = true } = {}) {
    userNavigated = true;
    navSeq += 1;
    clearLocatedMedia();
    if (!state.restoringUiState) captureActivePositions();
    state.view = view;
    if (view !== "albums") {
      state.curAlbumId = null;
      state.curAlbum = null;
      state.albumSources = [];
      state.albumSourceFilter = null;
      invalidateAlbumCache({ clearAlbum: true });
      renderAlbumSourcesBar();
    }
    if (view !== "people") {
      state.curPersonId = null;
      state.curPerson = null;
      state.peopleMergeMode = false;
      state.peopleMergeSelected.clear();
    }
    if (view !== "smart") {
      state.smartCat = null;
    }
    setSelectMode(false);
    closeMobileNav();
    closeMobileTree();
    updateViewChrome();
    syncUrlHash();
    if (view === "browse") {
      await openFolder(state.path, { expandTarget: false, restoreScroll });
      return;
    }
    await reloadCurrentView();
    const targetY = restoreScroll && state.uiStateEnabled ? (state.viewScrolls[view] || 0) : 0;
    const targetPages = restoreScroll && state.uiStateEnabled ? (state.viewPages[view] || 1) : 1;
    await restoreWindowScroll(targetY, targetPages);
    persistUiState();
  }

  async function reloadCurrentView() {
    if (state.view === "browse") {
      await loadBrowse(state.path, true);
    } else if (state.view === "timeline") {
      await loadTimeline(true);
    } else if (state.view === "favorites") {
      await loadFavoritesView(true);
    } else if (state.view === "recent") {
      await loadRecent(true);
    } else if (state.view === "albums") {
      await loadAlbumsView(true);
    } else if (state.view === "people") {
      await loadPeopleView(true);
    } else if (state.view === "map") {
      await loadMapView(true);
    } else if (state.view === "smart") {
      await loadSmartView(true);
    } else if (state.view === "trash") {
      await loadTrash();
    } else if (state.view === "ai_search") {
      await executeAiTextSearch(state.aiSearchQuery);
    } else if (state.view === "ai_similar" && state.aiSimilarTarget) {
      await executeAiSimilarSearch(state.aiSimilarTarget);
    } else if (state.view === "ai_duplicates") {
      await loadDuplicatesView();
    }
  }

  // --- View 1: Timeline (图库) ---
  async function loadTimeline(reset = true) {
    if (reset) {
      thumbLoader.reset();
      state.page = 1;
      state.media = [];
      $("#timeline-groups").innerHTML = "";
    }
    $("#btn-clear-day").classList.toggle("hidden", !state.timelineDay && !state.timelineMonth);

    const qs = new URLSearchParams({
      media_kind: state.mediaKind,
      page: String(state.page),
      page_size: "120",
    });
    if (state.timelineDay) qs.set("day", state.timelineDay);
    else if (state.timelineMonth) qs.set("month", state.timelineMonth);

    const [data, monthsRes] = await Promise.all([
      apiGet(`/api/timeline?${qs.toString()}`),
      reset ? apiGet(`/api/timeline/months?media_kind=${encodeURIComponent(state.mediaKind)}`) : Promise.resolve(null),
    ]);

    state.media = reset ? data.media : state.media.concat(data.media);
    state.totalMedia = data.pagination.total;
    state.hasMore = data.pagination.has_more;

    let titleTxt = "图库时间轴";
    if (state.timelineDay) titleTxt = fmtDayPretty(state.timelineDay);
    else if (state.timelineMonth) titleTxt = `${state.timelineMonth} 月度图库`;
    $("#page-title").textContent = titleTxt;
    $("#page-meta").textContent = `共 ${state.totalMedia.toLocaleString()} 项 · 按拍摄 / 修改时间倒序排列`;

    if (monthsRes) {
      state.timelineMonthsList = monthsRes.months || [];
      renderTimelineScrubber();
    }
    renderTimelineGroups();
  }

  function renderTimelineScrubber() {
    const el = $("#timeline-scrubber");
    el.innerHTML = "";
    const allBtn = document.createElement("button");
    allBtn.type = "button";
    allBtn.className = "scrub-btn" + (!state.timelineMonth && !state.timelineDay ? " active" : "");
    allBtn.textContent = "全部";
    allBtn.addEventListener("click", () => {
      state.timelineDay = null;
      state.timelineMonth = null;
      syncUrlHash();
      window.scrollTo(0, 0);
      loadTimeline(true);
      persistUiState();
    });
    el.appendChild(allBtn);
    for (const m of state.timelineMonthsList.slice(0, 60)) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "scrub-btn" + (state.timelineMonth === m.month ? " active" : "");
      b.textContent = m.month;
      b.title = `${m.month} (${m.count} 项)`;
      b.addEventListener("click", () => {
        state.timelineDay = null;
        state.timelineMonth = m.month;
        window.scrollTo(0, 0);
        loadTimeline(true);
        persistUiState();
      });
      el.appendChild(b);
    }
  }

  function renderTimelineGroups() {
    const wrap = $("#timeline-groups");
    wrap.innerHTML = "";
    $("#empty-state").classList.toggle("hidden", state.media.length > 0);
    if (!state.media.length) {
      $("#empty-title").textContent = "时间轴暂无内容";
      $("#empty-desc").textContent = "可在「系统设置」中添加图库目录并扫描。";
      return;
    }

    const groups = new Map();
    state.media.forEach((m, idx) => {
      const dk = m.day_key || "未知日期";
      if (!groups.has(dk)) groups.set(dk, []);
      groups.get(dk).push({ m, idx });
    });

    const frag = document.createDocumentFragment();
    for (const [dk, entries] of groups.entries()) {
      const sec = document.createElement("div");
      const head = document.createElement("div");
      head.className = "tl-day-head";
      head.innerHTML = `<span class="tl-day-title">${fmtDayPretty(dk)}</span><span class="tl-day-count mono">${entries.length} 项</span>`;
      const grid = document.createElement("div");
      grid.className = "media-grid";
      entries.forEach(({ m, idx }, localI) => {
        grid.appendChild(buildMediaCard(m, idx, localI));
      });
      sec.append(head, grid);
      frag.appendChild(sec);
    }
    wrap.appendChild(frag);
  }

  // --- View 2: Browse (文件夹) ---
  async function openFolder(
    absPath,
    {
      expandTarget = false,
      restoreScroll = true,
      fallbackAncestors = false,
      forceScrollY = null,
      forcePages = null,
      fromLucky = false,
      flashTree = false,
      locateMediaId = null,
      fromInit = false,
    } = {}
  ) {
    if (!fromInit) userNavigated = true;
    const mySeq = ++navSeq;
    if (!fromLucky) state.luckyScope = null;
    if (!state.restoringUiState) captureActivePositions();
    let targetPath = absPath || "";
    state.view = "browse";
    state.path = targetPath;
    setSelectMode(false);
    updateViewChrome();
    closeMobileNav();
    if (isMobile()) closeMobileTree();

    let fellBack = false;
    if (fallbackAncestors) {
      const candidates = buildAncestorCandidates(targetPath);
      let loaded = false;
      for (const cand of candidates) {
        try {
          state.path = cand;
          const res = await loadBrowse(cand, true, { seq: mySeq });
          if (mySeq !== navSeq || res === null) return false;
          fellBack = cand !== targetPath;
          targetPath = cand;
          loaded = true;
          break;
        } catch (_) {}
      }
      if (!loaded) {
        state.path = "";
        targetPath = "";
        fellBack = true;
        const res = await loadBrowse("", true, { seq: mySeq });
        if (mySeq !== navSeq || res === null) return false;
      }
    } else {
      const res = await loadBrowse(targetPath, true, { locateId: locateMediaId, seq: mySeq });
      if (mySeq !== navSeq || res === null) return false;
    }

    if (mySeq !== navSeq) return false;
    syncUrlHash();
    if (locateMediaId) {
      setTimeout(() => {
        if (mySeq === navSeq) {
          revealTreeToPath(state.path, { expandTarget, forceScroll: flashTree, flash: flashTree }).catch(() => {});
        }
      }, 140);
      persistUiState();
      return true;
    }

    await revealTreeToPath(state.path, { expandTarget, forceScroll: flashTree, flash: flashTree });
    if (mySeq !== navSeq) return false;

    let targetY = 0;
    let targetPages = 1;
    if (forceScrollY !== null) {
      targetY = clampScroll(forceScrollY);
      targetPages = clampPages(forcePages || 1);
    } else if (!fellBack && restoreScroll && state.uiStateEnabled) {
      const saved = state.folderScrolls[state.path || ""];
      if (saved) {
        targetY = clampScroll(saved.y);
        targetPages = clampPages(saved.pages);
      }
    }
    await restoreWindowScroll(targetY, targetPages);
    if (mySeq !== navSeq) return false;
    persistUiState();
    return true;
  }

  async function loadBrowse(absPath, reset = true, { locateId = null, seq = null } = {}) {
    const mySeq = reset ? (seq ?? ++navSeq) : navSeq;
    if (reset) {
      thumbLoader.reset();
      state.page = 1;
      state.hasMore = false;
      state.media = [];
      state.subdirs = [];
      state.siblings = { prev: null, next: null, prev_cross_level: false, next_cross_level: false, index: 0, total: 0 };
    }
    const qs = new URLSearchParams({
      path: absPath,
      sort: state.sort,
      order: state.order,
      media_kind: state.mediaKind,
      page: String(state.page),
      page_size: "120",
    });
    if (reset && locateId) qs.set("locate_id", String(locateId));
    const data = await apiGet(`/api/browse?${qs.toString()}`);
    if (mySeq !== navSeq) return null;
    state.curDir = data.directory;
    state.siblings = data.siblings || { prev: null, next: null, prev_cross_level: false, next_cross_level: false, index: 0, total: 0 };
    if (reset) {
      state.subdirs = data.subdirs || [];
      state.media = data.media || [];
    } else {
      state.media = state.media.concat(data.media || []);
    }
    state.page = (data.pagination && data.pagination.page) || state.page;
    state.totalMedia = data.pagination.total;
    state.hasMore = data.pagination.has_more;

    renderBrowseHeader(data);
    if (reset) renderSubdirs();
    renderMediaGrid(reset);
    return data;
  }

  function renderBrowseHeader(data) {
    const crumbsEl = $("#breadcrumbs");
    crumbsEl.innerHTML = "";
    const crumbs = data.breadcrumbs || [];
    crumbs.forEach((c, idx, arr) => {
      if (idx > 0) {
        const sep = document.createElement("span");
        sep.className = "crumb-sep";
        sep.innerHTML = icon("chevron-right", 13);
        crumbsEl.appendChild(sep);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "crumb-btn" + (idx === arr.length - 1 ? " current" : "");
      btn.textContent = c.name;
      btn.addEventListener("click", () => openFolder(c.path));
      crumbsEl.appendChild(btn);
    });
    crumbsEl.scrollLeft = crumbsEl.scrollWidth;

    const d = data.directory;
    $("#btn-dir-up").disabled = !d.path;
    const fnc = [];
    if (state.siblings && state.siblings.index > 0 && state.siblings.total > 1) {
      fnc.push(`第 ${state.siblings.index}/${state.siblings.total} 册`);
    }
    if (d.direct_subdirs > 0) fnc.push(`${d.direct_subdirs} 册`);
    if (d.direct_images > 0 || d.direct_videos > 0) {
      fnc.push(`${d.direct_images} 图${d.direct_videos ? ` · ${d.direct_videos} 视频` : ""}`);
    }
    $("#folder-nav-count").textContent = fnc.join(" · ");
    renderSiblingNav();

    $("#page-title").textContent = d.path ? d.name : "全部图库目录";
    const parts = [];
    if (d.direct_subdirs > 0) parts.push(`${d.direct_subdirs} 个子画册`);
    parts.push(`${d.total_images.toLocaleString()} 张图片`);
    if (d.total_videos > 0) parts.push(`${d.total_videos.toLocaleString()} 个视频`);
    parts.push(fmtBytes(d.total_bytes));
    if (d.latest_mtime) parts.push(`更新 ${fmtDate(d.latest_mtime)}`);
    $("#page-meta").textContent = parts.join(" · ");

    const isSubdir = !!d.path;
    const isLibRoot = isSubdir && d.path === d.lib_root;
    const canModify = isSubdir && !isLibRoot && !!d.writable;
    const favBtn = $("#btn-dir-fav");
    favBtn.classList.toggle("hidden", !isSubdir);
    favBtn.classList.toggle("btn-fav-active", !!d.is_favorite);
    favBtn.title = d.is_favorite ? "已收藏（点击取消 · F）" : "收藏当前目录 (F)";
    favBtn.querySelector(".fav-ico").innerHTML = icon("heart", 15, d.is_favorite ? "icon-filled" : "");

    $("#btn-album-rename")?.classList.add("hidden");
    $("#btn-dir-rename").classList.toggle("hidden", !canModify);
    $("#dir-more-anchor")?.classList.toggle("hidden", !isSubdir);
    $("#dir-more-menu")?.classList.add("hidden");
    $("#btn-dir-ai").classList.toggle("hidden", !isSubdir);
    $("#dir-more-sep")?.classList.toggle("hidden", !canModify);
    $("#btn-dir-trash").classList.toggle("hidden", !canModify);
    $("#btn-dir-album")?.classList.toggle("hidden", !isSubdir || (d.total_images + d.total_videos) === 0);
    const scanDirBtn = $("#btn-scan-dir");
    if (scanDirBtn) {
      scanDirBtn.classList.remove("hidden");
      const lbl = $("#btn-scan-dir-lbl");
      if (lbl && !scanDirBtn.classList.contains("btn-scanning")) {
        lbl.textContent = isSubdir ? "扫描本目录" : "全库扫描";
      }
      scanDirBtn.title = isSubdir
        ? "仅增量扫描当前目录及子目录（秒级完成，无需排队）"
        : "快速增量扫描全部已接入图库（独立快车道，不排队）";
    }
    $("#btn-select-mode").classList.toggle("hidden", state.totalMedia === 0 && state.subdirs.length === 0);
    $("#btn-open-reader").classList.toggle("hidden", state.totalMedia === 0);
  }

  function formatDirBrief(d) {
    if (!d) return "";
    const parts = [];
    if (d.direct_subdirs > 0) parts.push(`${d.direct_subdirs} 册`);
    if (d.total_images > 0) parts.push(`${d.total_images.toLocaleString()} 图`);
    if (d.total_videos > 0) parts.push(`${d.total_videos.toLocaleString()} 视频`);
    if (d.total_bytes > 0) parts.push(fmtBytes(d.total_bytes));
    return parts.join(" · ") || "空目录";
  }

  function hydrateSiblingHoverCard(cardEl, dirObj, kickerText) {
    if (!cardEl) return;
    cardEl.classList.add("hidden");
    cardEl.innerHTML = "";
    if (!dirObj) return;
    const covers = dirObj.covers || [];
    if (covers.length && covers[0].thumb_sm) {
      const img = document.createElement("img");
      img.className = "sibling-hover-thumb";
      img.decoding = "async";
      img.alt = dirObj.name;
      const cached = thumbLoader.getLoadedUrl(covers[0].thumb_sm);
      if (cached) img.src = cached;
      else uiThumbLoader.observe(img, null, covers[0].thumb_sm);
      cardEl.appendChild(img);
    } else {
      const empty = document.createElement("div");
      empty.className = "sibling-hover-empty";
      empty.textContent = "无封面";
      cardEl.appendChild(empty);
    }
    const body = document.createElement("div");
    body.className = "sibling-hover-body";
    const kicker = document.createElement("div");
    kicker.className = "sibling-hover-kicker";
    kicker.textContent = kickerText;
    const title = document.createElement("div");
    title.className = "sibling-hover-title";
    title.textContent = dirObj.name;
    const meta = document.createElement("div");
    meta.className = "sibling-hover-meta mono";
    meta.textContent = formatDirBrief(dirObj);
    body.append(kicker, title, meta);
    cardEl.appendChild(body);
  }

  function buildSiblingFooterCard(dirObj, direction, isCrossLevel = false) {
    const isNext = direction === "next";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sibling-card" + (isNext ? " is-next" : "") + (dirObj ? "" : " is-disabled");
    if (!dirObj) btn.disabled = true;

    const covers = dirObj && dirObj.covers ? dirObj.covers : [];
    if (dirObj && covers.length && covers[0].thumb_sm) {
      const img = document.createElement("img");
      img.className = "sibling-card-thumb";
      img.decoding = "async";
      img.alt = dirObj.name;
      thumbLoader.observe(img, btn, covers[0].thumb_sm);
      btn.appendChild(img);
    } else {
      const empty = document.createElement("div");
      empty.className = "sibling-card-thumb-empty";
      empty.innerHTML = icon(isNext ? "chevron-right" : "chevron-left", 18);
      btn.appendChild(empty);
    }

    const body = document.createElement("div");
    body.className = "sibling-card-body";
    const kicker = document.createElement("div");
    kicker.className = "sibling-card-kicker";
    const baseLabel = isNext ? "下一目录" : "上一目录";
    const labelText = dirObj && isCrossLevel ? `${baseLabel} · 跨级` : baseLabel;
    kicker.innerHTML = isNext
      ? `<span>${labelText}</span>${icon("chevron-right", 13)}`
      : `${icon("chevron-left", 13)}<span>${labelText}</span>`;
    const title = document.createElement("div");
    title.className = "sibling-card-title";
    title.textContent = dirObj ? dirObj.name : (isNext ? "已到最后一个目录" : "已是第一个目录");
    const meta = document.createElement("div");
    meta.className = "sibling-card-meta mono";
    if (dirObj) {
      const brief = formatDirBrief(dirObj);
      const parentName = isCrossLevel && dirObj.parent_path
        ? dirObj.parent_path.split("/").filter(Boolean).pop() || ""
        : "";
      meta.textContent = parentName && parentName !== dirObj.name ? `${parentName} · ${brief}` : brief;
    } else {
      meta.textContent = "暂无更多目录";
    }
    body.append(kicker, title, meta);
    btn.appendChild(body);

    if (dirObj) {
      btn.addEventListener("click", () => openSiblingDir(dirObj));
    }
    return btn;
  }

  function renderSiblingNav() {
    const group = $("#sibling-mini-group");
    const footer = $("#sibling-nav-footer");
    if (!group || !footer) return;
    const sib = state.siblings || {
      prev: null,
      next: null,
      prev_cross_level: false,
      next_cross_level: false,
      index: 0,
      total: 0,
    };
    const show = state.view === "browse" && !!state.path && Boolean(sib.prev || sib.next || sib.total > 1);
    group.classList.toggle("hidden", !show);
    footer.classList.toggle("hidden", !show);

    const prevBtn = $("#btn-dir-prev");
    const nextBtn = $("#btn-dir-next");
    const prevHover = $("#prev-hover-card");
    const nextHover = $("#next-hover-card");
    if (!show) {
      prevHover?.classList.add("hidden");
      nextHover?.classList.add("hidden");
      footer.innerHTML = "";
      return;
    }

    prevBtn.disabled = !sib.prev;
    nextBtn.disabled = !sib.next;
    prevBtn.title = sib.prev ? `上一目录：${sib.prev.name}（快捷键 [）` : "已是第一个目录";
    nextBtn.title = sib.next ? `下一目录：${sib.next.name}（快捷键 ]）` : "已到最后一个目录";

    const posPrev = sib.prev
      ? (sib.prev_cross_level ? " · 跨级" : (sib.total > 1 && sib.index > 1 ? ` · 第 ${sib.index - 1}/${sib.total} 册` : ""))
      : "";
    const posNext = sib.next
      ? (sib.next_cross_level ? " · 跨级" : (sib.total > 1 && sib.index < sib.total ? ` · 第 ${sib.index + 1}/${sib.total} 册` : ""))
      : "";
    hydrateSiblingHoverCard(prevHover, sib.prev, `上一目录${posPrev}`);
    hydrateSiblingHoverCard(nextHover, sib.next, `下一目录${posNext}`);

    footer.innerHTML = "";
    footer.append(
      buildSiblingFooterCard(sib.prev, "prev", !!sib.prev_cross_level),
      buildSiblingFooterCard(sib.next, "next", !!sib.next_cross_level)
    );
  }

  async function openSiblingDir(targetDir, { reopenReader = false } = {}) {
    if (!targetDir || !targetDir.path) return;
    $("#prev-hover-card")?.classList.add("hidden");
    $("#next-hover-card")?.classList.add("hidden");
    await openFolder(targetDir.path, { restoreScroll: false, forceScrollY: 0, flashTree: true });
    if (reopenReader) {
      if (state.media.length) openReader(0);
      else toast(`已切换至「${targetDir.name}」，该目录暂无可连看媒体`);
    }
  }

  function buildDirCard(d, idx = 0) {
    const card = document.createElement("article");
    card.className = "dir-card" + (state.selectedDirs.has(d.path) ? " selected" : "");
    card.dataset.dirPath = d.path;
    card.dataset.dirIdx = String(idx);
    card.style.animationDelay = `${Math.min(idx, 12) * 16}ms`;

    const coverWrap = document.createElement("div");
    const covers = d.covers || [];
    const useCollage = state.coverStyle === "collage" && covers.length >= 2;
    coverWrap.className = "dir-cover-wrap" + (useCollage ? (covers.length === 2 ? " collage two-only" : " collage") : "");

    if (!covers.length) {
      const empty = document.createElement("div");
      empty.className = "dir-cover-empty";
      empty.textContent = "暂无封面";
      coverWrap.appendChild(empty);
    } else if (useCollage) {
      covers.slice(0, 3).forEach((c, i) => {
        const img = document.createElement("img");
        img.className = "dir-cover-img" + (i === 0 ? " lead" : "");
        img.decoding = "async";
        img.alt = c.name;
        thumbLoader.observe(img, coverWrap, c.thumb_sm);
        coverWrap.appendChild(img);
      });
    } else {
      const img = document.createElement("img");
      img.className = "dir-cover-img";
      img.decoding = "async";
      img.alt = d.name;
      thumbLoader.observe(img, coverWrap, covers[0].thumb_sm);
      coverWrap.appendChild(img);
    }

    if (d.total_videos > 0) {
      const vbadge = document.createElement("span");
      vbadge.className = "dir-badge-video mono";
      vbadge.textContent = `${d.total_videos}V`;
      coverWrap.appendChild(vbadge);
    }

    if (state.selectMode) {
      const chk = document.createElement("span");
      chk.className = "select-check";
      chk.innerHTML = state.selectedDirs.has(d.path) ? icon("check", 13) : "";
      coverWrap.appendChild(chk);
    }

    const acts = document.createElement("div");
    acts.className = "dir-card-actions";
    const scBtn = document.createElement("button");
    scBtn.type = "button";
    scBtn.className = "mini-float-btn";
    scBtn.innerHTML = icon("refresh-cw", 13);
    scBtn.title = "增量扫描此目录（不排队）";
    scBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      triggerScan(d.path, scBtn);
    });
    acts.appendChild(scBtn);

    if (d.writable && d.path !== d.lib_root) {
      const rn = document.createElement("button");
      rn.type = "button";
      rn.className = "mini-float-btn";
      rn.innerHTML = icon("pencil", 13);
      rn.title = "重命名文件夹";
      rn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        showPrompt("重命名文件夹", d.name, async (newName) => {
          try {
            await apiJson("/api/dir/rename", "POST", { path: d.path, new_name: newName });
            toast(`已重命名为：${newName}`);
            state.treeChildren.clear();
            await Promise.all([reloadCurrentView(), revealTreeToPath(state.path)]);
          } catch (e) {
            toast(e.message);
          }
        });
      });

      const del = document.createElement("button");
      del.type = "button";
      del.className = "mini-float-btn del";
      del.innerHTML = icon("trash-2", 13);
      del.title = "移到回收站";
      del.addEventListener("click", (ev) => {
        ev.stopPropagation();
        showTrashConfirm(`确定将文件夹「${d.name}」移到回收站吗？删除后将在回收站保留 30 天，期间可还原。`, async () => {
          try {
            await apiJson("/api/trash/move", "POST", { dir_path: d.path });
            toast(`已移入回收站：${d.name}`);
            state.treeChildren.clear();
            await Promise.all([refreshHealth(), reloadCurrentView(), revealTreeToPath(state.path)]);
          } catch (e) {
            toast(e.message);
          }
        });
      });
      acts.append(rn, del);
    }
    coverWrap.appendChild(acts);

    const favBtn = document.createElement("button");
    favBtn.type = "button";
    favBtn.className = "card-fav-btn" + (d.is_favorite ? " active" : "");
    favBtn.innerHTML = icon("heart", 14, d.is_favorite ? "icon-filled" : "");
    favBtn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const next = !d.is_favorite;
      await apiJson("/api/favorite/dir", "POST", { path: d.path, favorite: next });
      d.is_favorite = next;
      favBtn.classList.toggle("active", next);
      favBtn.innerHTML = icon("heart", 14, next ? "icon-filled" : "");
      toast(next ? `已收藏目录：${d.name}` : `已取消收藏：${d.name}`);
    });
    coverWrap.appendChild(favBtn);

    const body = document.createElement("div");
    body.className = "dir-card-body";
    const title = document.createElement("div");
    title.className = "dir-card-title";
    title.textContent = d.name;
    title.title = d.path;
    const meta = document.createElement("div");
    meta.className = "dir-card-meta mono";
    meta.innerHTML = `<span>${d.total_images}P${d.total_videos ? ` · ${d.total_videos}V` : ""}</span><span>${d.direct_subdirs > 0 ? `${d.direct_subdirs} 册` : fmtBytes(d.total_bytes)}</span>`;
    body.append(title, meta);
    card.append(coverWrap, body);
    card.addEventListener("click", (ev) => {
      if (ev.ctrlKey || ev.metaKey) {
        if (!state.selectMode) setSelectMode(true);
        toggleSelectDir(d.path, false, idx);
        return;
      }
      if (state.selectMode) {
        toggleSelectDir(d.path, ev.shiftKey, idx);
        return;
      }
      openFolder(d.path, { expandTarget: false });
    });
    return card;
  }

  function renderSubdirs() {
    const sec = $("#dirs-section");
    const grid = $("#dir-grid");
    grid.innerHTML = "";
    grid.classList.toggle("is-select-mode", state.selectMode);
    syncCoverStyleVisibility();
    if (!state.subdirs.length) {
      sec.classList.add("hidden");
      return;
    }
    sec.classList.remove("hidden");
    $("#dirs-section-title").textContent = state.view === "browse" ? (state.path ? "下级画册" : "已接入图库") : "目录画册";
    $("#dirs-section-count").textContent = `${state.subdirs.length} 项`;
    const frag = document.createDocumentFragment();
    state.subdirs.forEach((d, idx) => frag.appendChild(buildDirCard(d, idx)));
    grid.appendChild(frag);
  }

  function buildMediaCard(m, index, animIdx = index) {
    const card = document.createElement("article");
    card.className = "media-card" + (state.selectedIds.has(m.id) ? " selected" : "");
    card.dataset.mediaId = String(m.id);
    card.style.animationDelay = `${Math.min(animIdx, 12) * 14}ms`;

    const box = document.createElement("div");
    box.className = "media-thumb-box";

    const img = document.createElement("img");
    img.className = "media-thumb";
    img.decoding = "async";
    img.alt = m.name;
    thumbLoader.observe(img, box, m.thumb_sm, `${Math.round(m.mtime || 0)}:${m.size || 0}`);
    box.appendChild(img);

    if (m.kind === "video") {
      const pill = document.createElement("span");
      pill.className = "media-video-pill mono";
      const scoreBit = m.ai_score != null ? ` · ${(m.ai_score * 100).toFixed(m.ai_score >= 0.35 ? 0 : 1)}%` : "";
      pill.innerHTML = icon("play", 10, "icon-filled") + `<span>${fmtDuration(m.duration) || "VIDEO"}${scoreBit}</span>`;
      box.appendChild(pill);
      if (m.codec && m.codec !== "h264") {
        const cp = document.createElement("span");
        cp.className = "media-codec-pill mono";
        cp.textContent = m.codec.toUpperCase();
        box.appendChild(cp);
      }
      let hoverTimer = null;
      card.addEventListener("mouseenter", () => {
        if (state.selectMode || state.lbOpen) return;
        hoverTimer = setTimeout(() => {
          img.src = m.preview_url;
        }, 260);
      });
      card.addEventListener("mouseleave", () => {
        clearTimeout(hoverTimer);
        if (img.src && img.src.includes("/api/preview/")) {
          img.src = thumbLoader.getLoadedUrl(m.thumb_sm) || m.thumb_sm;
        }
      });
    } else if (m.ai_score !== undefined && m.ai_score !== null) {
      const sp = document.createElement("span");
      sp.className = "ai-score-pill mono";
      sp.textContent = m.ai_score >= 0.35 ? `相似 ${Math.round(m.ai_score * 100)}%` : `匹配 ${(m.ai_score * 100).toFixed(1)}%`;
      box.appendChild(sp);
    }

    if (state.selectMode) {
      const chk = document.createElement("span");
      chk.className = "select-check";
      chk.innerHTML = state.selectedIds.has(m.id) ? icon("check", 13) : "";
      box.appendChild(chk);
    }

    const favBtn = document.createElement("button");
    favBtn.type = "button";
    favBtn.className = "card-fav-btn" + (m.is_favorite ? " active" : "");
    favBtn.innerHTML = icon("heart", 14, m.is_favorite ? "icon-filled" : "");
    favBtn.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      const next = !m.is_favorite;
      await apiJson("/api/favorite/media", "POST", { id: m.id, favorite: next });
      m.is_favorite = next;
      favBtn.classList.toggle("active", next);
      favBtn.innerHTML = icon("heart", 14, next ? "icon-filled" : "");
    });
    box.appendChild(favBtn);

    if (state.view === "browse" && state.path) {
      const coverBtn = document.createElement("button");
      coverBtn.type = "button";
      coverBtn.className = "media-cover-btn";
      coverBtn.textContent = "设为封面";
      coverBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        await apiJson("/api/dir/cover", "POST", { path: state.path, media_id: m.id });
        toast(`已设为当前目录封面：${m.name}`);
      });
      box.appendChild(coverBtn);
    }

    if (m.kind === "image" && m.is_live && m.live_video_url && !state.selectMode) {
      const livePill = document.createElement("span");
      livePill.className = "media-live-pill mono";
      livePill.innerHTML = icon("live-photo", 11) + "<span>LIVE</span>";
      box.appendChild(livePill);

      let liveTimer = null;
      let liveVid = null;
      const stopCardLive = () => {
        clearTimeout(liveTimer);
        liveTimer = null;
        livePill.classList.remove("is-playing");
        if (liveVid) {
          try { liveVid.pause(); } catch (_) {}
          liveVid.removeAttribute("src");
          liveVid.remove();
          liveVid = null;
        }
      };
      card.addEventListener("mouseenter", () => {
        if (state.selectMode || state.lbOpen) return;
        liveTimer = setTimeout(() => {
          if (state.selectMode || state.lbOpen || !card.isConnected) return;
          liveVid = document.createElement("video");
          liveVid.className = "media-live-hover-vid";
          liveVid.muted = true;
          liveVid.loop = true;
          liveVid.playsInline = true;
          liveVid.preload = "auto";
          let fallbackDone = false;
          liveVid.addEventListener("playing", () => {
            if (liveVid) liveVid.classList.add("playing");
            livePill.classList.add("is-playing");
          });
          liveVid.addEventListener("error", () => {
            if (!liveVid || fallbackDone || !m.live_transcode_url) return;
            fallbackDone = true;
            liveVid.src = m.live_transcode_url;
            liveVid.play().catch(() => {});
          });
          liveVid.src = m.live_video_url;
          box.appendChild(liveVid);
          liveVid.play().catch(() => {});
        }, 320);
      });
      card.addEventListener("mouseleave", stopCardLive);
    }

    const cap = document.createElement("div");
    cap.className = "media-caption mono";
    cap.textContent = m.name;
    cap.title = m.name;
    card.append(box, cap);

    card.addEventListener("click", () => {
      clearLocatedMedia();
      if (state.selectMode) toggleSelectMedia(m.id);
      else openLightbox(index);
    });
    return card;
  }

  function renderMediaGrid(reset) {
    const sec = $("#media-section");
    const grid = $("#media-grid");
    if (reset) grid.innerHTML = "";

    if (!state.media.length) {
      sec.classList.add("hidden");
      const showEmpty = state.subdirs.length === 0;
      $("#empty-state").classList.toggle("hidden", !showEmpty);
      if (showEmpty) {
        if (state.view === "albums" && state.curAlbumId) {
          $("#empty-title").textContent = state.albumSourceFilter ? "该来源目录下暂无作品" : "这个相册还是空的";
          $("#empty-desc").textContent = state.albumSourceFilter
            ? "当前筛选来源下暂无媒体文件，可切换其他来源或点击「全部」查看整本相册。"
            : "相册是虚拟精选集（不复制文件、不占空间）。可点右上角「导入文件夹」整套加入，或在「文件夹 / 图库」页点「多选 → 加入相册」、看大图时点右上角「添加到相册」图标逐张收集。";
        } else if (state.view === "favorites") {
          $("#empty-title").textContent = "还没有收藏的目录或作品";
          $("#empty-desc").textContent = "在浏览文件夹或全屏看图时点击星标 / 爱心按钮即可加入收藏。";
        } else {
          $("#empty-title").textContent = "当前目录暂无内容";
          $("#empty-desc").textContent = "若刚新接入文件或目录，可点右上角「全库扫描」或在「系统设置」中添加目录。";
        }
      }
      return;
    }

    $("#empty-state").classList.add("hidden");
    sec.classList.remove("hidden");
    $("#media-section-title").textContent = state.curAlbumId
      ? "相册内作品"
      : state.smartCat
      ? `智能分类 · ${state.smartCat}`
      : state.view === "ai_search"
      ? `以文搜图结果 (${state.aiSearchQuery})`
      : state.view === "ai_similar"
      ? "相似画面检索结果"
      : "作品列表";
    $("#media-section-count").textContent = `${state.media.length} / ${state.totalMedia}`;

    const startIdx = reset ? 0 : grid.children.length;
    const frag = document.createDocumentFragment();
    for (let i = startIdx; i < state.media.length; i += 1) {
      frag.appendChild(buildMediaCard(state.media[i], i, i - startIdx));
    }
    grid.appendChild(frag);
  }

  // --- View 3: Recent (最近添加) ---
  async function loadRecent(reset = true) {
    if (reset) thumbLoader.reset();
    const bar = $("#subtabs-bar");
    bar.innerHTML = `<div class="seg-group">
      <button class="seg-btn ${state.recentSub === "dirs" ? "active" : ""}" data-rsub="dirs" type="button">最新目录</button>
      <button class="seg-btn ${state.recentSub === "files" ? "active" : ""}" data-rsub="files" type="button">最新文件</button>
    </div>`;
    bar.querySelectorAll("[data-rsub]").forEach((b) => {
      b.addEventListener("click", () => {
        state.recentSub = b.dataset.rsub;
        window.scrollTo(0, 0);
        loadRecent(true);
        persistUiState();
      });
    });

    $("#page-title").textContent = "最近添加";
    if (state.recentSub === "dirs") {
      $("#page-meta").textContent = "按目录最新媒体修改时间倒序排列";
      const off = reset ? 0 : state.subdirs.length;
      const res = await apiGet(`/api/discover?mode=recent&limit=36&offset=${off}`);
      state.subdirs = reset ? res.dirs : state.subdirs.concat(res.dirs);
      state.media = [];
      state.hasMore = !!res.has_more;
      renderSubdirs();
      renderMediaGrid(true);
    } else {
      $("#page-meta").textContent = "按全库文件最新修改时间倒序排列";
      if (reset) state.page = 1;
      const res = await apiGet(`/api/timeline?media_kind=all&page=${state.page}&page_size=120`);
      state.subdirs = [];
      state.media = reset ? res.media : state.media.concat(res.media);
      state.totalMedia = res.pagination.total;
      state.hasMore = res.pagination.has_more;
      renderSubdirs();
      renderMediaGrid(reset);
    }
  }

  // --- View 4: Favorites (收藏) ---
  async function loadFavoritesView(reset = true) {
    if (reset) thumbLoader.reset();
    const res = await apiGet("/api/discover?mode=favorites");
    state.subdirs = res.dirs || [];
    state.media = res.media || [];
    state.totalMedia = state.media.length;
    state.hasMore = false;
    $("#page-title").textContent = "我的收藏";
    $("#page-meta").textContent = `${state.subdirs.length} 个收藏目录 · ${state.media.length} 个收藏作品`;
    $("#btn-favs-select")?.classList.toggle("hidden", state.totalMedia === 0);
    renderSubdirs();
    renderMediaGrid(true);
  }

  // --- View 5: Custom Albums (相册) ---
  let albumLoadSeq = 0;

  function _albumSourceKey(s) {
    return `${s.kind || "derived"}:${s.source_id ?? ""}:${s.dir_path || ""}:${s.recursive ? 1 : 0}`;
  }

  function _parentOfPath(p) {
    const clean = (p || "").replace(/\/+$/, "");
    const idx = clean.lastIndexOf("/");
    return idx > 0 ? clean.slice(0, idx) : "";
  }

  function _sourceDisplayName(s, allSources) {
    const base = s.name || s.dir_path;
    const dupCount = (allSources || []).filter((x) => (x.name || x.dir_path) === base).length;
    if (dupCount > 1) {
      const par = _parentOfPath(s.dir_path);
      const parName = par ? par.split("/").pop() : "";
      if (parName) return `${parName} / ${base}`;
    }
    return base;
  }

  function _isAlbumSourceFilterActive(src) {
    const f = state.albumSourceFilter;
    if (!f || !src) return false;
    return f.dirPath === src.dir_path && Boolean(f.recursive) === Boolean(src.recursive);
  }

  function _albumSourceFilterKey(filter = state.albumSourceFilter) {
    if (!filter || !filter.dirPath) return "";
    return `${filter.dirPath}:${filter.recursive ? 1 : 0}`;
  }

  function setAlbumViewMode(mode) {
    const next = pickEnum(mode, UI_ALBUM_VIEW_MODES, "photos");
    state.albumViewMode = next;
    try { localStorage.setItem("folio_album_view_mode", next); } catch (_) {}
    persistUiState();
  }

  function invalidateAlbumCache({ clearAlbum = false } = {}) {
    if (clearAlbum) state.albumCache.albumId = null;
    state.albumCache.sourcesLoaded = false;
    state.albumCache.allPhotos = null;
    state.albumCache.bySource.clear();
  }

  function _getSortedAlbumSources(sources = state.albumSources, sortMode = state.albumSourceGridState.sort || "name") {
    return [...(sources || [])].sort((a, b) => {
      if (sortMode === "count") return (b.album_count || 0) - (a.album_count || 0);
      return (a.name || "").localeCompare(b.name || "", "zh-CN", { numeric: true });
    });
  }

  function _shouldShowAlbumTree() {
    return state.view === "albums" && !!state.curAlbumId && state.albumViewMode === "sources" && state.albumSources.length > 0;
  }

  function syncAlbumTreeVisibility() {
    const isBrowse = state.view === "browse";
    const showAlbumTree = _shouldShowAlbumTree();
    $("#album-tree-rail")?.classList.toggle("hidden", !showAlbumTree);
    $("#btn-toggle-tree")?.classList.toggle("hidden", !isBrowse && !showAlbumTree);
  }

  function selectAlbumSource(src) {
    if (!src || !state.curAlbumId) return;
    if (state.albumViewMode === "sources" && !state.albumSourceFilter) {
      state.albumCache.sourcesScrollY = window.scrollY || 0;
    }
    state.albumSourceFilter = {
      dirPath: src.dir_path,
      recursive: Boolean(src.recursive),
      name: _sourceDisplayName(src, state.albumSources),
    };
    window.scrollTo(0, 0);
    loadAlbumsView(true);
  }

  function exitAlbumSourceFilter() {
    if (!state.albumSourceFilter) return false;
    state.albumSourceFilter = null;
    loadAlbumsView(true);
    return true;
  }

  function _getAlbumSourceNeighbors() {
    if (state.view !== "albums" || !state.curAlbumId || !state.albumSourceFilter || state.albumSources.length <= 1) {
      return { prev: null, next: null, index: -1, total: 0 };
    }
    const sorted = _getSortedAlbumSources();
    const idx = sorted.findIndex((s) => _isAlbumSourceFilterActive(s));
    if (idx < 0) return { prev: null, next: null, index: -1, total: sorted.length };
    return {
      prev: idx > 0 ? sorted[idx - 1] : null,
      next: idx + 1 < sorted.length ? sorted[idx + 1] : null,
      index: idx,
      total: sorted.length,
    };
  }

  function _buildAlbumSourceSiblingCard(src, direction, total) {
    const isNext = direction === "next";
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sibling-card" + (isNext ? " is-next" : "") + (src ? "" : " is-disabled");
    if (!src) btn.disabled = true;

    if (src && src.cover_thumb) {
      const img = document.createElement("img");
      img.className = "sibling-card-thumb";
      img.decoding = "async";
      img.alt = src.name || "";
      thumbLoader.observe(img, btn, src.cover_thumb);
      btn.appendChild(img);
    } else {
      const empty = document.createElement("div");
      empty.className = "sibling-card-thumb-empty";
      empty.innerHTML = icon(isNext ? "chevron-right" : "chevron-left", 18);
      btn.appendChild(empty);
    }

    const body = document.createElement("div");
    body.className = "sibling-card-body";
    const kicker = document.createElement("div");
    kicker.className = "sibling-card-kicker";
    kicker.innerHTML = isNext
      ? `<span>下一目录</span>${icon("chevron-right", 13)}`
      : `${icon("chevron-left", 13)}<span>上一目录</span>`;
    const title = document.createElement("div");
    title.className = "sibling-card-title";
    title.textContent = src ? _sourceDisplayName(src, state.albumSources) : (isNext ? "已到最后一个来源" : "已是第一个来源");
    const meta = document.createElement("div");
    meta.className = "sibling-card-meta mono";
    if (src) {
      meta.textContent = src.dir_total && src.dir_total !== src.album_count
        ? `${src.album_count} / ${src.dir_total} 项`
        : `${src.album_count} 项`;
    } else {
      meta.textContent = total > 0 ? `共 ${total} 个来源` : "暂无更多目录";
    }
    body.append(kicker, title, meta);
    btn.appendChild(body);
    if (src) btn.addEventListener("click", () => selectAlbumSource(src));
    return btn;
  }

  function renderAlbumSiblingFooter() {
    if (state.view !== "albums") return;
    const footer = $("#sibling-nav-footer");
    if (!footer) return;
    const nb = _getAlbumSourceNeighbors();
    const show = state.view === "albums" && !!state.curAlbumId && !!state.albumSourceFilter && nb.total > 1;
    footer.classList.toggle("hidden", !show);
    if (!show) {
      footer.innerHTML = "";
      return;
    }
    footer.innerHTML = "";
    footer.append(
      _buildAlbumSourceSiblingCard(nb.prev, "prev", nb.total),
      _buildAlbumSourceSiblingCard(nb.next, "next", nb.total)
    );
  }

  function renderAlbumTree() {
    const rail = $("#album-tree-rail");
    const container = $("#album-tree-root");
    if (!rail || !container) return;
    if (!_shouldShowAlbumTree()) {
      container.innerHTML = "";
      return;
    }
    const cntEl = $("#album-tree-count");
    if (cntEl) cntEl.textContent = `${state.albumSources.length} 册`;

    const prevTop = container.scrollTop;
    const prevLeft = container.scrollLeft;
    container.innerHTML = "";

    const kw = (state.albumTreeFilter || "").trim().toLowerCase();
    const sorted = _getSortedAlbumSources(state.albumSources, state.albumSourceGridState.sort || "name");
    const filtered = sorted.filter((s) => {
      if (!kw) return true;
      return (
        (s.name || "").toLowerCase().includes(kw) ||
        (s.dir_path || "").toLowerCase().includes(kw)
      );
    });

    const rootRow = document.createElement("div");
    rootRow.className = "tree-row album-tree-root-row" + (!state.albumSourceFilter ? " active" : "");
    const allTotal = state.curAlbum ? state.curAlbum.item_count : state.albumSources.reduce((acc, s) => acc + (s.album_count || 0), 0);
    rootRow.innerHTML = `<span class="tree-caret leaf"></span><span class="tree-folder-ico">${icon("layers", 14)}</span><span class="tree-name">全部目录</span><span class="tree-count mono">${allTotal}</span>`;
    rootRow.addEventListener("click", () => {
      exitAlbumSourceFilter();
      closeMobileTree();
    });
    container.appendChild(rootRow);

    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "ai-card-sub";
      empty.style.padding = "12px 14px";
      empty.textContent = "没有匹配的来源目录";
      container.appendChild(empty);
      return;
    }

    for (const s of filtered) {
      const active = _isAlbumSourceFilterActive(s);
      const row = document.createElement("div");
      row.className = "tree-row" + (active ? " active" : "");
      row.style.paddingLeft = "14px";
      row.title = s.dir_path;

      const fico = document.createElement("span");
      fico.className = "tree-folder-ico";
      fico.innerHTML = icon(active ? "folder-open" : "folder", 14);
      const nm = document.createElement("span");
      nm.className = "tree-name";
      nm.textContent = _sourceDisplayName(s, state.albumSources);
      const cnt = document.createElement("span");
      cnt.className = "tree-count mono";
      cnt.textContent = s.new_available > 0 ? `${s.album_count} +${s.new_available}` : String(s.album_count);

      row.append(fico, nm, cnt);
      row.addEventListener("click", () => {
        selectAlbumSource(s);
        closeMobileTree();
      });
      container.appendChild(row);
    }

    container.scrollTop = prevTop;
    container.scrollLeft = prevLeft;
    const activeRow = container.querySelector(".tree-row.active");
    if (activeRow) activeRow.scrollIntoView({ block: "nearest", inline: "nearest" });
  }

  function renderAlbumSourcesBar() {
    const bar = $("#album-sources-bar");
    const gridBar = $("#album-sources-grid-bar");
    if (!bar) return;
    if (state.view !== "albums" || !state.curAlbumId || !state.albumSources.length) {
      bar.classList.add("hidden");
      bar.innerHTML = "";
      gridBar?.classList.add("hidden");
      return;
    }
    bar.classList.remove("hidden");
    bar.innerHTML = "";

    const leftWrap = document.createElement("div");
    leftWrap.className = "album-sources-bar-left";

    const viewSwitch = document.createElement("div");
    viewSwitch.className = "album-view-switch";
    const mkSwBtn = (mode, label) => {
      const b = document.createElement("button");
      b.type = "button";
      const isAct = state.albumViewMode === mode;
      b.className = `album-view-sw-btn ${isAct ? "active" : ""}`;
      b.textContent = label;
      b.addEventListener("click", () => {
        if (state.albumViewMode === mode && !state.albumSourceFilter) return;
        state.albumSourceFilter = null;
        setAlbumViewMode(mode);
        loadAlbumsView(true);
      });
      return b;
    };
    viewSwitch.append(mkSwBtn("photos", "照片"), mkSwBtn("sources", `按目录 (${state.albumSources.length})`));
    leftWrap.appendChild(viewSwitch);

    if (state.albumSourceFilter) {
      const upBtn = document.createElement("button");
      upBtn.type = "button";
      upBtn.className = "btn btn-xs album-back-level-btn";
      upBtn.title = "返回上一级 (Esc / Backspace)";
      upBtn.innerHTML = `${icon("corner-left-up", 13)}<span>${state.albumViewMode === "sources" ? "返回目录" : "返回全部"}</span>`;
      upBtn.addEventListener("click", () => exitAlbumSourceFilter());

      const curLbl = document.createElement("span");
      curLbl.className = "album-cur-source-label";
      curLbl.textContent = state.albumSourceFilter.name || "";
      curLbl.title = state.albumSourceFilter.dirPath || "";
      leftWrap.append(upBtn, curLbl);
    }

    bar.appendChild(leftWrap);
  }

  function renderAlbumSourcesGrid() {
    const sec = $("#dirs-section");
    const grid = $("#dir-grid");
    const gridBar = $("#album-sources-grid-bar");
    if (!sec || !grid) return;

    if (gridBar) {
      gridBar.classList.remove("hidden");
      if ($("#album-sources-grid-search")) $("#album-sources-grid-search").value = state.albumSourceGridState.query || "";
      if ($("#album-sources-grid-sort")) $("#album-sources-grid-sort").value = state.albumSourceGridState.sort || "name";
    }

    grid.innerHTML = "";
    grid.classList.remove("is-select-mode");
    const kw = (state.albumSourceGridState.query || "").trim().toLowerCase();
    const sortMode = state.albumSourceGridState.sort || "name";

    const sortedAll = _getSortedAlbumSources(state.albumSources, sortMode);
    const items = sortedAll.filter((s) => {
      if (!kw) return true;
      return (s.name || "").toLowerCase().includes(kw) || (s.dir_path || "").toLowerCase().includes(kw);
    });

    if (!items.length) {
      sec.classList.add("hidden");
      $("#empty-state").classList.remove("hidden");
      $("#empty-title").textContent = kw ? "未找到匹配的来源目录" : "暂无来源目录";
      $("#empty-desc").textContent = kw ? "尝试更换搜索关键词" : "点击顶部「导入文件夹」可连续勾选多个目录加入本相册。";
      return;
    }

    $("#empty-state").classList.add("hidden");
    sec.classList.remove("hidden");
    $("#dirs-section-title").textContent = "相册来源目录";
    $("#dirs-section-count").textContent = `${items.length} 个`;

    const buildSourceCard = (s, idx) => {
      const card = document.createElement("article");
      card.className = "dir-card album-source-card";
      card.style.animationDelay = `${Math.min(idx, 12) * 14}ms`;

      const cov = document.createElement("div");
      cov.className = "dir-cover-wrap";
      if (s.cover_thumb) {
        const img = document.createElement("img");
        img.className = "dir-cover-img";
        img.decoding = "async";
        img.alt = s.name || "";
        thumbLoader.observe(img, cov, s.cover_thumb);
        cov.appendChild(img);
      } else {
        cov.innerHTML = `<div class="dir-cover-empty">暂无封面</div>`;
      }

      if (s.new_available > 0) {
        const badge = document.createElement("span");
        badge.className = "dir-badge-video mono";
        badge.textContent = `+${s.new_available}`;
        badge.title = s.kind === "linked" ? `原目录新增 ${s.new_available} 项` : `原目录另有 ${s.new_available} 项`;
        cov.appendChild(badge);
      }

      const acts = document.createElement("div");
      acts.className = "dir-card-actions";
      if (s.exists && (s.kind === "derived" || s.new_available > 0)) {
        const sy = document.createElement("button");
        sy.type = "button";
        sy.className = "mini-float-btn";
        sy.innerHTML = icon("refresh-cw", 13);
        sy.title = s.kind === "linked" ? "同步新增" : "关联同步";
        sy.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          const payload = s.source_id != null ? { source_id: s.source_id } : { dir_path: s.dir_path, recursive: false };
          const r = await apiJson(`/api/albums/${state.curAlbumId}/sources/sync`, "POST", payload);
          invalidateAlbumCache();
          toast(r.added > 0 ? `已补充导入 ${r.added} 项` : "已同步（暂无新增）");
          await loadAlbumsView(true, { forceRefresh: true });
        });
        acts.appendChild(sy);
      }
      const rm = document.createElement("button");
      rm.type = "button";
      rm.className = "mini-float-btn del";
      rm.innerHTML = icon("trash-2", 13);
      rm.title = "从相册移出该来源（不删原文件）";
      rm.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const disp = _sourceDisplayName(s, state.albumSources);
        showTrashConfirm(
          `确定将来源「${disp}」及其中 ${s.album_count} 项移出相册吗？硬盘原文件不会被删除。`,
          async () => {
            const payload = s.source_id != null
              ? { source_id: s.source_id, remove_media: true }
              : { dir_path: s.dir_path, recursive: false, remove_media: true };
            await apiJson(`/api/albums/${state.curAlbumId}/sources`, "DELETE", payload);
            invalidateAlbumCache();
            toast(`已移出来源「${disp}」`);
            await loadAlbumsView(true, { forceRefresh: true });
          },
          { title: "移除相册来源", okLabel: "移出相册" }
        );
      });
      acts.appendChild(rm);
      cov.appendChild(acts);

      const body = document.createElement("div");
      body.className = "dir-card-body";
      const tt = document.createElement("div");
      tt.className = "dir-card-title";
      tt.textContent = _sourceDisplayName(s, state.albumSources);
      tt.title = s.dir_path;
      const mt = document.createElement("div");
      mt.className = "dir-card-meta mono";
      const cntTxt = s.dir_total && s.dir_total !== s.album_count ? `${s.album_count} / ${s.dir_total} 项` : `${s.album_count} 项`;
      mt.innerHTML = `<span>${cntTxt}</span><span>${s.kind === "linked" ? "已关联" : "零散来源"}</span>`;
      body.append(tt, mt);

      card.append(cov, body);
      card.addEventListener("click", () => selectAlbumSource(s));
      return card;
    };

    const frag = document.createDocumentFragment();
    items.forEach((s, idx) => frag.appendChild(buildSourceCard(s, idx)));
    grid.appendChild(frag);
  }

  function _getFilteredModalSources() {
    const ms = state.albumSourceModalState;
    const kw = (ms.query || "").trim().toLowerCase();
    const tab = ms.tab || "all";
    const sortMode = ms.sort || "grouped";

    let list = state.albumSources.filter((s) => {
      if (tab === "new" && !(s.new_available > 0)) return false;
      if (tab === "linked" && s.kind !== "linked") return false;
      if (tab === "derived" && s.kind === "linked") return false;
      if (tab === "missing" && s.exists) return false;
      if (kw) {
        const hay = `${s.name || ""} ${s.dir_path || ""}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });

    list = [...list].sort((a, b) => {
      if (sortMode === "count") return (b.album_count || 0) - (a.album_count || 0);
      if (sortMode === "recent") return (b.added_at || 0) - (a.added_at || 0);
      if (sortMode === "grouped") {
        const pa = _parentOfPath(a.dir_path);
        const pb = _parentOfPath(b.dir_path);
        if (pa !== pb) return pa.localeCompare(pb, "zh-CN");
      }
      return (a.name || "").localeCompare(b.name || "", "zh-CN");
    });
    return list;
  }

  function _updateAlbumSourcesBatchBar(filteredSources) {
    const bar = $("#album-sources-batch-bar");
    if (!bar) return;
    const validKeys = new Set(state.albumSources.map(_albumSourceKey));
    for (const k of Array.from(state.albumSourceModalState.selectedKeys)) {
      if (!validKeys.has(k)) state.albumSourceModalState.selectedKeys.delete(k);
    }
    const selCnt = state.albumSourceModalState.selectedKeys.size;
    bar.classList.toggle("hidden", selCnt === 0);
    if ($("#album-sources-sel-cnt")) $("#album-sources-sel-cnt").textContent = `已选 ${selCnt} 个来源`;
    const allSel = filteredSources.length > 0 && filteredSources.every((s) => state.albumSourceModalState.selectedKeys.has(_albumSourceKey(s)));
    if ($("#btn-album-sources-sel-all")) {
      $("#btn-album-sources-sel-all").textContent = allSel ? "取消全选" : `全选筛选 (${filteredSources.length})`;
    }
  }

  function renderAlbumSourcesModal() {
    const list = $("#album-sources-list");
    if (!list) return;
    const albName = (state.curAlbum && state.curAlbum.name) || "当前相册";
    const titleEl = $("#album-sources-modal-title");
    if (titleEl) titleEl.textContent = `来源管理 · ${albName}`;

    const linked = state.albumSources.filter((s) => s.kind === "linked");
    const syncAllBtn = $("#btn-album-sources-sync-all");
    if (syncAllBtn) {
      const totalNew = linked.reduce((acc, s) => acc + (s.new_available || 0), 0);
      syncAllBtn.classList.toggle("hidden", !linked.length);
      syncAllBtn.innerHTML = totalNew > 0
        ? `${icon("refresh-cw", 13)}<span>全部同步 (+${totalNew})</span>`
        : `${icon("refresh-cw", 13)}<span>全部同步</span>`;
    }

    const summaryEl = $("#album-sources-summary");
    if (summaryEl) {
      summaryEl.textContent = state.albumSources.length
        ? `共 ${state.albumSources.length} 个来源（移除仅移出相册，不删原文件）`
        : "当前相册还没有任何来源目录，可点击「导入文件夹」连续勾选添加。";
    }

    const ms = state.albumSourceModalState;
    if ($("#album-sources-search")) $("#album-sources-search").value = ms.query || "";
    if ($("#album-sources-sort")) $("#album-sources-sort").value = ms.sort || "grouped";

    const counts = {
      all: state.albumSources.length,
      new: state.albumSources.filter((s) => s.new_available > 0).length,
      linked: linked.length,
      derived: state.albumSources.filter((s) => s.kind !== "linked").length,
      missing: state.albumSources.filter((s) => !s.exists).length,
    };
    const labels = { all: "全部", new: "有新增", linked: "已关联", derived: "零散", missing: "失效" };
    $$("#album-sources-filter-tabs .album-src-tab").forEach((btn) => {
      const t = btn.dataset.srctab;
      btn.classList.toggle("active", t === ms.tab);
      btn.textContent = counts[t] > 0 || t === "all" ? `${labels[t]} ${counts[t]}` : labels[t];
    });

    const filtered = _getFilteredModalSources();
    _updateAlbumSourcesBatchBar(filtered);

    list.innerHTML = "";
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "album-pick-empty";
      empty.textContent = state.albumSources.length ? "没有符合当前筛选条件的来源目录" : "暂无来源目录";
      list.appendChild(empty);
      return;
    }

    const buildRow = (s) => {
      const skey = _albumSourceKey(s);
      const isChecked = ms.selectedKeys.has(skey);
      const row = document.createElement("div");
      row.className = `album-source-row ${_isAlbumSourceFilterActive(s) ? "is-active" : ""} ${isChecked ? "is-checked" : ""}`;

      const chk = document.createElement("input");
      chk.type = "checkbox";
      chk.className = "album-source-row-chk";
      chk.checked = isChecked;
      chk.title = "勾选以批量移出相册";
      chk.addEventListener("change", () => {
        if (chk.checked) ms.selectedKeys.add(skey);
        else ms.selectedKeys.delete(skey);
        row.classList.toggle("is-checked", chk.checked);
        _updateAlbumSourcesBatchBar(filtered);
      });
      row.appendChild(chk);

      if (s.cover_thumb) {
        const img = document.createElement("img");
        img.className = "album-source-thumb";
        img.decoding = "async";
        img.alt = s.name || "";
        uiThumbLoader.observe(img, null, s.cover_thumb);
        row.appendChild(img);
      } else {
        const emp = document.createElement("div");
        emp.className = "album-source-thumb-empty";
        emp.innerHTML = icon("folder", 18);
        row.appendChild(emp);
      }

      const info = document.createElement("div");
      info.className = "album-source-info";

      const titleRow = document.createElement("div");
      titleRow.className = "album-source-title-row";
      const nm = document.createElement("span");
      nm.className = "album-source-title";
      nm.textContent = _sourceDisplayName(s, state.albumSources);
      nm.title = s.dir_path;
      titleRow.appendChild(nm);

      const scopeBadge = document.createElement("span");
      scopeBadge.className = "album-source-badge";
      scopeBadge.textContent = s.kind === "linked"
        ? (s.recursive ? "含子目录" : "仅当前层")
        : (s.dir_total > s.album_count ? "部分收录" : "零散来源");
      titleRow.appendChild(scopeBadge);

      if (s.new_available > 0) {
        const syncBadge = document.createElement("span");
        syncBadge.className = "album-source-badge is-sync mono";
        syncBadge.textContent = s.kind === "linked" ? `+${s.new_available} 新增` : `目录另有 ${s.new_available} 项`;
        titleRow.appendChild(syncBadge);
      }
      if (!s.exists) {
        const warnBadge = document.createElement("span");
        warnBadge.className = "album-source-badge is-warn";
        warnBadge.textContent = "原目录不存在";
        titleRow.appendChild(warnBadge);
      }

      const pathEl = document.createElement("div");
      pathEl.className = "album-source-path mono";
      pathEl.textContent = s.dir_path;
      pathEl.title = s.dir_path;

      const metaEl = document.createElement("div");
      metaEl.className = "album-source-meta mono";
      metaEl.textContent = `本相册 ${s.album_count} 项 · 原目录 ${s.dir_total} 项`;

      info.append(titleRow, pathEl, metaEl);

      const acts = document.createElement("div");
      acts.className = "album-source-acts";

      const filterBtn = document.createElement("button");
      filterBtn.type = "button";
      filterBtn.className = `btn btn-xs ${_isAlbumSourceFilterActive(s) ? "btn-primary" : ""}`;
      filterBtn.textContent = _isAlbumSourceFilterActive(s) ? "取消筛选" : "筛选";
      filterBtn.addEventListener("click", () => {
        closeModal("modal-album-sources");
        if (_isAlbumSourceFilterActive(s)) {
          exitAlbumSourceFilter();
        } else {
          selectAlbumSource(s);
        }
      });
      acts.appendChild(filterBtn);

      if (s.exists && (s.kind === "derived" || s.new_available > 0)) {
        const syncBtn = document.createElement("button");
        syncBtn.type = "button";
        syncBtn.className = "btn btn-xs";
        syncBtn.textContent = s.kind === "linked" ? "同步" : "关联";
        syncBtn.addEventListener("click", async () => {
          syncBtn.disabled = true;
          try {
            const payload = s.source_id != null
              ? { source_id: s.source_id }
              : { dir_path: s.dir_path, recursive: false };
            const r = await apiJson(`/api/albums/${state.curAlbumId}/sources/sync`, "POST", payload);
            invalidateAlbumCache();
            toast(r.added > 0 ? `已从「${s.name}」补充导入 ${r.added} 项` : `已关联「${s.name}」（暂无新增项目）`);
            await loadAlbumsView(true, { forceRefresh: true });
            renderAlbumSourcesModal();
          } catch (e) {
            toast(e.message);
          } finally {
            syncBtn.disabled = false;
          }
        });
        acts.appendChild(syncBtn);
      }

      if (s.exists) {
        const jumpBtn = document.createElement("button");
        jumpBtn.type = "button";
        jumpBtn.className = "btn btn-xs";
        jumpBtn.textContent = "原目录";
        jumpBtn.addEventListener("click", () => {
          closeModal("modal-album-sources");
          state.curAlbumId = null;
          state.curAlbum = null;
          state.albumSources = [];
          state.albumSourceFilter = null;
          invalidateAlbumCache({ clearAlbum: true });
          openFolder(s.dir_path);
        });
        acts.appendChild(jumpBtn);
      }

      const rmBtn = document.createElement("button");
      rmBtn.type = "button";
      rmBtn.className = "btn btn-xs btn-danger-soft";
      rmBtn.textContent = "移除";
      rmBtn.addEventListener("click", () => {
        const disp = _sourceDisplayName(s, state.albumSources);
        showTrashConfirm(
          `确定将来源「${disp}」及其中 ${s.album_count} 项从相册「${albName}」移除吗？硬盘上的原图文件不会被删除。`,
          async () => {
            try {
              const payload = s.source_id != null
                ? { source_id: s.source_id, remove_media: true }
                : { dir_path: s.dir_path, recursive: false, remove_media: true };
              const r = await apiJson(`/api/albums/${state.curAlbumId}/sources`, "DELETE", payload);
              ms.selectedKeys.delete(skey);
              if (_isAlbumSourceFilterActive(s)) state.albumSourceFilter = null;
              invalidateAlbumCache();
              toast(`已移出来源「${disp}」（移除 ${r.removed_media ?? s.album_count} 项，硬盘原文件未删除）`);
              await loadAlbumsView(true, { forceRefresh: true });
              renderAlbumSourcesModal();
            } catch (e) {
              toast(e.message);
            }
          },
          { title: "移除相册来源", okLabel: "移出相册" }
        );
      });
      acts.appendChild(rmBtn);

      row.append(info, acts);
      return row;
    };

    if (ms.sort === "grouped" && filtered.length >= 4) {
      const groups = new Map();
      for (const s of filtered) {
        const par = _parentOfPath(s.dir_path) || "/";
        if (!groups.has(par)) groups.set(par, []);
        groups.get(par).push(s);
      }
      for (const [par, rows] of groups.entries()) {
        const totalInGrp = rows.reduce((acc, x) => acc + (x.album_count || 0), 0);
        const det = document.createElement("details");
        det.className = "album-source-parent-group";
        det.open = true;
        const sum = document.createElement("summary");
        sum.className = "album-source-parent-summary";
        const parLbl = par.split("/").slice(-2).join("/") || par;
        sum.innerHTML = `<span class="album-source-parent-name" title="${par}">${parLbl}</span><span class="album-source-parent-meta mono">${rows.length} 个目录 · ${totalInGrp} 项</span>`;
        det.appendChild(sum);
        const inner = document.createElement("div");
        inner.className = "album-source-parent-items";
        rows.forEach((s) => inner.appendChild(buildRow(s)));
        det.appendChild(inner);
        list.appendChild(det);
      }
    } else {
      filtered.forEach((s) => list.appendChild(buildRow(s)));
    }
  }

  async function openAlbumSourcesModal() {
    if (!state.curAlbumId) return;
    state.albumSourceModalState.selectedKeys.clear();
    $("#modal-album-sources")?.classList.remove("hidden");
    renderAlbumSourcesModal();
    try {
      const res = await apiGet(`/api/albums/${state.curAlbumId}/sources`);
      if (res.album) state.curAlbum = res.album;
      state.albumSources = res.sources || [];
      renderAlbumSourcesBar();
      renderAlbumSourcesModal();
    } catch (e) {
      toast(e.message);
    }
  }

  function renderAlbumViewFromState({ restoreSourcesScroll = false } = {}) {
    const alb = state.curAlbum;
    if (!alb) return;
    const srcLbl = $("#btn-album-sources-lbl");
    if (srcLbl) {
      srcLbl.textContent = state.albumSources.length > 0 ? `来源管理 (${state.albumSources.length})` : "来源管理";
    }
    const backLbl = $("#btn-album-back span:last-child");
    if (backLbl) {
      backLbl.textContent = state.albumSourceFilter
        ? (state.albumViewMode === "sources" ? "返回目录" : "返回全部")
        : "返回相册列表";
    }
    state.subdirs = [];
    const showSourcesGrid = state.albumViewMode === "sources" && !state.albumSourceFilter && state.albumSources.length > 0;
    $("#page-title").textContent = alb.name;
    if (state.albumSourceFilter) {
      $("#page-meta").textContent = `自定义相册 · 来源「${state.albumSourceFilter.name}」${state.totalMedia} / ${alb.item_count} 项`;
    } else if (state.albumSources.length > 0) {
      $("#page-meta").textContent = `自定义相册 · 共 ${alb.item_count} 项 · 聚合自 ${state.albumSources.length} 个来源`;
    } else {
      $("#page-meta").textContent = `自定义相册 · 共 ${alb.item_count} 项`;
    }
    $("#btn-album-reader")?.classList.toggle("hidden", showSourcesGrid || state.totalMedia === 0);
    $("#btn-album-select")?.classList.toggle("hidden", showSourcesGrid || state.totalMedia === 0);
    syncAlbumTreeVisibility();
    renderAlbumSourcesBar();
    renderAlbumTree();
    if ($("#modal-album-sources") && !$("#modal-album-sources").classList.contains("hidden")) {
      renderAlbumSourcesModal();
    }
    if ($("#modal-picker") && !$("#modal-picker").classList.contains("hidden") && pickerState.mode === "gallery" && pickerState.continuous) {
      renderGalleryPickerList();
      updatePickerContinuousUI();
    }
    if (showSourcesGrid) {
      renderAlbumSourcesGrid();
      $("#media-section").classList.add("hidden");
      renderAlbumSiblingFooter();
      if (restoreSourcesScroll && state.albumCache.sourcesScrollY > 0) {
        const sy = state.albumCache.sourcesScrollY;
        requestAnimationFrame(() => window.scrollTo(0, sy));
      }
    } else {
      $("#album-sources-grid-bar")?.classList.add("hidden");
      renderSubdirs();
      renderMediaGrid(true);
      renderAlbumSiblingFooter();
    }
  }

  async function loadAlbumsView(reset = true, { forceRefresh = false } = {}) {
    const seq = ++albumLoadSeq;
    const inSingleAlbum = !!state.curAlbumId;
    $("#btn-new-album").classList.toggle("hidden", inSingleAlbum);
    $("#btn-album-back").classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-add-dir")?.classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-sources")?.classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-reader")?.classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-select")?.classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-rename")?.classList.toggle("hidden", !inSingleAlbum);
    $("#btn-album-delete").classList.toggle("hidden", !inSingleAlbum);
    $("#btn-albums-refresh")?.classList.toggle("hidden", false);

    if (inSingleAlbum) {
      const aid = Number(state.curAlbumId);
      const switchedAlbum = state.albumCache.albumId !== aid;
      if (switchedAlbum) {
        invalidateAlbumCache({ clearAlbum: true });
        state.albumCache.albumId = aid;
        state.albumSources = [];
        state.albumCache.sourcesScrollY = 0;
      } else if (forceRefresh) {
        invalidateAlbumCache({ clearAlbum: false });
      }
      if (reset) state.page = 1;

      const wantSourcesGrid = state.albumViewMode === "sources" && !state.albumSourceFilter;
      // Fast Path A: Directory grid already cached in memory -> 0 network calls
      if (reset && !forceRefresh && wantSourcesGrid && state.albumCache.sourcesLoaded && state.albumSources.length > 0 && state.curAlbum) {
        thumbLoader.reset();
        state.media = [];
        state.totalMedia = Number(state.curAlbum.item_count || 0);
        state.hasMore = false;
        renderAlbumViewFromState({ restoreSourcesScroll: true });
        return;
      }
      // Fast Path B: All-album photos page 1 cached in memory -> 0 network calls
      if (reset && !forceRefresh && !wantSourcesGrid && !state.albumSourceFilter && state.albumCache.allPhotos && state.curAlbum) {
        thumbLoader.reset();
        const c = state.albumCache.allPhotos;
        state.media = c.media;
        state.totalMedia = c.total;
        state.hasMore = c.hasMore;
        state.page = c.page;
        renderAlbumViewFromState();
        return;
      }
      // Fast Path C: Filtered source photos cached in memory -> 0 network calls
      const fKey = _albumSourceFilterKey();
      if (reset && !forceRefresh && fKey && state.albumCache.bySource.has(fKey) && state.curAlbum) {
        thumbLoader.reset();
        const c = state.albumCache.bySource.get(fKey);
        state.media = c.media;
        state.totalMedia = c.total;
        state.hasMore = c.hasMore;
        state.page = c.page;
        renderAlbumViewFromState();
        return;
      }

      if (reset) thumbLoader.reset();
      const qs = new URLSearchParams({ page: String(state.page), page_size: "120" });
      if (state.albumSourceFilter && state.albumSourceFilter.dirPath) {
        qs.set("source_dir", state.albumSourceFilter.dirPath);
        qs.set("source_recursive", state.albumSourceFilter.recursive ? "1" : "0");
      }
      if (!forceRefresh && state.albumCache.sourcesLoaded) {
        qs.set("include_sources", "0");
      }
      const skipMediaOnInitialSources = reset && wantSourcesGrid && !state.albumCache.sourcesLoaded;
      if (skipMediaOnInitialSources) {
        qs.set("include_media", "0");
      }

      let res = await apiGet(`/api/albums/${aid}?${qs.toString()}`);
      if (seq !== albumLoadSeq) return;
      state.curAlbum = res.album;
      if (Array.isArray(res.sources)) {
        state.albumSources = res.sources;
        state.albumCache.sourcesLoaded = true;
      }

      if (
        state.albumSourceFilter &&
        !state.albumSources.some((s) => _isAlbumSourceFilterActive(s))
      ) {
        state.albumSourceFilter = null;
        res = await apiGet(`/api/albums/${aid}?page=${state.page}&page_size=120&include_sources=0`);
        if (seq !== albumLoadSeq) return;
        state.curAlbum = res.album;
      }

      if (skipMediaOnInitialSources && state.albumSources.length === 0) {
        res = await apiGet(`/api/albums/${aid}?page=1&page_size=120&include_sources=0`);
        if (seq !== albumLoadSeq) return;
        state.curAlbum = res.album;
      }

      const showSourcesGrid = state.albumViewMode === "sources" && !state.albumSourceFilter && state.albumSources.length > 0;
      if (!showSourcesGrid) {
        state.media = reset ? (res.media || []) : state.media.concat(res.media || []);
        state.totalMedia = res.pagination.total;
        state.hasMore = res.pagination.has_more;
        if (reset && state.albumCache.albumId === aid) {
          const entry = {
            media: [...state.media],
            total: state.totalMedia,
            hasMore: state.hasMore,
            page: state.page,
          };
          if (fKey) state.albumCache.bySource.set(fKey, entry);
          else if (qs.get("include_media") !== "0") state.albumCache.allPhotos = entry;
        }
      } else {
        state.media = [];
        state.totalMedia = Number(res.album.item_count || 0);
        state.hasMore = false;
      }

      if (reset) {
        renderAlbumViewFromState({ restoreSourcesScroll: showSourcesGrid });
      } else {
        if (fKey) {
          state.albumCache.bySource.set(fKey, { media: [...state.media], total: state.totalMedia, hasMore: state.hasMore, page: state.page });
        } else {
          state.albumCache.allPhotos = { media: [...state.media], total: state.totalMedia, hasMore: state.hasMore, page: state.page };
        }
        renderMediaGrid(false);
      }
      return;
    }

    if (reset) thumbLoader.reset();
    state.albumSources = [];
    state.albumSourceFilter = null;
    invalidateAlbumCache({ clearAlbum: true });
    syncAlbumTreeVisibility();
    renderAlbumSourcesBar();
    renderAlbumSiblingFooter();
    const backLbl = $("#btn-album-back span:last-child");
    if (backLbl) backLbl.textContent = "返回相册列表";
    state.hasMore = false;
    const res = await apiGet("/api/albums");
    if (seq !== albumLoadSeq) return;
    state.subdirs = [];
    state.media = [];
    state.totalMedia = 0;
    $("#page-title").textContent = "相册";
    $("#page-meta").textContent = `共 ${(res.albums || []).length} 个自定义相册 · 虚拟归集不占空间`;
    renderCustomAlbumsGrid(res.albums || []);
    $("#media-section").classList.add("hidden");
  }

  // --- View 6: Smart Categories (智能分类) ---
  async function loadSmartView(reset = true) {
    if (reset) thumbLoader.reset();
    const inSmartCat = !!state.smartCat;
    $("#btn-smart-back")?.classList.toggle("hidden", !inSmartCat);
    $("#btn-smart-select")?.classList.toggle("hidden", !inSmartCat);

    if (inSmartCat) {
      if (reset) state.page = 1;
      const res = await apiGet(`/api/ai/categories/${encodeURIComponent(state.smartCat)}?page=${state.page}&page_size=120`);
      state.subdirs = [];
      state.media = reset ? res.media : state.media.concat(res.media);
      state.totalMedia = res.pagination.total;
      state.hasMore = res.pagination.has_more;
      $("#page-title").textContent = state.smartCat;
      $("#page-meta").textContent = `AI 智能分类 · 共 ${state.totalMedia} 项（按匹配分降序）`;
      $("#btn-smart-select")?.classList.toggle("hidden", state.totalMedia === 0);
      renderSubdirs();
      renderMediaGrid(reset);
      return;
    }

    state.hasMore = false;
    const res = await apiGet("/api/ai/categories");
    state.subdirs = [];
    state.media = [];
    state.totalMedia = 0;
    $("#page-title").textContent = "智能分类";
    $("#page-meta").textContent = `共 ${(res.categories || []).length} 个识别分类 · 基于本地 SigLIP 2 视觉语义模型`;
    renderSmartCategoriesGrid(res.categories || []);
    $("#media-section").classList.add("hidden");
  }

  // --- View 6b: Map Footprints (GPS 地图足迹) ---
  function _wgs84OutOfChina(lat, lon) {
    return lon < 72.004 || lon > 137.8347 || lat < 0.8293 || lat > 55.8271;
  }

  function _gcjTransformLat(x, y) {
    let ret = -100.0 + 2.0 * x + 3.0 * y + 0.2 * y * y + 0.1 * x * y + 0.2 * Math.sqrt(Math.abs(x));
    ret += ((20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * 2.0) / 3.0;
    ret += ((20.0 * Math.sin(y * Math.PI) + 40.0 * Math.sin((y / 3.0) * Math.PI)) * 2.0) / 3.0;
    ret += ((160.0 * Math.sin((y / 12.0) * Math.PI) + 320 * Math.sin((y * Math.PI) / 30.0)) * 2.0) / 3.0;
    return ret;
  }

  function _gcjTransformLon(x, y) {
    let ret = 300.0 + x + 2.0 * y + 0.1 * x * x + 0.1 * x * y + 0.1 * Math.sqrt(Math.abs(x));
    ret += ((20.0 * Math.sin(6.0 * x * Math.PI) + 20.0 * Math.sin(2.0 * x * Math.PI)) * 2.0) / 3.0;
    ret += ((20.0 * Math.sin(x * Math.PI) + 40.0 * Math.sin((x / 3.0) * Math.PI)) * 2.0) / 3.0;
    ret += ((150.0 * Math.sin((x / 12.0) * Math.PI) + 300.0 * Math.sin((x / 30.0) * Math.PI)) * 2.0) / 3.0;
    return ret;
  }

  function wgs84ToGcj02(lat, lon) {
    if (_wgs84OutOfChina(lat, lon)) return [lat, lon];
    const a = 6378245.0;
    const ee = 0.00669342162296594323;
    let dLat = _gcjTransformLat(lon - 105.0, lat - 35.0);
    let dLon = _gcjTransformLon(lon - 105.0, lat - 35.0);
    const radLat = (lat / 180.0) * Math.PI;
    let magic = Math.sin(radLat);
    magic = 1 - ee * magic * magic;
    const sqrtMagic = Math.sqrt(magic);
    dLat = (dLat * 180.0) / (((a * (1 - ee)) / (magic * sqrtMagic)) * Math.PI);
    dLon = (dLon * 180.0) / ((a / sqrtMagic) * Math.cos(radLat) * Math.PI);
    return [lat + dLat, lon + dLon];
  }

  const _MAP_SOURCE_LABELS = {
    carto: "Carto",
    amap: "高德",
    amap_sat: "高德卫星",
    arcgis: "ArcGIS",
    osm: "OSM",
    offline: "离线轮廓",
  };

  function _effectiveMapSource() {
    const raw = state.mapSource || "auto";
    if (raw !== "auto") return raw;
    return state.resolvedMapSource || "offline";
  }

  function ensureAutoMapSource(force = false) {
    if ((state.mapSource || "auto") !== "auto") return;
    if (!force && (state.resolvedMapSource || state.mapAutoProbing)) return;
    state.mapAutoProbing = true;
    if (force) state.resolvedMapSource = null;
    const autoOpt = $("#map-source-select option[value='auto']");
    if (autoOpt) autoOpt.textContent = "自动优选（探测中…）";

    const probes = [
      ["carto", "https://a.basemaps.cartocdn.com/light_all/2/3/1.png"],
      ["amap", "https://webrd01.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x=6&y=3&z=3"],
      ["arcgis", "https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/2/1/3"],
    ];
    let settled = false;
    let failed = 0;
    const finish = (winner) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      state.mapAutoProbing = false;
      state.resolvedMapSource = winner || "offline";
      const opt = $("#map-source-select option[value='auto']");
      if (opt) {
        const lbl = _MAP_SOURCE_LABELS[state.resolvedMapSource] || state.resolvedMapSource;
        opt.textContent = state.resolvedMapSource === "offline"
          ? "自动优选（离线轮廓）"
          : `自动优选 · ${lbl}`;
      }
      if ((state.mapSource || "auto") === "auto" && state.view === "map") {
        renderMapCanvas();
      }
    };
    const timer = setTimeout(() => finish("offline"), 3500);
    probes.forEach(([id, url]) => {
      const img = new Image();
      img.onload = () => {
        if (img.naturalWidth > 0) finish(id);
        else {
          failed += 1;
          if (failed >= probes.length) finish("offline");
        }
      };
      img.onerror = () => {
        failed += 1;
        if (failed >= probes.length) finish("offline");
      };
      img.src = url;
    });
  }

  function _mapDisplayLatLon(lat, lon) {
    const eff = _effectiveMapSource();
    if (eff === "amap" || eff === "amap_sat") {
      return wgs84ToGcj02(lat, lon);
    }
    return [lat, lon];
  }

  function _tileUrlFor(source, dark, z, x, y) {
    const s = ((x + y) % 4 + 4) % 4 + 1;
    if (source === "amap") {
      return `https://webrd0${s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x=${x}&y=${y}&z=${z}`;
    }
    if (source === "amap_sat") {
      return `https://webst0${s}.is.autonavi.com/appmaptile?style=6&x=${x}&y=${y}&z=${z}`;
    }
    if (source === "arcgis") {
      return `https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/${z}/${y}/${x}`;
    }
    if (source === "osm") {
      return `https://tile.openstreetmap.org/${z}/${x}/${y}.png`;
    }
    if (source === "carto") {
      return `https://a.basemaps.cartocdn.com/${dark ? "dark_all" : "light_all"}/${z}/${x}/${y}.png`;
    }
    return "";
  }

  // Simplified continent & coastline polygons [lon, lat] for offline basemap fallback
  const _OFFLINE_LAND_POLYS = [
    [[-10,36],[-9,43],[-2,43],[2,49],[8,54],[10,57],[5,60],[12,66],[22,70],[32,69],[44,67],[65,70],[80,73],[105,76],[135,71],[170,66],[163,60],[150,59],[141,53],[131,43],[126,38],[129,35],[124,39],[119,39],[121,37],[120,35],[122,31],[120,27],[114,22],[108,21],[109,15],[104,1],[100,6],[98,16],[90,22],[80,14],[77,8],[70,22],[60,25],[51,29],[44,12],[34,29],[33,36],[27,37],[23,41],[16,40],[12,44],[6,43],[0,39],[-6,36]],
    [[-168,66],[-162,55],[-148,60],[-136,57],[-124,46],[-120,34],[-110,23],[-97,22],[-87,21],[-82,25],[-75,35],[-66,44],[-54,47],[-62,55],[-78,62],[-95,69],[-128,70],[-156,71]],
    [[-80,9],[-74,11],[-61,10],[-50,0],[-35,-6],[-40,-21],[-54,-34],[-65,-43],[-68,-54],[-74,-52],[-72,-35],[-71,-18],[-78,-5],[-79,8]],
    [[-17,15],[-12,28],[0,36],[12,37],[25,31],[33,30],[43,12],[51,11],[40,-5],[36,-24],[20,-35],[14,-22],[9,4],[0,5],[-14,9]],
    [[114,-22],[122,-17],[130,-12],[142,-11],[153,-27],[148,-38],[136,-35],[123,-34],[114,-34]],
    [[130,31],[133,34],[140,35],[142,41],[145,44],[141,45],[137,37],[130,33]],
    [[-6,50],[-5,56],[-1,58],[1,53],[-1,50]],
    [[120,25],[122,25],[121,22],[120,23]],
    [[-52,60],[-42,65],[-20,76],[-38,83],[-68,78],[-56,68]]
  ];

  function _latLonToWorldPx(lat, lon, zoom) {
    const scale = 256 * Math.pow(2, zoom);
    const x = ((lon + 180) / 360) * scale;
    const clat = Math.max(-85.0511, Math.min(85.0511, lat));
    const rad = (clat * Math.PI) / 180;
    const y = ((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) * scale;
    return [x, y];
  }

  function _worldPxToLatLon(wx, wy, zoom) {
    const scale = 256 * Math.pow(2, zoom);
    const lon = (wx / scale) * 360 - 180;
    const n = Math.PI - (2 * Math.PI * wy) / scale;
    const lat = (180 / Math.PI) * Math.atan(0.5 * (Math.exp(n) - Math.exp(-n)));
    return [lat, lon];
  }

  function renderMapCanvas() {
    const canvas = $("#map-canvas");
    const wrap = $("#map-canvas-wrap");
    if (!canvas || !wrap) return;
    const rect = wrap.getBoundingClientRect();
    const w = Math.max(300, Math.round(rect.width || 800));
    const h = Math.max(240, Math.round(rect.height || 360));
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.save();
    ctx.scale(dpr, dpr);

    const dark = document.documentElement.dataset.theme === "dark";
    ctx.fillStyle = dark ? "#16191f" : "#e8eef5";
    ctx.fillRect(0, 0, w, h);

    const zoom = state.mapCam.zoom;
    const srcId = _effectiveMapSource();
    const minTz = (srcId === "amap" || srcId === "amap_sat") ? 3 : 2;
    const tz = Math.max(minTz, Math.min(17, Math.round(zoom)));
    const tileScale = 256 * Math.pow(2, zoom - tz);
    const [camLat, camLon] = _mapDisplayLatLon(state.mapCam.lat, state.mapCam.lon);
    const [cxW, cyW] = _latLonToWorldPx(camLat, camLon, zoom);
    const leftW = cxW - w / 2;
    const topW = cyW - h / 2;

    const minTx = Math.floor(leftW / tileScale);
    const maxTx = Math.floor((leftW + w) / tileScale);
    const minTy = Math.max(0, Math.floor(topW / tileScale));
    const maxTy = Math.min(Math.pow(2, tz) - 1, Math.floor((topW + h) / tileScale));
    const nTiles = Math.pow(2, tz);

    let anyTileOk = false;
    if (srcId !== "offline") {
      if (dark && srcId === "amap") {
        ctx.filter = "invert(0.92) hue-rotate(180deg) saturate(0.72) brightness(0.88)";
      }
      for (let tx = minTx; tx <= maxTx; tx += 1) {
        const wrapTx = ((tx % nTiles) + nTiles) % nTiles;
        for (let ty = minTy; ty <= maxTy; ty += 1) {
          const key = `${srcId}/${dark && srcId === "carto" ? "d" : "l"}/${tz}/${wrapTx}/${ty}`;
          let entry = state.mapTileCache.get(key);
          if (!entry) {
            const tileUrl = _tileUrlFor(srcId, dark, tz, wrapTx, ty);
            if (!tileUrl) continue;
            const img = new Image();
            entry = { img, ok: false, failed: false };
            state.mapTileCache.set(key, entry);
            if (state.mapTileCache.size > 500) {
              const firstKey = state.mapTileCache.keys().next().value;
              if (firstKey) state.mapTileCache.delete(firstKey);
            }
            img.onload = () => {
              entry.ok = true;
              if (state.view === "map") requestAnimationFrame(renderMapCanvas);
            };
            img.onerror = () => { entry.failed = true; };
            img.src = tileUrl;
          }
          if (entry.ok) {
            anyTileOk = true;
            const dx = tx * tileScale - leftW;
            const dy = ty * tileScale - topW;
            ctx.drawImage(entry.img, dx, dy, tileScale + 0.6, tileScale + 0.6);
          }
        }
      }
      ctx.filter = "none";
    }

    // Offline continent vector coastlines + graticule fallback when offline or waiting on tiles
    if (srcId === "offline" || !anyTileOk) {
      ctx.fillStyle = dark ? "#222732" : "#dfe6ed";
      ctx.strokeStyle = dark ? "rgba(255,255,255,0.12)" : "rgba(18,21,26,0.16)";
      ctx.lineWidth = 1;
      for (const poly of _OFFLINE_LAND_POLYS) {
        ctx.beginPath();
        poly.forEach(([plon, plat], i) => {
          const [px, py] = _latLonToWorldPx(plat, plon, zoom);
          const sx = px - leftW;
          const sy = py - topW;
          if (i === 0) ctx.moveTo(sx, sy);
          else ctx.lineTo(sx, sy);
        });
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
      }
      ctx.strokeStyle = dark ? "rgba(255,255,255,0.05)" : "rgba(18,21,26,0.06)";
      const stepLon = zoom >= 6 ? 2 : (zoom >= 4 ? 10 : 30);
      for (let lon = -180; lon <= 180; lon += stepLon) {
        const [wx] = _latLonToWorldPx(0, lon, zoom);
        const sx = wx - leftW;
        if (sx >= 0 && sx <= w) {
          ctx.beginPath();
          ctx.moveTo(sx, 0);
          ctx.lineTo(sx, h);
          ctx.stroke();
        }
      }
      const stepLat = zoom >= 6 ? 2 : (zoom >= 4 ? 10 : 20);
      for (let lat = -60; lat <= 80; lat += stepLat) {
        const [, wy] = _latLonToWorldPx(lat, 0, zoom);
        const sy = wy - topW;
        if (sy >= 0 && sy <= h) {
          ctx.beginPath();
          ctx.moveTo(0, sy);
          ctx.lineTo(w, sy);
          ctx.stroke();
        }
      }
    }

    // Screen-space clustering of geo points (using display projection)
    const pts = (state.mapSummary && state.mapSummary.points) || [];
    const screenPts = [];
    for (const pt of pts) {
      const [dLat, dLon] = _mapDisplayLatLon(pt.lat, pt.lon);
      const [wx, wy] = _latLonToWorldPx(dLat, dLon, zoom);
      const sx = wx - leftW;
      const sy = wy - topW;
      if (sx < -40 || sx > w + 40 || sy < -40 || sy > h + 40) continue;
      screenPts.push({ ...pt, sx, sy });
    }
    screenPts.sort((a, b) => (b.count || 0) - (a.count || 0));

    const clusters = [];
    for (const sp of screenPts) {
      let host = null;
      for (const cl of clusters) {
        const dx = sp.sx - cl.sx;
        const dy = sp.sy - cl.sy;
        if (dx * dx + dy * dy <= 38 * 38) {
          host = cl;
          break;
        }
      }
      if (!host) {
        clusters.push({
          sx: sp.sx,
          sy: sp.sy,
          count: sp.count || 1,
          location_name: sp.location_name || "",
          minLat: sp.lat,
          maxLat: sp.lat,
          minLon: sp.lon,
          maxLon: sp.lon,
        });
      } else {
        const tot = host.count + (sp.count || 1);
        host.sx = (host.sx * host.count + sp.sx * (sp.count || 1)) / tot;
        host.sy = (host.sy * host.count + sp.sy * (sp.count || 1)) / tot;
        host.count = tot;
        host.minLat = Math.min(host.minLat, sp.lat);
        host.maxLat = Math.max(host.maxLat, sp.lat);
        host.minLon = Math.min(host.minLon, sp.lon);
        host.maxLon = Math.max(host.maxLon, sp.lon);
        if (!host.location_name && sp.location_name) host.location_name = sp.location_name;
      }
    }
    state.mapScreenClusters = clusters;

    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim() || "#1d4ed8";
    for (const cl of clusters) {
      const r = cl.count >= 100 ? 18 : (cl.count >= 10 ? 15 : 12);
      const selected = state.mapLocation && cl.location_name === state.mapLocation;
      ctx.beginPath();
      ctx.arc(cl.sx, cl.sy, r, 0, Math.PI * 2);
      ctx.fillStyle = selected ? "#d97706" : accent;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = dark ? "#181a1f" : "#ffffff";
      ctx.stroke();

      ctx.fillStyle = "#ffffff";
      ctx.font = "600 11px ui-monospace, SFMono-Regular, Menlo, monospace";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      const lbl = cl.count >= 1000 ? `${Math.floor(cl.count / 100) / 10}k` : String(cl.count);
      ctx.fillText(lbl, cl.sx, cl.sy + 0.5);
    }
    ctx.restore();
  }

  function fitMapToPoints(points, force = false) {
    if (!points || !points.length) return;
    if (!force && state.mapCam._fitted) return;
    state.mapCam._fitted = true;
    if (points.length === 1) {
      state.mapCam.lat = points[0].lat;
      state.mapCam.lon = points[0].lon;
      state.mapCam.zoom = 10;
      return;
    }
    let minLat = 90, maxLat = -90, minLon = 180, maxLon = -180;
    for (const p of points) {
      if (p.lat < minLat) minLat = p.lat;
      if (p.lat > maxLat) maxLat = p.lat;
      if (p.lon < minLon) minLon = p.lon;
      if (p.lon > maxLon) maxLon = p.lon;
    }
    state.mapCam.lat = (minLat + maxLat) / 2;
    state.mapCam.lon = (minLon + maxLon) / 2;
    const span = Math.max(maxLat - minLat, maxLon - minLon, 0.05);
    let z = 3.2;
    if (span < 0.2) z = 11;
    else if (span < 1.0) z = 9;
    else if (span < 5.0) z = 7;
    else if (span < 20.0) z = 5;
    else if (span < 55.0) z = 3.8;
    else z = 2.4;
    state.mapCam.zoom = z;
  }

  async function loadMapMedia(reset = true) {
    if (reset) {
      state.page = 1;
      state.media = [];
    }
    const qs = new URLSearchParams({ page: String(state.page), page_size: "120" });
    if (state.mapLocation) qs.set("location", state.mapLocation);
    else if (state.mapBbox) {
      qs.set("min_lat", String(state.mapBbox[0]));
      qs.set("max_lat", String(state.mapBbox[1]));
      qs.set("min_lon", String(state.mapBbox[2]));
      qs.set("max_lon", String(state.mapBbox[3]));
    }
    const res = await apiGet(`/api/map/media?${qs.toString()}`);
    state.media = reset ? res.media : state.media.concat(res.media);
    state.totalMedia = res.pagination.total;
    state.hasMore = res.pagination.has_more;
    $("#btn-map-clear-filter")?.classList.toggle("hidden", !state.mapLocation && !state.mapBbox);
    $("#btn-map-select")?.classList.toggle("hidden", state.totalMedia === 0);
    renderMediaGrid(reset);
    if (state.totalMedia === 0) {
      $("#empty-state").classList.remove("hidden");
      $("#empty-title").textContent = "暂无包含 GPS 地理坐标的照片";
      $("#empty-desc").textContent = "新拍手机照片会自动提取位置；存量旧照片可点击右上角「解析存量 GPS」批量提取。";
    } else {
      $("#empty-state").classList.add("hidden");
    }
  }

  async function loadMapView(reset = true) {
    if (reset) thumbLoader.reset();
    state.subdirs = [];
    $("#dirs-section").classList.add("hidden");

    const sum = await apiGet("/api/map/summary");
    state.mapSummary = sum;
    const locs = sum.locations || [];
    const pts = sum.points || [];
    $("#page-title").textContent = state.mapLocation ? `足迹 · ${state.mapLocation}` : "照片足迹地图";
    $("#page-meta").textContent = `共 ${sum.total_gps || 0} 项带位置媒体 · 分布于 ${locs.length} 个地点${sum.pending_gps ? ` · 待检查存量 ${sum.pending_gps.toLocaleString()} 项` : ""}`;
    $("#map-stat-pill").textContent = `${locs.length} 处地点 · ${sum.total_gps || 0} 项带坐标`;
    const idxLbl = $("#btn-map-index-lbl");
    if (idxLbl) idxLbl.textContent = sum.pending_gps > 0 ? `解析存量 GPS (${sum.pending_gps})` : "重新校验 GPS";

    const bar = $("#map-cities");
    if (bar) {
      bar.innerHTML = "";
      if (!locs.length) {
        const hint = document.createElement("span");
        hint.className = "ai-card-sub";
        hint.textContent = "暂无地理足迹地点；如果存量图库有手机实拍原图，点击上方「解析存量 GPS」即可自动识别坐标与城市。";
        bar.appendChild(hint);
      } else {
        for (const loc of locs.slice(0, 48)) {
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "map-city-chip" + (state.mapLocation === loc.location_name ? " active" : "");
          chip.innerHTML = `<span>${loc.location_name}</span><span class="mono" style="opacity:.75">${loc.count}</span>`;
          chip.addEventListener("click", () => {
            if (state.mapLocation === loc.location_name) {
              state.mapLocation = null;
              state.mapBbox = null;
            } else {
              state.mapLocation = loc.location_name;
              state.mapBbox = null;
              state.mapCam.lat = loc.lat;
              state.mapCam.lon = loc.lon;
              state.mapCam.zoom = Math.max(state.mapCam.zoom, 8);
              state.mapCam._fitted = true;
            }
            syncUrlHash();
            renderMapCanvas();
            loadMapView(false);
          });
          bar.appendChild(chip);
        }
      }
    }

    if (reset) fitMapToPoints(pts, false);
    ensureAutoMapSource();
    requestAnimationFrame(renderMapCanvas);
    await loadMapMedia(true);
  }

  // --- View 6c: People Wall & Person Albums (人物相册) ---
  async function loadPeopleView(reset = true) {
    if (reset) thumbLoader.reset();
    state.subdirs = [];
    $("#dirs-section").classList.add("hidden");

    const inPerson = !!state.curPersonId;
    $("#btn-person-back")?.classList.toggle("hidden", !inPerson);
    $("#btn-person-select")?.classList.toggle("hidden", !inPerson);
    $("#btn-person-rename")?.classList.toggle("hidden", !inPerson);
    $("#people-section")?.classList.toggle("hidden", inPerson);

    if (inPerson) {
      if (reset) state.page = 1;
      $("#btn-people-merge-mode")?.classList.add("hidden");
      $("#btn-people-merge-confirm")?.classList.add("hidden");
      $("#btn-people-merge-cancel")?.classList.add("hidden");
      const res = await apiGet(`/api/people/${state.curPersonId}?page=${state.page}&page_size=120`);
      state.curPerson = res.person;
      state.media = reset ? res.media : state.media.concat(res.media);
      state.totalMedia = res.pagination.total;
      state.hasMore = res.pagination.has_more;
      $("#page-title").textContent = res.person.name || `人物 #${res.person.id}`;
      $("#page-meta").textContent = `共 ${state.totalMedia.toLocaleString()} 张包含该人物的照片（${res.person.face_count || 0} 次出镜）`;
      $("#btn-person-select")?.classList.toggle("hidden", state.totalMedia === 0);
      renderMediaGrid(reset);
      return;
    }

    state.curPerson = null;
    state.media = [];
    state.totalMedia = 0;
    state.hasMore = false;
    $("#media-section").classList.add("hidden");
    const [pRes, fSt] = await Promise.all([apiGet("/api/people"), apiGet("/api/faces/status")]);
    state.peopleList = pRes.people || [];
    state.lastFaceStatus = fSt;

    const showMerge = state.peopleList.length >= 2;
    $("#btn-people-merge-mode")?.classList.toggle("hidden", !showMerge || state.peopleMergeMode);
    $("#btn-people-merge-confirm")?.classList.toggle("hidden", !state.peopleMergeMode);
    $("#btn-people-merge-cancel")?.classList.toggle("hidden", !state.peopleMergeMode);

    $("#page-title").textContent = "人物相册";
    $("#page-meta").textContent = `共聚类 ${state.peopleList.length} 位人物 · 本地 InsightFace ONNX 识别（零上传）`;
    $("#people-setup-banner")?.classList.toggle("hidden", !!(fSt.model_ready && state.peopleList.length > 0));
    renderPeopleWall();
  }

  function renderPeopleWall() {
    const grid = $("#people-grid");
    if (!grid) return;
    grid.innerHTML = "";
    const list = state.peopleList || [];
    if (!list.length) {
      $("#empty-state").classList.remove("hidden");
      $("#empty-title").textContent = "暂无已聚类的人物";
      $("#empty-desc").textContent = "请先在「系统设置 → 智能识别」中下载 ~15 MB 人脸模型并扫描图库。";
      return;
    }
    $("#empty-state").classList.add("hidden");

    const frag = document.createDocumentFragment();
    for (const p of list) {
      const card = document.createElement("button");
      card.type = "button";
      const isSel = state.peopleMergeMode && state.peopleMergeSelected.has(Number(p.id));
      card.className = "person-card" + (isSel ? " selected" : "");

      const wrap = document.createElement("div");
      wrap.className = "person-avatar-wrap";
      if (p.cover_thumb) {
        const img = document.createElement("img");
        img.loading = "lazy";
        img.decoding = "async";
        img.src = p.cover_thumb;
        img.alt = p.name;
        wrap.appendChild(img);
      } else {
        wrap.innerHTML = icon("user", 36);
      }

      const nameEl = document.createElement("div");
      nameEl.className = "person-name";
      nameEl.textContent = p.name;

      const cntEl = document.createElement("div");
      cntEl.className = "person-count mono";
      cntEl.textContent = `${p.media_count} 项`;

      card.append(wrap, nameEl, cntEl);
      card.addEventListener("click", () => {
        if (state.peopleMergeMode) {
          const pid = Number(p.id);
          if (state.peopleMergeSelected.has(pid)) state.peopleMergeSelected.delete(pid);
          else state.peopleMergeSelected.add(pid);
          card.classList.toggle("selected", state.peopleMergeSelected.has(pid));
          const cBtn = $("#btn-people-merge-confirm");
          if (cBtn) cBtn.querySelector("span:last-child").textContent = `确认合并 (${state.peopleMergeSelected.size})`;
          return;
        }
        state.curPersonId = Number(p.id);
        syncUrlHash();
        window.scrollTo(0, 0);
        updateViewChrome();
        loadPeopleView(true);
        persistUiState();
      });
      frag.appendChild(card);
    }
    grid.appendChild(frag);
  }

  function renderSmartCategoriesGrid(categories) {
    const sec = $("#dirs-section");
    const grid = $("#dir-grid");
    grid.innerHTML = "";
    if (!categories.length) {
      sec.classList.add("hidden");
      $("#empty-state").classList.remove("hidden");
      $("#empty-title").textContent = "暂无智能分类结果";
      $("#empty-desc").textContent = "请先在「系统设置 → 智能识别」下载模型并运行一次特征识别。";
      return;
    }
    $("#empty-state").classList.add("hidden");
    sec.classList.remove("hidden");
    $("#dirs-section-title").textContent = "智能分类图谱";
    $("#dirs-section-count").textContent = `${categories.length} 类`;

    const frag = document.createDocumentFragment();
    categories.forEach((c, idx) => {
      const card = document.createElement("article");
      card.className = "dir-card";
      card.style.animationDelay = `${Math.min(idx, 12) * 16}ms`;
      const cov = document.createElement("div");
      cov.className = "dir-cover-wrap";
      if (c.cover && c.cover.thumb_sm) {
        const img = document.createElement("img");
        img.className = "dir-cover-img";
        thumbLoader.observe(img, cov, c.cover.thumb_sm);
        cov.appendChild(img);
      } else {
        cov.innerHTML = `<div class="dir-cover-empty">暂无封面</div>`;
      }
      const body = document.createElement("div");
      body.className = "dir-card-body";
      const tt = document.createElement("div");
      tt.className = "dir-card-title";
      tt.textContent = c.category;
      const mt = document.createElement("div");
      mt.className = "dir-card-meta mono";
      mt.textContent = `${c.count.toLocaleString()} 项`;
      body.append(tt, mt);
      card.append(cov, body);
      card.addEventListener("click", () => {
        state.smartCat = c.category;
        syncUrlHash();
        window.scrollTo(0, 0);
        loadSmartView(true);
        persistUiState();
      });
      frag.appendChild(card);
    });
    grid.appendChild(frag);
  }

  function renderCustomAlbumsGrid(albums) {
    const sec = $("#dirs-section");
    const grid = $("#dir-grid");
    grid.innerHTML = "";
    if (!albums.length) {
      sec.classList.add("hidden");
      $("#empty-state").classList.remove("hidden");
      $("#empty-title").textContent = "还没有自定义相册";
      $("#empty-desc").textContent = "点击右上角「新建相册」即可创建一个虚拟画册。";
      return;
    }
    $("#empty-state").classList.add("hidden");
    sec.classList.remove("hidden");
    $("#dirs-section-title").textContent = "我的相册";
    $("#dirs-section-count").textContent = `${albums.length} 个`;

    const frag = document.createDocumentFragment();
    albums.forEach((a, idx) => {
      const card = document.createElement("article");
      card.className = "dir-card";
      card.style.animationDelay = `${Math.min(idx, 12) * 16}ms`;
      const cov = document.createElement("div");
      cov.className = "dir-cover-wrap";
      if (a.cover && a.cover.thumb_sm) {
        const img = document.createElement("img");
        img.className = "dir-cover-img";
        thumbLoader.observe(img, cov, a.cover.thumb_sm);
        cov.appendChild(img);
      } else {
        cov.innerHTML = `<div class="dir-cover-empty">空相册</div>`;
      }
      const body = document.createElement("div");
      body.className = "dir-card-body";
      const tt = document.createElement("div");
      tt.className = "dir-card-title";
      tt.textContent = a.name;
      const mt = document.createElement("div");
      mt.className = "dir-card-meta mono";
      mt.textContent = a.source_count > 0 ? `${a.item_count} 项 · ${a.source_count} 个来源` : `${a.item_count} 项`;
      body.append(tt, mt);
      card.append(cov, body);
      card.addEventListener("click", () => {
        state.curAlbumId = a.id;
        state.albumSources = [];
        state.albumSourceFilter = null;
        syncUrlHash();
        window.scrollTo(0, 0);
        loadAlbumsView(true);
        persistUiState();
      });
      frag.appendChild(card);
    });
    grid.appendChild(frag);
  }

  // --- View 5: Trash ---
  async function loadTrash() {
    $("#page-title").textContent = "回收站";
    const res = await apiGet("/api/trash");
    const items = res.items || [];
    $("#page-meta").textContent = `共 ${items.length} 项待清理 · 30 天内可随时还原`;
    $("#btn-trash-empty").disabled = items.length === 0;

    const list = $("#trash-list");
    list.innerHTML = "";
    $("#empty-state").classList.toggle("hidden", items.length > 0);
    if (!items.length) {
      $("#empty-title").textContent = "回收站是空的";
      $("#empty-desc").textContent = "被删除的文件与文件夹会暂存在这里保留 30 天。";
      return;
    }

    for (const it of items) {
      const row = document.createElement("div");
      row.className = "trash-row";
      const main = document.createElement("div");
      main.className = "trash-main";
      const nm = document.createElement("div");
      nm.className = "trash-name";
      nm.innerHTML = icon(it.is_dir ? "folder" : "images", 15);
      const sp = document.createElement("span");
      sp.textContent = it.name;
      nm.appendChild(sp);

      const meta = document.createElement("div");
      meta.className = "trash-meta mono";
      meta.textContent = `原路径：${it.orig_path} · ${it.item_count} 项 · ${fmtBytes(it.size)} · 删除于 ${fmtDate(it.deleted_at)}`;
      main.append(nm, meta);

      const days = document.createElement("span");
      days.className = "trash-days mono";
      days.textContent = `剩余 ${it.days_left} 天`;

      const btns = document.createElement("div");
      btns.className = "trash-btns";
      const restoreBtn = document.createElement("button");
      restoreBtn.type = "button";
      restoreBtn.className = "btn btn-xs btn-primary";
      restoreBtn.innerHTML = icon("undo-2", 12) + "<span>还原</span>";
      restoreBtn.addEventListener("click", async () => {
        await apiJson("/api/trash/restore", "POST", { trash_ids: [it.id] });
        toast(`已还原：${it.name}`);
        await Promise.all([refreshHealth(), loadTrash(), revealTreeToPath(state.path)]);
      });

      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "btn btn-xs btn-danger-soft";
      delBtn.textContent = "彻底删除";
      delBtn.addEventListener("click", async () => {
        await apiJson("/api/trash/delete", "POST", { trash_ids: [it.id] });
        toast(`已彻底删除：${it.name}`);
        await Promise.all([refreshHealth(), loadTrash()]);
      });
      btns.append(restoreBtn, delBtn);
      row.append(main, days, btns);
      list.appendChild(row);
    }
  }

  // --- Global Instant Search & AI Multimodal Views ---
  function saveAiReturnSnapshot() {
    if (["ai_search", "ai_similar"].includes(state.view)) return;
    state.aiReturnView = {
      view: state.view,
      path: state.path,
      curAlbumId: state.curAlbumId,
      smartCat: state.smartCat,
    };
  }

  async function returnFromAiView() {
    const snap = state.aiReturnView || { view: "browse", path: "" };
    state.aiReturnView = null;
    state.view = snap.view || "browse";
    state.path = snap.path || "";
    state.curAlbumId = snap.curAlbumId || null;
    state.smartCat = snap.smartCat || null;
    setSelectMode(false);
    updateViewChrome();
    syncUrlHash();
    await reloadCurrentView();
    if (state.view === "browse") await revealTreeToPath(state.path, { expandTarget: false });
  }

  async function openAiTextSearch(query) {
    const q = (query || "").trim();
    if (!q) return;
    userNavigated = true;
    navSeq += 1;
    saveAiReturnSnapshot();
    closeSearchPopover();
    state.view = "ai_search";
    state.aiSearchQuery = q;
    setSelectMode(false);
    updateViewChrome();
    await executeAiTextSearch(q);
  }

  async function executeAiTextSearch(q) {
    thumbLoader.reset();
    state.subdirs = [];
    state.hasMore = false;
    try {
      const res = await apiGet(`/api/ai/search?q=${encodeURIComponent(q)}&media_kind=${encodeURIComponent(state.mediaKind)}&limit=120`);
      state.media = res.media || [];
      state.totalMedia = state.media.length;
      $("#page-title").textContent = `AI 以文搜图：${q}`;
      $("#page-meta").textContent = `共命中 ${state.media.length} 项语义相关内容 · 基于本地 SigLIP 2`;
      renderSubdirs();
      renderMediaGrid(true);
      if (!state.media.length) {
        $("#empty-title").textContent = `未找到与「${q}」高相关的已识别内容`;
        $("#empty-desc").textContent = "请确认已在「系统设置 → 智能识别」下载模型并完成特征索引，或尝试更换关键词。";
      }
    } catch (e) {
      toast(`以文搜图失败：${e.message}`);
    }
  }

  async function openAiSimilarSearch(mediaItem) {
    if (!mediaItem) return;
    saveAiReturnSnapshot();
    if (state.lbOpen) closeLightbox();
    state.view = "ai_similar";
    state.aiSimilarTarget = mediaItem;
    setSelectMode(false);
    updateViewChrome();
    await executeAiSimilarSearch(mediaItem);
  }

  async function executeAiSimilarSearch(mediaItem) {
    thumbLoader.reset();
    state.subdirs = [];
    state.hasMore = false;
    try {
      const res = await apiGet(`/api/ai/similar/${mediaItem.id}?limit=80`);
      state.media = res.media || [];
      state.totalMedia = state.media.length;
      $("#page-title").textContent = `相似照片：${mediaItem.name}`;
      $("#page-meta").textContent = `已从全库特征索引中检索出 ${state.media.length} 项画面相似作品`;
      renderSubdirs();
      renderMediaGrid(true);
    } catch (e) {
      toast(`搜索相似照片失败：${e.message}`);
    }
  }

  async function openDuplicatesView() {
    closeSettingsOverlay();
    await switchView("ai_duplicates");
  }

  async function loadDuplicatesView() {
    thumbLoader.reset();
    state.subdirs = [];
    state.media = [];
    try {
      const res = await apiGet("/api/ai/duplicates?limit=60");
      state.dupGroups = res.groups || [];
      const threshPct = Math.round((res.threshold || 0.96) * 100);
      $("#page-title").textContent = "检查重复";
      $("#page-meta").textContent = `已比对 ${(res.scanned || 0).toLocaleString()} 张已识别照片 · 相似度 ≥ ${threshPct}% · 发现 ${state.dupGroups.length} 组`;
      renderDuplicatesGroups();
    } catch (e) {
      toast(`查重失败：${e.message}`);
    }
  }

  function renderDuplicatesGroups() {
    const wrap = $("#dup-groups");
    wrap.innerHTML = "";
    const groups = state.dupGroups || [];
    $("#empty-state").classList.toggle("hidden", groups.length > 0);
    if (!groups.length) {
      $("#empty-title").textContent = "未发现高度相似照片组";
      $("#empty-desc").textContent = "当前判定阈值下未发现重复画面，可在「智能识别 → 高级设置」中适当降低查重阈值后重试。";
      return;
    }

    const flatMedia = [];
    for (const g of groups) {
      const card = document.createElement("div");
      card.className = "dup-group-card";
      const head = document.createElement("div");
      head.className = "dup-group-head";
      head.innerHTML = `<span class="dup-group-score mono">相似度 ${Math.round((g.score || 0) * 100)}% · 共 ${g.count} 项</span>`;
      const grid = document.createElement("div");
      grid.className = "dup-grid";

      for (const m of g.media || []) {
        const idx = flatMedia.length;
        flatMedia.push(m);
        const item = document.createElement("article");
        item.className = "media-card";
        const box = document.createElement("div");
        box.className = "media-thumb-box";
        const img = document.createElement("img");
        img.className = "media-thumb";
        img.decoding = "async";
        thumbLoader.observe(img, box, m.thumb_sm, `${Math.round(m.mtime || 0)}:${m.size || 0}`);
        box.appendChild(img);

        if (m.writable) {
          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "mini-float-btn del";
          delBtn.style.position = "absolute";
          delBtn.style.right = "7px";
          delBtn.style.top = "7px";
          delBtn.innerHTML = icon("trash-2", 13);
          delBtn.title = "移到回收站";
          delBtn.addEventListener("click", (ev) => {
            ev.stopPropagation();
            handleTrashMedia([m.id]);
          });
          box.appendChild(delBtn);
        }

        const cap = document.createElement("div");
        cap.className = "media-caption mono";
        cap.textContent = `${fmtBytes(m.size)} · ${m.name}`;
        cap.title = `${m.dir_path}/${m.name}`;
        item.append(box, cap);
        item.addEventListener("click", () => {
          state.media = flatMedia;
          state.totalMedia = flatMedia.length;
          openLightbox(idx);
        });
        grid.appendChild(item);
      }
      card.append(head, grid);
      wrap.appendChild(card);
    }
    state.media = flatMedia;
    state.totalMedia = flatMedia.length;
  }

  let searchTimer = null;
  let searchActionItems = [];
  let searchActiveIdx = -1;
  let searchRenderedKey = "";
  let locatedTimer = null;
  let navSeq = 0;
  let userNavigated = false;
  let searchReqSeq = 0;
  let searchAbortController = null;
  let locateScrollToken = 0;

  function setPopoverThumb(img, url) {
    if (!url) return;
    const mem = thumbLoader.getLoadedUrl(url);
    if (mem) {
      img.src = mem;
    } else if (parseBatchThumbUrl(url)) {
      uiThumbLoader.observe(img, null, url);
    } else {
      img.loading = "lazy";
      img.fetchPriority = "low";
      img.src = url;
    }
  }

  function closeSearchPopover() {
    searchReqSeq += 1;
    if (searchAbortController) {
      try { searchAbortController.abort(); } catch (_) {}
      searchAbortController = null;
    }
    const pop = $("#search-popover");
    if (!pop) return;
    pop.classList.add("hidden");
    pop.querySelectorAll("img").forEach((img) => {
      if (!img.complete) img.removeAttribute("src");
    });
  }

  function scrollCardToCenter(card, mediaId) {
    if (!card) return;
    const token = ++locateScrollToken;
    let abortedByUser = false;
    const cancel = () => { abortedByUser = true; };
    window.addEventListener("wheel", cancel, { once: true, passive: true });
    window.addEventListener("touchstart", cancel, { once: true, passive: true });
    window.addEventListener("pointerdown", cancel, { once: true, passive: true });

    const computeTop = () => {
      const rect = card.getBoundingClientRect();
      const navBar = $("#folder-nav-bar");
      const topbar = $(".topbar");
      const stickyBottom =
        navBar && !navBar.classList.contains("hidden")
          ? navBar.getBoundingClientRect().bottom
          : topbar
          ? topbar.getBoundingClientRect().bottom
          : 0;
      const availH = Math.max(200, window.innerHeight - stickyBottom);
      const cardCenterDocY = window.scrollY + rect.top + rect.height / 2;
      return Math.max(0, Math.round(cardCenterDocY - stickyBottom - availH / 2));
    };

    window.scrollTo({ top: computeTop(), behavior: "auto" });
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        window.removeEventListener("wheel", cancel);
        window.removeEventListener("touchstart", cancel);
        window.removeEventListener("pointerdown", cancel);
        if (abortedByUser || token !== locateScrollToken || state.locatedMediaId !== mediaId || !card.isConnected) return;
        const nextTop = computeTop();
        if (Math.abs(window.scrollY - nextTop) > 24) {
          window.scrollTo({ top: nextTop, behavior: "auto" });
        }
      });
    });
  }

  function setSearchActiveIndex(idx, { scroll = true } = {}) {
    if (!searchActionItems.length) {
      searchActiveIdx = -1;
      return;
    }
    const n = searchActionItems.length;
    searchActiveIdx = ((idx % n) + n) % n;
    searchActionItems.forEach((item, i) => {
      item.el.classList.toggle("kb-active", i === searchActiveIdx);
    });
    if (scroll) {
      searchActionItems[searchActiveIdx].el.scrollIntoView({ block: "nearest" });
    }
  }

  function clearLocatedMedia() {
    clearTimeout(locatedTimer);
    locatedTimer = null;
    state.locatedMediaId = null;
    $("#stage")?.classList.remove("has-located-spotlight");
    document.querySelectorAll("#media-grid .media-card.locate-breathing").forEach((c) => {
      c.classList.remove("locate-breathing");
    });
  }

  function setLocatedMedia(mediaId) {
    clearLocatedMedia();
    const card = document.querySelector(`#media-grid .media-card[data-media-id="${mediaId}"]`);
    if (!card) return;
    state.locatedMediaId = mediaId;
    $("#stage")?.classList.add("has-located-spotlight");
    card.classList.add("locate-breathing");
    locatedTimer = setTimeout(() => {
      clearLocatedMedia();
    }, 8000);
  }

  function prioritizeThumbsAroundIndex(centerIdx) {
    if (!state.media.length || centerIdx < 0) return;
    const indices = [centerIdx];
    for (let d = 1; d <= 14; d += 1) {
      if (centerIdx - d >= 0) indices.push(centerIdx - d);
      if (centerIdx + d < state.media.length) indices.push(centerIdx + d);
    }
    const imgs = [];
    const ids = [];
    for (const i of indices) {
      const m = state.media[i];
      if (!m) continue;
      ids.push(m.id);
      const card = document.querySelector(`#media-grid .media-card[data-media-id="${m.id}"]`);
      const img = card ? card.querySelector("img.media-thumb") : null;
      if (img) imgs.push(img);
    }
    if (imgs.length) thumbLoader.prioritizeElements(imgs);
    else thumbLoader.resume();
    if (ids.length) {
      fetch("/api/thumb/prefetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_ids: ids, mode: "sm" }),
      }).catch(() => {});
    }
  }

  async function locateSearchDir(dirPath) {
    closeSearchPopover();
    $("#global-search").blur();
    if (state.treeFilter) {
      state.treeFilter = "";
      if ($("#tree-filter")) $("#tree-filter").value = "";
    }
    await openFolder(dirPath, { restoreScroll: false, flashTree: true });
  }

  async function locateSearchMedia(m, { openNow = false } = {}) {
    closeSearchPopover();
    $("#global-search").blur();
    if (state.mediaKind !== "all" && m.kind !== state.mediaKind) {
      state.mediaKind = "all";
      $$("#media-kind-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.kind === "all"));
    }
    if (state.treeFilter) {
      state.treeFilter = "";
      if ($("#tree-filter")) $("#tree-filter").value = "";
    }
    const wasScanning = !!state.lastHealth?.scan?.running;
    $("#topbar-scan-bar")?.classList.remove("hidden");
    thumbLoader.pause();
    let idx = -1;
    try {
      const ok = await openFolder(m.dir_path, { restoreScroll: false, flashTree: true, locateMediaId: m.id });
      if (!ok) return;
      thumbLoader.pause();
      idx = state.media.findIndex((x) => x.id === m.id);
      let guard = 0;
      while (idx < 0 && state.hasMore && guard < 10) {
        if (state.loadingMore) state.loadingMore = false;
        await loadNextPage();
        idx = state.media.findIndex((x) => x.id === m.id);
        guard += 1;
      }
    } finally {
      if (!wasScanning) $("#topbar-scan-bar")?.classList.add("hidden");
      if (idx < 0) thumbLoader.resume();
    }
    if (idx >= 0) {
      const card = document.querySelector(`#media-grid .media-card[data-media-id="${m.id}"]`);
      if (openNow) {
        clearLocatedMedia();
        prioritizeThumbsAroundIndex(idx);
        openLightbox(idx);
      } else {
        setLocatedMedia(m.id);
        scrollCardToCenter(card, m.id);
        prioritizeThumbsAroundIndex(idx);
        toast(`已定位到「${m.name}」（点击或按 Enter 查看大图）`);
      }
    } else {
      toast("已定位并打开所在目录");
    }
  }

  function applySearchModeUi() {
    const isAi = state.searchMode === "ai";
    $("#btn-search-mode").classList.toggle("ai-on", isAi);
    $("#search-mode-lbl").textContent = isAi ? "AI 搜图" : "文件名";
    $("#global-search").placeholder = isAi
      ? "输入中文或英文描述以文搜图，按 Enter 查看完整结果…"
      : "搜索目录、文件名或标签…（↑↓选择 · Enter直达）";
  }

  function setupSearch() {
    const input = $("#global-search");
    const pop = $("#search-popover");
    applySearchModeUi();

    $("#btn-search-mode").addEventListener("click", () => {
      state.searchMode = state.searchMode === "ai" ? "name" : "ai";
      localStorage.setItem("folio_search_mode", state.searchMode);
      applySearchModeUi();
      persistUiState();
      input.focus();
      if (input.value.trim()) input.dispatchEvent(new Event("input"));
    });

    input.addEventListener("keydown", async (ev) => {
      const popOpen = !pop.classList.contains("hidden");
      if (ev.key === "ArrowDown") {
        if (popOpen && searchActionItems.length) {
          ev.preventDefault();
          setSearchActiveIndex(searchActiveIdx + 1);
        }
        return;
      }
      if (ev.key === "ArrowUp") {
        if (popOpen && searchActionItems.length) {
          ev.preventDefault();
          setSearchActiveIndex(searchActiveIdx - 1);
        }
        return;
      }
      if (ev.key === "Enter" && input.value.trim()) {
        ev.preventDefault();
        clearTimeout(searchTimer);
        const q = input.value.trim();
        if (state.searchMode === "ai") {
          if (popOpen && searchActiveIdx > 0 && searchRenderedKey === `ai:${q}` && searchActionItems[searchActiveIdx]) {
            await searchActionItems[searchActiveIdx].run();
          } else {
            await openAiTextSearch(q);
          }
          return;
        }
        if (!popOpen || searchRenderedKey !== `name:${q}`) {
          const myReq = ++searchReqSeq;
          if (searchAbortController) {
            try { searchAbortController.abort(); } catch (_) {}
          }
          const ctrl = new AbortController();
          searchAbortController = ctrl;
          try {
            const res = await apiGet(`/api/search?q=${encodeURIComponent(q)}&limit=24`, { signal: ctrl.signal });
            if (myReq !== searchReqSeq) return;
            renderSearchPopover(res, q);
          } catch (e) {
            if (e?.name === "AbortError" || myReq !== searchReqSeq) return;
            await openAiTextSearch(q);
            return;
          }
        }
        const chosen = searchActionItems[Math.max(0, searchActiveIdx)];
        if (chosen) await chosen.run();
        else await openAiTextSearch(q);
      }
    });

    input.addEventListener("input", () => {
      clearTimeout(searchTimer);
      const q = input.value.trim();
      if (!q) {
        closeSearchPopover();
        pop.innerHTML = "";
        searchActionItems = [];
        searchActiveIdx = -1;
        searchRenderedKey = "";
        return;
      }
      if (state.searchMode === "ai") {
        searchTimer = setTimeout(async () => {
          const myReq = ++searchReqSeq;
          if (searchAbortController) {
            try { searchAbortController.abort(); } catch (_) {}
          }
          const ctrl = new AbortController();
          searchAbortController = ctrl;
          try {
            const res = await apiGet(`/api/ai/search?q=${encodeURIComponent(q)}&limit=16`, { signal: ctrl.signal });
            if (myReq !== searchReqSeq) return;
            renderAiSearchPopover(q, res.media || []);
          } catch (e) {
            if (e?.name === "AbortError" || myReq !== searchReqSeq) return;
            pop.innerHTML = `<div class="search-group-title">${e.message}</div>`;
            pop.classList.remove("hidden");
          }
        }, 360);
      } else {
        searchTimer = setTimeout(async () => {
          const myReq = ++searchReqSeq;
          if (searchAbortController) {
            try { searchAbortController.abort(); } catch (_) {}
          }
          const ctrl = new AbortController();
          searchAbortController = ctrl;
          try {
            const res = await apiGet(`/api/search?q=${encodeURIComponent(q)}&limit=24`, { signal: ctrl.signal });
            if (myReq !== searchReqSeq) return;
            renderSearchPopover(res, q);
          } catch (e) {
            if (e?.name === "AbortError" || myReq !== searchReqSeq) return;
          }
        }, 160);
      }
    });
    input.addEventListener("focus", () => {
      if (input.value.trim() && pop.innerHTML) pop.classList.remove("hidden");
    });
    document.addEventListener("click", (ev) => {
      if (!$("#search-shell").contains(ev.target)) closeSearchPopover();
      if (state.locatedMediaId && !ev.target.closest?.(".media-card.locate-breathing") && !$("#search-shell").contains(ev.target)) {
        clearLocatedMedia();
      }
    });
  }

  function renderAiSearchPopover(q, media) {
    const pop = $("#search-popover");
    pop.innerHTML = "";
    searchActionItems = [];
    searchRenderedKey = `ai:${q}`;

    const banner = document.createElement("div");
    banner.className = "search-ai-banner";
    const mainSpan = document.createElement("span");
    mainSpan.className = "search-ai-main";
    const txtSpan = document.createElement("span");
    txtSpan.className = "search-ai-text";
    txtSpan.textContent = `在主画廊查看「${q}」全部 AI 匹配结果`;
    mainSpan.appendChild(txtSpan);
    const kbd = document.createElement("kbd");
    kbd.className = "search-ai-kbd";
    kbd.textContent = "Enter";
    banner.append(mainSpan, kbd);
    const runBanner = () => openAiTextSearch(q);
    banner.addEventListener("click", runBanner);
    pop.appendChild(banner);
    searchActionItems.push({ el: banner, run: runBanner });

    if (!media.length) {
      const empty = document.createElement("div");
      empty.className = "search-group-title";
      empty.textContent = "暂未找到高相关度的已识别画面";
      pop.appendChild(empty);
      setSearchActiveIndex(0, { scroll: false });
      pop.classList.remove("hidden");
      return;
    }

    for (const m of media.slice(0, 12)) {
      const row = document.createElement("div");
      row.className = "search-hit";
      const img = document.createElement("img");
      img.className = "search-hit-thumb";
      setPopoverThumb(img, m.thumb_sm);
      const body = document.createElement("div");
      body.className = "search-hit-body";
      body.innerHTML = `<div class="search-hit-name"></div><div class="search-hit-path mono"></div>`;
      body.children[0].textContent = m.name;
      body.children[1].textContent = m.dir_path;
      const sc = document.createElement("span");
      sc.className = "search-hit-count mono";
      sc.textContent = m.ai_score != null ? `${(m.ai_score * 100).toFixed(1)}%` : "";
      const openBtn = document.createElement("button");
      openBtn.type = "button";
      openBtn.className = "search-hit-open-btn";
      openBtn.innerHTML = icon("eye", 13);
      openBtn.title = "直接全屏查看大图";
      openBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        closeSearchPopover();
        $("#global-search").blur();
        if (state.mediaKind !== "all" && m.kind !== state.mediaKind) {
          state.mediaKind = "all";
          $$("#media-kind-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.kind === "all"));
        }
        await openAiTextSearch(q);
        const idx = state.media.findIndex((x) => x.id === m.id);
        if (idx >= 0) {
          prioritizeThumbsAroundIndex(idx);
          openLightbox(idx);
        }
      });
      const k = document.createElement("kbd");
      k.className = "search-hit-kbd";
      k.textContent = "Enter";
      row.append(img, body, sc, openBtn, k);
      const runRow = async () => {
        closeSearchPopover();
        $("#global-search").blur();
        if (state.mediaKind !== "all" && m.kind !== state.mediaKind) {
          state.mediaKind = "all";
          $$("#media-kind-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.kind === "all"));
        }
        await openAiTextSearch(q);
        const idx = state.media.findIndex((x) => x.id === m.id);
        if (idx >= 0) {
          const card = document.querySelector(`#media-grid .media-card[data-media-id="${m.id}"]`);
          setLocatedMedia(m.id);
          scrollCardToCenter(card, m.id);
          prioritizeThumbsAroundIndex(idx);
          toast(`已定位到「${m.name}」（点击或按 Enter 查看大图）`);
        }
      };
      const itemIdx = searchActionItems.length;
      row.addEventListener("mouseenter", () => setSearchActiveIndex(itemIdx, { scroll: false }));
      row.addEventListener("click", runRow);
      pop.appendChild(row);
      searchActionItems.push({ el: row, run: runRow });
    }
    setSearchActiveIndex(0, { scroll: false });
    pop.classList.remove("hidden");
  }

  function renderSearchPopover(res, rawQuery = "") {
    const pop = $("#search-popover");
    pop.innerHTML = "";
    searchActionItems = [];
    searchRenderedKey = `name:${rawQuery}`;

    if (rawQuery) {
      const aiRow = document.createElement("div");
      aiRow.className = "search-ai-banner";
      const mainSpan = document.createElement("span");
      mainSpan.className = "search-ai-main";
      mainSpan.appendChild(document.createRange().createContextualFragment(icon("sparkles", 14)));
      const txtSpan = document.createElement("span");
      txtSpan.className = "search-ai-text";
      txtSpan.textContent = `使用 AI 以文搜图检索「${rawQuery}」`;
      mainSpan.appendChild(txtSpan);
      const kbd = document.createElement("kbd");
      kbd.className = "search-ai-kbd";
      kbd.textContent = "Enter";
      aiRow.append(mainSpan, kbd);
      const runAi = () => openAiTextSearch(rawQuery);
      const aiIdx = searchActionItems.length;
      aiRow.addEventListener("mouseenter", () => setSearchActiveIndex(aiIdx, { scroll: false }));
      aiRow.addEventListener("click", runAi);
      pop.appendChild(aiRow);
      searchActionItems.push({ el: aiRow, run: runAi });
    }
    const dirs = res.dirs || [];
    const media = res.media || [];
    if (!dirs.length && !media.length) {
      const em = document.createElement("div");
      em.className = "search-group-title";
      em.textContent = "未找到精确匹配的文件名，按 Enter 直接用 AI 以文搜图";
      pop.appendChild(em);
      if (searchActionItems.length) setSearchActiveIndex(0, { scroll: false });
      pop.classList.remove("hidden");
      return;
    }
    if (dirs.length) {
      const gt = document.createElement("div");
      gt.className = "search-group-title";
      gt.textContent = `匹配目录 (${dirs.length})`;
      pop.appendChild(gt);
      for (const d of dirs.slice(0, 10)) {
        const row = document.createElement("div");
        row.className = "search-hit";
        const img = document.createElement("img");
        img.className = "search-hit-thumb";
        if (d.covers && d.covers[0]) setPopoverThumb(img, d.covers[0].thumb_sm);
        const body = document.createElement("div");
        body.className = "search-hit-body";
        body.innerHTML = `<div class="search-hit-name"></div><div class="search-hit-path mono"></div>`;
        body.children[0].textContent = d.name;
        body.children[1].textContent = d.path;
        const cnt = document.createElement("span");
        cnt.className = "search-hit-count mono";
        cnt.textContent = `${d.total_images}P · ${d.total_videos}V`;
        const k = document.createElement("kbd");
        k.className = "search-hit-kbd";
        k.textContent = "Enter";
        row.append(img, body, cnt, k);
        const runDir = () => locateSearchDir(d.path);
        const itemIdx = searchActionItems.length;
        row.addEventListener("mouseenter", () => setSearchActiveIndex(itemIdx, { scroll: false }));
        row.addEventListener("click", runDir);
        pop.appendChild(row);
        searchActionItems.push({ el: row, run: runDir });
      }
    }
    if (media.length) {
      const gt = document.createElement("div");
      gt.className = "search-group-title";
      gt.textContent = `匹配文件 / 标签 (${media.length})`;
      pop.appendChild(gt);
      for (const m of media.slice(0, 12)) {
        const row = document.createElement("div");
        row.className = "search-hit";
        const img = document.createElement("img");
        img.className = "search-hit-thumb";
        setPopoverThumb(img, m.thumb_sm);
        const body = document.createElement("div");
        body.className = "search-hit-body";
        body.innerHTML = `<div class="search-hit-name"></div><div class="search-hit-path mono"></div>`;
        body.children[0].textContent = m.name;
        body.children[1].textContent = m.dir_path;
        const openBtn = document.createElement("button");
        openBtn.type = "button";
        openBtn.className = "search-hit-open-btn";
        openBtn.innerHTML = icon("eye", 13);
        openBtn.title = "直接全屏查看大图";
        openBtn.addEventListener("click", (ev) => {
          ev.stopPropagation();
          locateSearchMedia(m, { openNow: true });
        });
        const k = document.createElement("kbd");
        k.className = "search-hit-kbd";
        k.textContent = "Enter";
        row.append(img, body, openBtn, k);
        const runMedia = () => locateSearchMedia(m, { openNow: false });
        const itemIdx = searchActionItems.length;
        row.addEventListener("mouseenter", () => setSearchActiveIndex(itemIdx, { scroll: false }));
        row.addEventListener("click", runMedia);
        pop.appendChild(row);
        searchActionItems.push({ el: row, run: runMedia });
      }
    }
    setSearchActiveIndex(searchActionItems.length > 1 ? 1 : 0, { scroll: false });
    pop.classList.remove("hidden");
  }

  // --- Viewer 1: Windowed-HDR-Safe Lightbox + Custom Video Player ---
  const preloadedUrls = new Set();
  const stripThumbLoader = new ThumbScheduler(isH2OrH3 ? 4 : 2, {
    batchMode: true,
    maxBatchStreams: 1,
    batchSize: 24,
    coalesceMs: 16,
    pruneOffscreen: false,
  });
  let browserPreloadControllers = [];
  let stripState = { mode: "", mediaRef: null, start: 0, end: 0 };

  function abortBrowserPreloads() {
    for (const c of browserPreloadControllers) {
      try {
        c.abort();
      } catch (_) {}
    }
    browserPreloadControllers = [];
  }

  function preloadImage(url) {
    if (!url || preloadedUrls.has(url)) return;
    const ctrl = new AbortController();
    browserPreloadControllers.push(ctrl);
    fetch(url, { signal: ctrl.signal, priority: "low" })
      .then((res) => (res.ok ? res.blob() : null))
      .then((blob) => {
        if (!blob || ctrl.signal.aborted) return;
        if (preloadedUrls.size > 48) preloadedUrls.clear();
        preloadedUrls.add(url);
      })
      .catch(() => {});
  }

  function getDisplayUrl(m, forceRaw = false) {
    if (!m) return "";
    if (m.needs_browser_convert) {
      return (forceRaw || state.lbPreferOriginal || !m.thumb_lg) ? m.raw_url : m.thumb_lg;
    }
    const lim = getRawDirectLimit();
    if (forceRaw || state.lbPreferOriginal || !m.thumb_lg || (m.size && m.size <= lim)) {
      return m.raw_url;
    }
    return m.thumb_lg;
  }

  function preloadNeighbors(centerIdx) {
    abortBrowserPreloads();
    const prefetchIds = [];
    let vidPrefetchCount = 0;
    for (const off of [1, -1, 2, 3]) {
      const nb = state.media[centerIdx + off];
      if (!nb) continue;
      if (nb.kind === "image") {
        prefetchIds.push(nb.id);
      } else if (nb.kind === "video" && vidPrefetchCount < 2) {
        prefetchIds.push(nb.id);
        vidPrefetchCount += 1;
      }
    }
    if (prefetchIds.length) {
      fetch("/api/thumb/prefetch", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_ids: prefetchIds, mode: "auto" }),
      }).catch(() => {});
    }
    for (const off of [1, -1, 2]) {
      const nb = state.media[centerIdx + off];
      if (nb && nb.kind === "image") preloadImage(getDisplayUrl(nb));
    }
  }

  function bumpLbHud() {
    const lb = $("#lightbox");
    lb.classList.remove("hud-idle");
    clearTimeout(state.lbHudTimer);
    if (!state.lbOpen) return;
    if (
      !$("#lb-overflow-menu").classList.contains("hidden") ||
      state.lbInfoOpen ||
      state.lbStripHover ||
      state.lbBoundaryPrompt
    ) {
      return;
    }
    const vidEl = $("#lb-video");
    const isPausedVideo = !vidEl.classList.contains("hidden") && vidEl.paused;
    if (isPausedVideo) return; // Keep HUD & play controls visible while video is paused
    state.lbHudTimer = setTimeout(() => {
      if (
        !state.lbOpen ||
        !$("#lb-overflow-menu").classList.contains("hidden") ||
        state.lbInfoOpen ||
        state.lbStripHover ||
        state.lbBoundaryPrompt
      ) {
        return;
      }
      if (!$("#lb-video").classList.contains("hidden") && $("#lb-video").paused) return;
      lb.classList.add("hud-idle");
    }, 2200);
  }

  function showOsd(text, persistent = false) {
    const osd = $("#vp-osd");
    clearTimeout(state.vpOsdTimer);
    osd.textContent = text;
    osd.classList.remove("hidden");
    if (!persistent) {
      state.vpOsdTimer = setTimeout(() => osd.classList.add("hidden"), 950);
    }
  }

  function hideOsd() {
    clearTimeout(state.vpOsdTimer);
    $("#vp-osd").classList.add("hidden");
  }

  function resetVideoFastForward() {
    clearTimeout(state.vpHoldTimer);
    state.vpHoldTimer = null;
    if (state.vpFastForward) {
      state.vpFastForward = false;
      $("#lb-video").playbackRate = state.vpSavedRate || state.vpSpeed || 1;
      hideOsd();
    }
  }

  function applyPreviewMode() {
    const effMode = pickEnum(state.lbPreviewMode, UI_PREVIEW_MODES, "off");
    const lb = $("#lightbox");
    const strip = $("#lb-strip");
    if (lb) lb.dataset.strip = effMode;
    if (strip) {
      strip.classList.toggle("hidden", effMode === "off");
      strip.classList.toggle("is-bottom", effMode === "bottom");
      strip.classList.toggle("is-left", effMode === "left");
      strip.classList.toggle("is-right", effMode === "right");
    }
    $$(".lb-strip-pos-btn").forEach((btn) => {
      const act = btn.dataset.stripPos === effMode;
      btn.classList.toggle("active", act);
      btn.setAttribute("aria-pressed", String(act));
    });
    renderPreviewStrips();
  }

  function renderPreviewStrips() {
    const effMode = pickEnum(state.lbPreviewMode, UI_PREVIEW_MODES, "off");
    const strip = $("#lb-strip");
    if (!strip) return;

    if (effMode === "off" || !state.media.length) {
      stripThumbLoader.reset();
      strip.innerHTML = "";
      stripState = { mode: "", mediaRef: null, start: 0, end: 0 };
      return;
    }

    const total = state.media.length;
    const maxWin = 160;
    const sameWindow =
      stripState.mode === effMode &&
      stripState.mediaRef === state.media &&
      strip.children.length > 0 &&
      (total <= maxWin || (state.lbIndex >= stripState.start + 6 && state.lbIndex <= stripState.end - 6));

    if (sameWindow) {
      let activeEl = null;
      Array.from(strip.children).forEach((el) => {
        const isAct = Number(el.dataset.idx) === state.lbIndex;
        el.classList.toggle("active", isAct);
        if (isAct) activeEl = el;
      });
      if (activeEl) {
        activeEl.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
      }
      return;
    }

    stripThumbLoader.reset();
    strip.innerHTML = "";

    const winCount = Math.min(total, maxWin);
    let start = Math.max(0, state.lbIndex - Math.floor(winCount / 2));
    if (start + winCount > total) start = Math.max(0, total - winCount);
    const end = Math.min(total, start + winCount);
    stripState = { mode: effMode, mediaRef: state.media, start, end };

    if (stripThumbLoader.io) stripThumbLoader.io.disconnect();
    stripThumbLoader.io = new IntersectionObserver(
      (entries) => {
        for (const ent of entries) {
          if (!ent.isIntersecting) continue;
          const img = ent.target;
          stripThumbLoader.io.unobserve(img);
          if (!img.dataset.src || img.dataset.queued === "1") continue;
          img.dataset.queued = "1";
          stripThumbLoader.queue.push(img);
        }
        stripThumbLoader.pump();
      },
      { root: strip, rootMargin: "160px" }
    );

    const frag = document.createDocumentFragment();
    let activeEl = null;
    for (let idx = start; idx < end; idx += 1) {
      const m = state.media[idx];
      const el = document.createElement("div");
      const isAct = idx === state.lbIndex;
      el.className = "film-item" + (isAct ? " active" : "");
      el.dataset.idx = String(idx);
      const img = document.createElement("img");
      img.decoding = "async";
      const mem = thumbLoader.getLoadedUrl(m.thumb_sm);
      if (mem) {
        img.src = mem;
        img.classList.add("img-fade", "loaded");
      } else {
        stripThumbLoader.observe(img, el, m.thumb_sm, `${Math.round(m.mtime || 0)}:${m.size || 0}`);
      }
      el.appendChild(img);
      el.addEventListener("click", () => {
        if (state.lbOpen) {
          captureCurrentVideoPosition();
          persistUiState();
        }
        const dir = idx > state.lbIndex ? 1 : -1;
        state.lbIndex = idx;
        showLightboxItem(dir);
      });
      if (isAct) activeEl = el;
      frag.appendChild(el);
    }
    strip.appendChild(frag);
    if (activeEl) {
      requestAnimationFrame(() => activeEl.scrollIntoView({ block: "center", inline: "center" }));
    }
  }

  function openLightbox(index) {
    if (!state.media.length) return;
    clearLocatedMedia();
    thumbLoader.pause();
    state.lbIndex = Math.max(0, Math.min(index, state.media.length - 1));
    state.lbOpen = true;
    $("#lightbox").classList.remove("hidden");
    document.body.style.overflow = "hidden";
    showLightboxItem(0);
    bumpLbHud();
  }

  let lbLiveActive = false;
  let lbLiveHoldTimer = null;
  let lbLivePlayingHold = false;

  function stopLightboxLive() {
    clearTimeout(lbLiveHoldTimer);
    lbLiveHoldTimer = null;
    lbLiveActive = false;
    lbLivePlayingHold = false;
    const lv = $("#lb-live-video");
    if (lv) {
      lv.onended = null;
      lv.onerror = null;
      try { lv.pause(); } catch (_) {}
      lv.removeAttribute("src");
      lv.load();
      lv.classList.add("hidden");
    }
    $("#lb-live-btn")?.classList.remove("playing");
  }

  function playLightboxLive(m, { holdMode = false } = {}) {
    if (!m || m.kind !== "image" || !m.is_live || !m.live_video_url || !state.lbOpen) return;
    const lv = $("#lb-live-video");
    if (!lv) return;
    const tok = state.lbLoadToken;
    lbLiveActive = true;
    lbLivePlayingHold = !!holdMode;
    $("#lb-live-btn")?.classList.add("playing");

    let triedTranscode = false;
    lv.loop = !!holdMode;
    lv.muted = false;
    lv.volume = Number.isFinite(state.vpVolume) ? state.vpVolume : 1;
    lv.onended = () => {
      if (state.lbLoadToken !== tok) return;
      if (!holdMode) stopLightboxLive();
    };
    lv.onerror = () => {
      if (state.lbLoadToken !== tok || !lbLiveActive) return;
      if (!triedTranscode && m.live_transcode_url) {
        triedTranscode = true;
        lv.src = m.live_transcode_url;
        lv.play().catch(() => {});
      } else {
        stopLightboxLive();
        toast("实况视频暂时无法解码");
      }
    };
    lv.src = m.live_video_url;
    lv.classList.remove("hidden");
    lv.play().catch(() => {
      if (!lbLiveActive || state.lbLoadToken !== tok) return;
      lv.muted = true;
      lv.play().catch(() => {});
    });
  }

  function closeLightbox() {
    if (state.lbOpen) {
      captureCurrentVideoPosition();
      persistUiState();
    }
    abortBrowserPreloads();
    stripThumbLoader.reset();
    stripState = { mode: "", mediaRef: null, start: 0, end: 0 };
    clearBoundaryPrompt();
    state.lbStripHover = false;
    stopSlideshow();
    stopLightboxLive();
    resetVideoFastForward();
    hideOsd();
    state.lbOpen = false;
    state.lbLoadToken += 1;
    state.vpHasStarted = false;
    clearTimeout(state.lbHudTimer);
    $("#lightbox").classList.remove("is-video");
    $("#lightbox").dataset.strip = "off";
    if (document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
    const imgEl = $("#lb-img");
    imgEl.classList.add("hidden");
    imgEl.removeAttribute("src");
    $("#lb-loading-pill").classList.add("hidden");

    const vid = $("#lb-video");
    vid.pause();
    vid.removeAttribute("src");
    vid.load();
    vid.classList.add("hidden");
    $("#vp-center-play").classList.add("hidden");
    $("#lb-video-bar").classList.add("hidden");

    $("#lb-overflow-menu").classList.add("hidden");
    $("#vp-speed-menu").classList.add("hidden");
    $("#vp-settings-menu").classList.add("hidden");
    $("#lightbox").classList.add("hidden");
    if (!state.readerOpen) document.body.style.overflow = "";
    thumbLoader.resume();
  }

  function resetLbTransform() {
    state.lbZoom = 1;
    state.lbPanX = 0;
    state.lbPanY = 0;
    applyLbTransform();
  }

  function isLbFillMode() {
    return state.lbSessionFitOverride !== null ? state.lbSessionFitOverride : state.lbFitFill;
  }

  function applyLbFitUi() {
    const fill = isLbFillMode();
    $("#lightbox")?.classList.toggle("lb-native-size", !fill);
    const lbl = $("#menu-fit-lbl");
    if (lbl) lbl.textContent = fill ? "切换 1:1 原始像素" : "切换按视口比例铺满";
  }

  function clampLbPan() {
    const stage = $("#lb-stage");
    const img = $("#lb-img");
    if (!stage || !img || state.lbZoom <= 1) {
      state.lbPanX = 0;
      state.lbPanY = 0;
      return;
    }
    const stageW = stage.clientWidth;
    const stageH = stage.clientHeight;
    const natW = img.naturalWidth || img.clientWidth;
    const natH = img.naturalHeight || img.clientHeight;
    if (!stageW || !stageH || !natW || !natH) return;
    const fitScale = isLbFillMode()
      ? Math.min(stageW / natW, stageH / natH)
      : Math.min(1, stageW / natW, stageH / natH);
    const scaledW = natW * fitScale * state.lbZoom;
    const scaledH = natH * fitScale * state.lbZoom;
    const maxPanX = Math.max(0, (scaledW - stageW) / 2);
    const maxPanY = Math.max(0, (scaledH - stageH) / 2);
    state.lbPanX = Math.max(-maxPanX, Math.min(maxPanX, state.lbPanX));
    state.lbPanY = Math.max(-maxPanY, Math.min(maxPanY, state.lbPanY));
  }

  function applyLbTransform() {
    if (state.lbZoom > 1 && lbLiveActive) stopLightboxLive();
    clampLbPan();
    const img = $("#lb-img");
    img.style.transform = `translate3d(${state.lbPanX}px, ${state.lbPanY}px, 0) scale(${state.lbZoom})`;
    img.style.cursor = state.lbZoom > 1 ? "grab" : "zoom-in";
    $("#lb-zoom-btn").innerHTML = icon(state.lbZoom > 1 ? "zoom-out" : "zoom-in", 17);
    if (state.lbOpen && state.lbZoom >= 1.35 && !state.lbViewingOrig) {
      loadOriginalForCurrent();
    }
  }

  function loadOriginalForCurrent() {
    const m = state.media[state.lbIndex];
    if (!m || m.kind !== "image" || state.lbViewingOrig) return;
    state.lbViewingOrig = true;
    const tok = state.lbLoadToken;
    const btn = $("#lb-orig-btn");
    btn.classList.add("active");
    btn.textContent = "原图加载中…";
    $("#lb-loading-pill").textContent = "加载无损原图…";
    $("#lb-loading-pill").classList.remove("hidden");

    const rawImg = new Image();
    rawImg.fetchPriority = "high";
    rawImg.decoding = "async";
    rawImg.onload = () => {
      if (!state.lbOpen || state.lbLoadToken !== tok) return;
      $("#lb-img").src = m.raw_url;
      $("#lb-loading-pill").classList.add("hidden");
      btn.textContent = "已载原图";
    };
    rawImg.onerror = () => {
      if (state.lbLoadToken === tok) {
        $("#lb-loading-pill").classList.add("hidden");
        btn.textContent = `原图 · ${fmtBytes(m.size)}`;
        btn.classList.remove("active");
        state.lbViewingOrig = false;
      }
    };
    rawImg.src = m.raw_url;
  }

  function updateVideoPlayerUi(m) {
    const vidEl = $("#lb-video");
    const dur = state.lbTranscode && m && m.duration ? Number(m.duration) : (Number.isFinite(vidEl.duration) ? vidEl.duration : Number((m && m.duration) || 0));
    const cur = state.lbTranscode ? Math.min(dur || 0, (state.lbTranscodeSeek || 0) + (vidEl.currentTime || 0)) : (vidEl.currentTime || 0);
    if (!state.vpScrubbing) {
      const pct = dur > 0 ? Math.max(0, Math.min(100, (cur / dur) * 100)) : 0;
      $("#vp-played").style.width = `${pct}%`;
      $("#vp-thumb").style.left = `${pct}%`;
      $("#vp-time").textContent = `${fmtDuration(cur) || "00:00"} / ${fmtDuration(dur) || "00:00"}`;
    }

    let bufPct = 0;
    try {
      if (dur > 0 && vidEl.buffered && vidEl.buffered.length > 0 && !state.lbTranscode) {
        bufPct = Math.min(100, (vidEl.buffered.end(vidEl.buffered.length - 1) / dur) * 100);
      }
    } catch (_) {}
    $("#vp-buffered").style.width = `${bufPct}%`;

    $("#vp-play-btn").innerHTML = icon(vidEl.paused ? "play" : "pause", 16, "icon-filled");
    const muted = vidEl.muted || vidEl.volume === 0;
    $("#vp-vol-btn").innerHTML = icon(muted ? "volume-x" : (vidEl.volume < 0.5 ? "volume-1" : "volume-2"), 16);
    $("#vp-vol-slider").value = muted ? "0" : String(vidEl.volume);
    $("#vp-speed-btn").textContent = `${Number(state.vpSpeed).toFixed(state.vpSpeed % 1 === 0 ? 1 : 2)}x`.replace(/0x$/, "x");
    if (state.vpSpeed === 1) $("#vp-speed-btn").textContent = "1.0x";
    if (state.vpSpeed === 2) $("#vp-speed-btn").textContent = "2.0x";
    if (state.vpSpeed === 3) $("#vp-speed-btn").textContent = "3.0x";

    const h = vidEl.videoHeight || (m && m.height) || 0;
    const rl = videoResLabel(h);
    const rb = $("#vp-res-badge");
    rb.textContent = rl;
    rb.classList.toggle("hidden", !rl);

    $("#vp-autonext").checked = !!state.vpAutoNext;
    $("#vp-mode-native").classList.toggle("active", !state.lbTranscode);
    $("#vp-mode-transcode").classList.toggle("active", !!state.lbTranscode);
    $("#vp-loop-btn").textContent = `单视频循环：${state.vpLoop ? "开" : "关"}`;
    vidEl.loop = !!state.vpLoop && !state.vpAutoNext;
    const fsActive = !!document.fullscreenElement;
    $("#vp-fs-btn").innerHTML = icon(fsActive ? "minimize" : "maximize", 16);
    $("#lb-fullscreen-btn").innerHTML = icon(fsActive ? "minimize" : "maximize", 17);
  }

  function showLightboxItem(direction = 0, { autoPlayVideo = false } = {}) {
    const m = state.media[state.lbIndex];
    if (!m) return;
    stopLightboxLive();
    resetLbTransform();
    resetVideoFastForward();
    hideOsd();
    clearBoundaryPrompt();
    state.lbSessionFitOverride = null;
    applyLbFitUi();
    state.vpHasStarted = !!autoPlayVideo;
    $("#lightbox").classList.toggle("is-video", m.kind === "video");

    const tok = ++state.lbLoadToken;
    const wrap = $("#lb-media-wrap");
    wrap.classList.remove("anim-next", "anim-prev");
    // Only apply slide transform animation to images — NEVER apply CSS transform over <video> (preserves windowed MPO HDR!)
    if (direction !== 0 && m.kind === "image") {
      void wrap.offsetWidth;
      wrap.classList.add(direction > 0 ? "anim-next" : "anim-prev");
    }

    $("#lb-counter").textContent = `${state.lbIndex + 1} / ${state.totalMedia || state.media.length}`;
    const favBtn = $("#lb-fav-btn");
    favBtn.classList.toggle("fav-on", !!m.is_favorite);
    favBtn.innerHTML = icon("star", 17, m.is_favorite ? "icon-filled" : "");
    $("#lb-zoom-btn").classList.toggle("hidden", m.kind !== "image");
    $("#lb-trash-btn").classList.toggle("hidden", !m.writable);
    $("#menu-download").href = `${m.raw_url}?download=1`;
    $("#menu-set-cover").classList.toggle("hidden", state.view !== "browse" || !state.path);
    $("#menu-same-day").classList.toggle("hidden", !m.day_key);
    $("#menu-fit-toggle")?.classList.toggle("hidden", m.kind !== "image");
    $("#menu-transcode").classList.toggle("hidden", m.kind !== "video");
    $("#menu-copy-video-url")?.classList.toggle("hidden", m.kind !== "video");

    const imgEl = $("#lb-img");
    const vidEl = $("#lb-video");
    const vbar = $("#lb-video-bar");
    const loadingPill = $("#lb-loading-pill");

    if (m.kind === "image") {
      $("#lb-live-btn")?.classList.toggle("hidden", !m.is_live);
      vidEl.pause();
      vidEl.removeAttribute("src");
      vidEl.load();
      vidEl.removeAttribute("poster");
      vidEl.classList.add("hidden");
      $("#vp-center-play").classList.add("hidden");
      vbar.classList.add("hidden");

      const targetUrl = getDisplayUrl(m);
      const isOrig = targetUrl === m.raw_url;
      state.lbViewingOrig = isOrig;
      const origBtn = $("#lb-orig-btn");
      const needOrigBtn = m.size && m.size > getRawDirectLimit() && !!m.thumb_lg;
      origBtn.classList.toggle("hidden", !needOrigBtn);
      origBtn.classList.toggle("active", isOrig);
      origBtn.textContent = isOrig ? "已载原图" : `查看原图 · ${fmtBytes(m.size)}`;

      // Claim socket #1 for hero image first; pause strip thumbnails & stale preloads until main image settles
      abortBrowserPreloads();
      stripThumbLoader.pause();

      // Zero stale previous photo: clear immediately and use in-memory grid blob at 0ms (no extra HTTP request)
      imgEl.classList.remove("hidden");
      imgEl.removeAttribute("src");
      const memThumb = thumbLoader.getLoadedUrl(m.thumb_sm);
      if (memThumb) imgEl.src = memThumb;

      loadingPill.textContent = isOrig ? "加载原图…" : "加载高清图…";
      loadingPill.classList.remove("hidden");

      const hi = new Image();
      hi.fetchPriority = "high";
      hi.decoding = "async";
      hi.onload = () => {
        if (!state.lbOpen || state.lbLoadToken !== tok) return;
        imgEl.src = targetUrl;
        loadingPill.classList.add("hidden");
        if (state.lbZoom > 1) applyLbTransform();
        stripThumbLoader.resume();
        preloadNeighbors(state.lbIndex);
      };
      hi.onerror = () => {
        if (state.lbLoadToken === tok) {
          loadingPill.classList.add("hidden");
          stripThumbLoader.resume();
          if (targetUrl !== m.raw_url) imgEl.src = m.raw_url;
        }
      };
      hi.src = targetUrl;
    } else {
      $("#lb-live-btn")?.classList.add("hidden");
      imgEl.classList.add("hidden");
      imgEl.removeAttribute("src");
      $("#lb-orig-btn").classList.add("hidden");
      loadingPill.classList.add("hidden");

      vidEl.classList.remove("hidden");
      vbar.classList.remove("hidden");
      // Reuse cached sm thumbnail to avoid an extra cold HDD ffmpeg seek on thumb_md
      vidEl.poster = thumbLoader.getLoadedUrl(m.thumb_sm) || m.thumb_sm;
      state.lbTranscode = !!m.prefer_transcode;
      state.lbTranscodeMode = "auto";
      state.lbTranscodeSeek = 0;
      const savedVid = state.uiStateEnabled ? state.videoPositions[String(m.id)] : null;
      const resumeSec = savedVid && savedVid.t >= 3 && (!m.duration || savedVid.t < m.duration * 0.95) ? savedVid.t : 0;
      loadLightboxVideo(m, resumeSec, autoPlayVideo);
      preloadNeighbors(state.lbIndex);
      if (resumeSec >= 3) showOsd(`已定位至上次进度 ${fmtDuration(resumeSec)}`);
    }

    applyPreviewMode();
    if (state.lbInfoOpen) populateInfoDrawer(m);
    bumpLbHud();

    if (state.hasMore && !state.loadingMore && state.lbIndex >= state.media.length - 12) {
      loadNextPage();
    }
  }

  function loadLightboxVideo(m, seekSec = 0, autoPlay = false) {
    const vidEl = $("#lb-video");
    vidEl.volume = Number.isFinite(state.vpVolume) ? state.vpVolume : 1;
    if (state.lbTranscode) {
      vidEl.preload = autoPlay ? "auto" : "metadata";
      state.lbTranscodeSeek = Math.max(0, Number(seekSec) || 0);
      const params = new URLSearchParams();
      if (state.lbTranscodeSeek > 0) params.set("t", state.lbTranscodeSeek.toFixed(1));
      if (state.lbTranscodeMode && state.lbTranscodeMode !== "auto") {
        params.set("mode", state.lbTranscodeMode);
      }
      const qs = params.toString();
      vidEl.src = qs ? `${m.transcode_url}?${qs}` : m.transcode_url;
    } else {
      vidEl.preload = "auto";
      state.lbTranscodeSeek = 0;
      vidEl.src = m.raw_url;
      if (seekSec > 0) {
        vidEl.addEventListener("loadedmetadata", () => { vidEl.currentTime = seekSec; }, { once: true });
      }
    }
    vidEl.playbackRate = state.vpSpeed || 1;
    $("#vp-center-play").classList.toggle("hidden", !!autoPlay);
    updateVideoPlayerUi(m);
    if (autoPlay) {
      state.vpHasStarted = true;
      vidEl.play().catch(() => updateVideoPlayerUi(m));
    }
  }

  function clearBoundaryPrompt() {
    if (state.lbBoundaryPrompt && state.lbBoundaryPrompt.timer) {
      clearTimeout(state.lbBoundaryPrompt.timer);
    }
    state.lbBoundaryPrompt = null;
    const el = $("#lb-edge-prompt");
    if (el) {
      el.classList.add("hidden");
      el.innerHTML = "";
    }
  }

  function resetBoundaryPromptTimer() {
    const bp = state.lbBoundaryPrompt;
    if (!bp) return;
    if (bp.timer) clearTimeout(bp.timer);
    if (bp.hovered) {
      bp.timer = null;
      return;
    }
    bp.timer = setTimeout(() => {
      clearBoundaryPrompt();
      bumpLbHud();
    }, 4500);
  }

  function showBoundaryPrompt(dir, targetDir) {
    clearBoundaryPrompt();
    const el = $("#lb-edge-prompt");
    if (!el || !targetDir) return;
    const isNext = dir > 0;
    const covers = targetDir.covers || [];
    if (covers.length && covers[0].thumb_sm) {
      const img = document.createElement("img");
      img.className = "lb-edge-thumb";
      img.decoding = "async";
      img.alt = targetDir.name;
      const mem = thumbLoader.getLoadedUrl(covers[0].thumb_sm);
      if (mem) img.src = mem;
      else uiThumbLoader.observe(img, null, covers[0].thumb_sm);
      el.appendChild(img);
    } else {
      const empty = document.createElement("div");
      empty.className = "lb-edge-thumb-empty";
      empty.innerHTML = icon("folder-open", 18);
      el.appendChild(empty);
    }

    const body = document.createElement("div");
    body.className = "lb-edge-body";
    const kicker = document.createElement("div");
    kicker.className = "lb-edge-kicker";
    kicker.textContent = isNext ? "已到本目录末尾 · 再按 → 确认切换" : "已是本目录首张 · 再按 ← 确认切换";
    const title = document.createElement("div");
    title.className = "lb-edge-title";
    title.textContent = targetDir.name;
    const meta = document.createElement("div");
    meta.className = "lb-edge-meta mono";
    const sib = state.siblings || {};
    const targetIdx = sib.total > 1 ? (isNext ? sib.index + 1 : sib.index - 1) : 0;
    const idxPart = targetIdx > 0 ? `第 ${targetIdx}/${sib.total} 册 · ` : "";
    meta.textContent = `${idxPart}${formatDirBrief(targetDir)}`;
    body.append(kicker, title, meta);

    const cta = document.createElement("span");
    cta.className = "lb-edge-go";
    cta.textContent = isNext ? "下一目录 ›" : "‹ 上一目录";

    const dismiss = document.createElement("button");
    dismiss.type = "button";
    dismiss.className = "lb-edge-close";
    dismiss.title = "取消切换";
    dismiss.setAttribute("aria-label", "取消切换");
    dismiss.innerHTML = icon("x", 14);
    dismiss.addEventListener("click", (ev) => {
      ev.stopPropagation();
      clearBoundaryPrompt();
      bumpLbHud();
    });

    el.append(body, cta, dismiss);
    el.onclick = () => confirmBoundaryJump();
    el.onmouseenter = () => {
      if (state.lbBoundaryPrompt) {
        state.lbBoundaryPrompt.hovered = true;
        resetBoundaryPromptTimer();
      }
    };
    el.onmouseleave = () => {
      if (state.lbBoundaryPrompt) {
        state.lbBoundaryPrompt.hovered = false;
        resetBoundaryPromptTimer();
      }
    };

    state.lbBoundaryPrompt = { dir, target: targetDir, timer: null, hovered: false };
    el.classList.remove("hidden");
    resetBoundaryPromptTimer();
    bumpLbHud();
  }

  async function confirmBoundaryJump() {
    if (state.lbSwitchingDir || !state.lbBoundaryPrompt) return;
    const { dir, target } = state.lbBoundaryPrompt;
    clearBoundaryPrompt();
    captureCurrentVideoPosition();
    stopSlideshow();
    state.lbSwitchingDir = true;
    try {
      await openFolder(target.path, { restoreScroll: false, forceScrollY: 0 });
      if (!state.lbOpen) return;
      if (state.media.length > 0) {
        thumbLoader.pause();
        state.lbIndex = dir > 0 ? 0 : (!state.hasMore ? state.media.length - 1 : 0);
        showLightboxItem(dir);
        showOsd(dir > 0 ? `已切换至下一目录：${target.name}` : `已切换至上一目录：${target.name}`);
        bumpLbHud();
      } else {
        closeLightbox();
        toast(`已进入「${target.name}」（无直接图片或视频）`);
      }
    } catch (e) {
      toast(e.message || "切换目录失败");
    } finally {
      state.lbSwitchingDir = false;
    }
  }

  function stepLightbox(delta, opts = {}) {
    if (!state.media.length || state.lbSwitchingDir) return;
    const nxt = state.lbIndex + delta;
    if (nxt < 0 || nxt >= state.media.length) {
      if (state.lbSlideActive) stopSlideshow();
      if (opts.auto) return;
      if (delta > 0 && state.hasMore) {
        if (!state.loadingMore) loadNextPage();
        showOsd("正在加载本目录后续作品…");
        return;
      }
      if (state.view === "browse" && state.siblings) {
        const dir = delta > 0 ? 1 : -1;
        const target = dir > 0 ? state.siblings.next : state.siblings.prev;
        if (!target) {
          clearBoundaryPrompt();
          showOsd(dir > 0 ? "已到本目录最后一项" : "已是本目录第一项");
          return;
        }
        if (state.lbBoundaryPrompt && state.lbBoundaryPrompt.dir === dir) {
          if (opts.repeat) {
            resetBoundaryPromptTimer();
            return;
          }
          confirmBoundaryJump();
          return;
        }
        showBoundaryPrompt(dir, target);
        return;
      }
      showOsd(delta > 0 ? "已到当前列表最后一项" : "已是当前列表第一项");
      return;
    }
    clearBoundaryPrompt();
    captureCurrentVideoPosition();
    state.lbIndex = nxt;
    showLightboxItem(delta, opts);
    if (state.lbSlideActive) restartSlideshowTick();
  }

  function startSlideshow() {
    state.lbSlideActive = true;
    $("#slideshow-track").classList.remove("hidden");
    $("#lb-slideshow-pill").classList.remove("hidden");
    restartSlideshowTick();
  }

  function restartSlideshowTick() {
    clearTimeout(state.lbSlideTimer);
    const fill = $("#slideshow-fill");
    fill.style.transition = "none";
    fill.style.width = "0%";
    void fill.offsetWidth;
    fill.style.transition = "width 3.5s linear";
    fill.style.width = "100%";
    state.lbSlideTimer = setTimeout(() => stepLightbox(1, { auto: true }), 3500);
  }

  function stopSlideshow() {
    state.lbSlideActive = false;
    clearTimeout(state.lbSlideTimer);
    $("#slideshow-track").classList.add("hidden");
    $("#lb-slideshow-pill").classList.add("hidden");
  }

  // --- Right-Side Auto-Reflow Info Drawer ---
  async function populateInfoDrawer(m) {
    $("#info-date").textContent = fmtDayPretty(m.day_key);
    const dt = new Date(Number(m.mtime) * 1000);
    const pad = (x) => String(x).padStart(2, "0");
    $("#info-time").textContent = `${pad(dt.getHours())}:${pad(dt.getMinutes())}`;

    $("#info-filename").textContent = m.name;
    $("#info-rename-row").classList.add("hidden");
    $("#btn-info-rename").classList.toggle("hidden", !m.writable);

    const specs = [];
    if (m.width && m.height) {
      specs.push(`${((m.width * m.height) / 1_000_000).toFixed(1)}MP`);
      specs.push(`${m.width} × ${m.height}`);
    }
    specs.push(fmtBytes(m.size));
    if (m.duration) specs.push(fmtDuration(m.duration));
    if (m.codec) specs.push(m.codec.toUpperCase());
    if (m.is_live) specs.push(m.live_type === "apple" ? "LIVE (Apple)" : "LIVE (动态照片)");
    $("#info-specs").textContent = specs.join(" · ");

    const pl = $("#info-path-links");
    pl.innerHTML = "";
    (m.path_segments || []).forEach((seg, idx) => {
      if (idx > 0) {
        const sep = document.createElement("span");
        sep.className = "path-seg-sep";
        sep.textContent = "/";
        pl.appendChild(sep);
      }
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "path-seg-link";
      btn.textContent = seg.name;
      btn.title = `跳转到 ${seg.path}`;
      btn.addEventListener("click", () => {
        closeLightbox();
        openFolder(seg.path);
      });
      pl.appendChild(btn);
    });

    $("#info-exif-box").classList.add("hidden");
    $("#info-exif-box").innerHTML = "";
    $("#btn-load-exif").textContent = "展开查看";

    const locBlock = $("#info-location-block");
    if (locBlock) {
      if (m.gps_lat != null && m.gps_lon != null) {
        locBlock.classList.remove("hidden");
        $("#info-loc-text").textContent = `${m.location_name || "已标记位置"} (${Number(m.gps_lat).toFixed(4)}, ${Number(m.gps_lon).toFixed(4)})`;
      } else {
        locBlock.classList.add("hidden");
      }
    }

    const facesBlock = $("#info-faces-block");
    const facesList = $("#info-faces-list");
    if (facesBlock && facesList) {
      facesBlock.classList.add("hidden");
      facesList.innerHTML = "";
      apiGet(`/api/media/${m.id}/faces`).then((fRes) => {
        const curM = state.media[state.lbIndex];
        if (!curM || curM.id !== m.id) return;
        const fl = fRes.faces || [];
        if (!fl.length) return;
        facesBlock.classList.remove("hidden");
        for (const f of fl) {
          const chip = document.createElement("button");
          chip.type = "button";
          chip.className = "info-face-chip";
          chip.innerHTML = `<img src="${f.thumb_url}" alt="" /><span>${f.person_name || "未聚类"}</span>`;
          if (f.person_id) {
            chip.addEventListener("click", () => {
              closeLightbox();
              state.curPersonId = Number(f.person_id);
              state.view = "people";
              updateViewChrome();
              syncUrlHash();
              loadPeopleView(true);
            });
          }
          facesList.appendChild(chip);
        }
      }).catch(() => {});
    }

    const tagsRes = await apiGet(`/api/media/${m.id}/tags`);
    renderDrawerTags(m.id, tagsRes.tags || []);
  }

  function renderDrawerTags(mediaId, tags) {
    const wrap = $("#info-tags-list");
    wrap.innerHTML = "";
    for (const t of tags) {
      const chip = document.createElement("span");
      chip.className = "tag-chip";
      const sp = document.createElement("span");
      sp.textContent = t;
      const x = document.createElement("button");
      x.type = "button";
      x.innerHTML = icon("x", 11);
      x.addEventListener("click", async () => {
        const res = await apiJson(`/api/media/${mediaId}/tags`, "DELETE", { tag: t });
        renderDrawerTags(mediaId, res.tags || []);
      });
      chip.append(sp, x);
      wrap.appendChild(chip);
    }
  }

  // --- Viewer 2: Seamless Vertical Comic Reader ---
  async function openReader(startIndex = 0) {
    if (!state.media.length) return;
    thumbLoader.pause();
    state.readerOpen = true;
    $("#reader").classList.remove("hidden");
    document.body.style.overflow = "hidden";
    $("#reader-title").textContent = state.curDir ? state.curDir.name : "画册连看";
    applyReaderPrefs();
    renderReaderItems(true);
    const stream = $("#reader-stream");
    const target = stream.children[startIndex];
    if (target) target.scrollIntoView({ block: "start" });
    else $("#reader-scroll").scrollTop = 0;
  }

  function closeReader() {
    state.readerOpen = false;
    if (state.readerObserver) {
      state.readerObserver.disconnect();
      state.readerObserver = null;
    }
    $("#reader-stream").innerHTML = "";
    $("#reader").classList.add("hidden");
    if (!state.lbOpen) {
      document.body.style.overflow = "";
      thumbLoader.resume();
    }
  }

  function applyReaderPrefs() {
    const stream = $("#reader-stream");
    stream.style.setProperty("--reader-max", state.readerWidth);
    stream.classList.toggle("seamless", state.readerSeamless);
    $("#reader-gap-btn").textContent = state.readerSeamless ? "无缝衔接" : "画报留白";
    $$("#reader-width-group .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.width === state.readerWidth));
  }

  function renderReaderItems(reset = true) {
    const stream = $("#reader-stream");
    if (reset) {
      stream.innerHTML = "";
      if (state.readerObserver) state.readerObserver.disconnect();
      state.readerObserver = new IntersectionObserver(
        (entries) => {
          for (const ent of entries) {
            if (!ent.isIntersecting) continue;
            const idx = Number(ent.target.dataset.idx || 0);
            $("#reader-counter").textContent = `${idx + 1} / ${state.totalMedia || state.media.length}`;
            const img = ent.target.querySelector("img[data-raw]");
            if (img && !img.dataset.loaded) {
              img.src = img.dataset.raw;
              img.dataset.loaded = "1";
            }
            for (let k = 1; k <= 2; k += 1) {
              const nb = state.media[idx + k];
              if (nb && nb.kind === "image") preloadImage(getDisplayUrl(nb));
            }
            if (state.hasMore && !state.loadingMore && idx >= state.media.length - 15) {
              loadNextPage().then(() => renderReaderItems(false));
            }
          }
        },
        { root: $("#reader-scroll"), rootMargin: "650px 0px" }
      );
    }
    const startIdx = reset ? 0 : stream.children.length;
    const frag = document.createDocumentFragment();
    for (let i = startIdx; i < state.media.length; i += 1) {
      const m = state.media[i];
      const item = document.createElement("div");
      item.className = "reader-item";
      item.dataset.idx = String(i);
      if (m.kind === "image") {
        const img = document.createElement("img");
        const memThumb = thumbLoader.getLoadedUrl(m.thumb_sm);
        if (memThumb) img.src = memThumb;
        img.dataset.raw = getDisplayUrl(m);
        if (m.width && m.height) img.style.aspectRatio = `${m.width} / ${m.height}`;
        item.appendChild(img);
      } else {
        const vid = document.createElement("video");
        vid.controls = true;
        vid.playsInline = true;
        vid.preload = "none";
        vid.poster = thumbLoader.getLoadedUrl(m.thumb_sm) || m.thumb_sm;
        vid.src = m.prefer_transcode ? m.transcode_url : m.raw_url;
        vid.addEventListener("error", () => {
          if (vid.src.indexOf("/api/transcode/") === -1) vid.src = m.transcode_url;
        });
        const vbar = document.createElement("div");
        vbar.className = "reader-video-bar mono";
        const vn = document.createElement("span");
        vn.textContent = m.name;
        const vd = document.createElement("span");
        vd.textContent = fmtDuration(m.duration) || "VIDEO";
        vbar.append(vn, vd);
        item.append(vid, vbar);
      }
      frag.appendChild(item);
      state.readerObserver.observe(item);
    }
    stream.appendChild(frag);
    const readerEnd = $("#reader-end");
    readerEnd.innerHTML = "";
    const endLabel = document.createElement("div");
    endLabel.textContent = state.hasMore ? "正在加载后续作品…" : `— 全套共 ${state.totalMedia || state.media.length} 项 —`;
    readerEnd.appendChild(endLabel);
    if (!state.hasMore && state.view === "browse" && state.siblings && state.siblings.next) {
      const nextDir = state.siblings.next;
      const nextBtn = document.createElement("button");
      nextBtn.type = "button";
      nextBtn.className = "btn btn-sm btn-primary reader-next-btn";
      const lbl = document.createElement("span");
      lbl.textContent = `继续连看下一目录：${nextDir.name}`;
      nextBtn.appendChild(lbl);
      nextBtn.insertAdjacentHTML("beforeend", icon("chevron-right", 14));
      nextBtn.addEventListener("click", async () => {
        closeReader();
        await openSiblingDir(nextDir, { reopenReader: true });
      });
      readerEnd.appendChild(nextBtn);
    }
  }

  // --- Pagination & Mobile Overlays ---
  async function loadNextPage() {
    if (!state.hasMore || state.loadingMore) return;
    state.loadingMore = true;
    try {
      state.page += 1;
      if (state.view === "browse") await loadBrowse(state.path, false);
      else if (state.view === "timeline") await loadTimeline(false);
      else if (state.view === "recent") await loadRecent(false);
      else if (state.view === "albums" && state.curAlbumId) await loadAlbumsView(false);
      else if (state.view === "people" && state.curPersonId) await loadPeopleView(false);
      else if (state.view === "map") await loadMapMedia(false);
      else if (state.view === "smart" && state.smartCat) await loadSmartView(false);
      if (state.lbOpen) renderPreviewStrips();
    } finally {
      state.loadingMore = false;
    }
  }

  function closeMobileNav() {
    $("#app-shell").classList.remove("nav-mobile-open");
    $("#nav-backdrop").classList.add("hidden");
  }

  function closeMobileTree() {
    $("#workspace").classList.remove("rail-mobile-open");
    $("#tree-backdrop").classList.add("hidden");
  }

  function applyDesktopNavCollapsed() {
    $("#app-shell").classList.toggle("nav-collapsed", !!state.navCollapsed);
    $("#btn-toggle-nav").classList.toggle("active-toggle", !isMobile() && !state.navCollapsed);
    const cbtn = $("#btn-collapse-nav");
    if (cbtn) {
      const icoEl = cbtn.querySelector(".nav-collapse-ico");
      if (icoEl) icoEl.innerHTML = icon(state.navCollapsed ? "panel-left-open" : "panel-left-close", 16);
      cbtn.title = state.navCollapsed ? "展开左侧导航栏" : "收起为图标栏";
      cbtn.setAttribute("aria-label", state.navCollapsed ? "展开左侧导航栏" : "收起左侧导航栏");
    }
  }

  function togglePrimaryNav() {
    if (isMobile()) {
      const opening = !$("#app-shell").classList.contains("nav-mobile-open");
      $("#app-shell").classList.toggle("nav-mobile-open", opening);
      $("#nav-backdrop").classList.toggle("hidden", !opening);
    } else {
      state.navCollapsed = !state.navCollapsed;
      localStorage.setItem("folio_nav_collapsed", state.navCollapsed ? "1" : "0");
      applyDesktopNavCollapsed();
      persistUiState();
    }
  }

  function bindEvents() {
    $$("[data-close]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.close));
    });

    $("#btn-toggle-nav").addEventListener("click", togglePrimaryNav);
    $("#btn-collapse-nav").addEventListener("click", togglePrimaryNav);
    $("#nav-backdrop").addEventListener("click", closeMobileNav);

    $("#btn-toggle-tree").addEventListener("click", () => {
      const ws = $("#workspace");
      if (isMobile()) {
        const opening = !ws.classList.contains("rail-mobile-open");
        ws.classList.toggle("rail-mobile-open", opening);
        $("#tree-backdrop").classList.toggle("hidden", !opening);
      } else {
        const collapsed = ws.classList.toggle("rail-collapsed");
        state.treeCollapsed = collapsed;
        $("#btn-toggle-tree").classList.toggle("active-toggle", !collapsed);
        persistUiState();
      }
    });
    $("#tree-backdrop").addEventListener("click", closeMobileTree);
    $("#tree-filter").addEventListener("input", (e) => {
      state.treeFilter = e.target.value || "";
      renderTree();
      debouncedPersistUiState(300);
    });
    $("#tree-filter").addEventListener("keydown", async (e) => {
      if (e.key !== "Enter") return;
      const rows = Array.from(document.querySelectorAll("#tree-root .tree-row[data-path]"));
      const firstMatch = rows.find((r) => (r.dataset.path || "") !== "");
      if (firstMatch) {
        e.preventDefault();
        await openFolder(firstMatch.dataset.path, { restoreScroll: false, flashTree: true });
      }
    });
    $("#tree-sort-select").addEventListener("change", async (e) => {
      state.treeSort = pickEnum(e.target.value, UI_SORTS, "name");
      localStorage.setItem("folio_tree_sort", state.treeSort);
      syncTreeSortUi();
      await reloadExpandedTree();
      persistUiState();
    });
    $("#btn-tree-sort-order").addEventListener("click", async () => {
      state.treeOrder = state.treeOrder === "asc" ? "desc" : "asc";
      localStorage.setItem("folio_tree_order", state.treeOrder);
      syncTreeSortUi();
      await reloadExpandedTree();
      persistUiState();
    });
    $("#btn-tree-locate")?.addEventListener("click", async () => {
      await revealTreeToPath(state.path, { expandTarget: false, scrollToActive: true, forceScroll: true, flash: true });
    });
    $("#btn-tree-collapse-branch")?.addEventListener("click", () => {
      let target = "";
      if (state.path && state.treeExpanded.has(state.path)) {
        target = state.path;
      } else if (state.path) {
        let cur = state.path;
        while (cur.includes("/")) {
          const idx = cur.lastIndexOf("/");
          cur = idx > 0 ? cur.slice(0, idx) : "";
          if (cur && state.treeExpanded.has(cur)) {
            target = cur;
            break;
          }
        }
      }
      if (!target) {
        toast("当前目录已处于最顶层收起状态");
        return;
      }
      state.treeExpanded.delete(target);
      renderTree({ anchorPath: target, anchorMode: "top", anchorOffset: 8, flashAnchor: true });
      persistUiState();
    });
    $("#btn-tree-sticky-jump")?.addEventListener("click", () => {
      const p = $("#tree-sticky-bar")?.dataset.path;
      if (p) scrollTreeRowIntoView(p, { smooth: true, force: true, align: "top", flash: true });
    });
    $("#btn-tree-sticky-fold")?.addEventListener("click", () => {
      const p = $("#tree-sticky-bar")?.dataset.path;
      if (!p) return;
      state.treeExpanded.delete(p);
      renderTree({ anchorPath: p, anchorMode: "top", anchorOffset: 8, flashAnchor: true });
      persistUiState();
    });
    $("#btn-tree-top")?.addEventListener("click", () => {
      $("#tree-root")?.scrollTo({ top: 0, behavior: "smooth" });
    });
    $("#btn-scroll-top")?.addEventListener("click", () => {
      window.scrollTo({ top: 0, behavior: "smooth" });
    });
    $("#btn-tree-collapse-all").addEventListener("click", () => {
      state.treeExpanded.clear();
      state.treeExpanded.add("");
      renderTree({ anchorPath: "", anchorMode: "top", anchorOffset: 0 });
      persistUiState();
      toast("已收起全部目录");
    });

    // Resizable folder tree & album tree width (drag + dblclick reset + persisted)
    const bindTreeResizer = (resizerEl, railEl) => {
      if (!resizerEl || !railEl) return;
      let dragging = false;
      let startX = 0;
      let startW = 256;
      resizerEl.addEventListener("pointerdown", (ev) => {
        if (isMobile()) return;
        ev.preventDefault();
        dragging = true;
        startX = ev.clientX;
        startW = railEl.getBoundingClientRect().width || state.treeWidth || 256;
        resizerEl.classList.add("dragging");
        document.body.classList.add("resizing-tree");
      });
      window.addEventListener("pointermove", (ev) => {
        if (!dragging) return;
        const w = Math.round(Math.max(180, Math.min(540, startW + (ev.clientX - startX))));
        document.documentElement.style.setProperty("--rail-w", `${w}px`);
      });
      window.addEventListener("pointerup", () => {
        if (!dragging) return;
        dragging = false;
        resizerEl.classList.remove("dragging");
        document.body.classList.remove("resizing-tree");
        const finalW = clampTreeWidth(railEl.getBoundingClientRect().width || state.treeWidth || 256);
        state.treeWidth = finalW;
        localStorage.setItem("folio_tree_width", String(finalW));
        persistUiState();
      });
      resizerEl.addEventListener("dblclick", () => {
        state.treeWidth = 256;
        document.documentElement.style.setProperty("--rail-w", "256px");
        localStorage.setItem("folio_tree_width", "256");
        persistUiState();
      });
    };
    bindTreeResizer($("#tree-resizer"), $("#tree-rail"));
    bindTreeResizer($("#album-tree-resizer"), $("#album-tree-rail"));
    $("#album-tree-filter")?.addEventListener("input", (e) => {
      state.albumTreeFilter = e.target.value || "";
      renderAlbumTree();
    });

    $("#brand-home").addEventListener("click", (ev) => {
      ev.preventDefault();
      openFolder("", { restoreScroll: false, forceScrollY: 0 });
    });

    $$(".nav-item").forEach((tab) => {
      tab.addEventListener("click", () => switchView(tab.dataset.view));
    });

    $("#btn-lucky").addEventListener("click", async () => {
      try {
        const baseScope = state.luckyScope !== null
          ? state.luckyScope
          : (state.view === "browse" ? state.path : "");
        state.luckyScope = baseScope;
        const exclude = state.view === "browse" ? (state.path || "") : "";
        const qs = new URLSearchParams();
        if (baseScope) qs.set("scope", baseScope);
        if (exclude) qs.set("exclude", exclude);
        const res = await apiGet(`/api/random-album?${qs.toString()}`);
        if (res.directory) {
          toast(`随机抽中：${res.directory.name}`);
          await openFolder(res.directory.path, { fromLucky: true });
        }
      } catch (e) {
        toast(e.message);
      }
    });

    $("#btn-theme-quick")?.addEventListener("click", () => {
      const next = resolveEffectiveTheme(state.theme) === "dark" ? "light" : "dark";
      state.theme = next;
      localStorage.setItem("folio_theme", next);
      applyAppearanceUi();
      persistUiState();
      toast(next === "dark" ? "已切换为深色主题" : "已切换为浅色主题");
    });

    if (window.matchMedia) {
      const mql = window.matchMedia("(prefers-color-scheme: dark)");
      const onSysTheme = () => {
        if (state.theme === "auto") applyAppearanceUi();
      };
      if (mql.addEventListener) mql.addEventListener("change", onSysTheme);
      else if (mql.addListener) mql.addListener(onSysTheme);
    }

    $$("#pref-theme-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.theme = pickEnum(b.dataset.themeVal, UI_THEMES, "light");
        localStorage.setItem("folio_theme", state.theme);
        applyAppearanceUi();
        persistUiState();
      });
    });
    $$("#pref-accent-group .accent-swatch").forEach((b) => {
      b.addEventListener("click", () => {
        state.accent = pickEnum(b.dataset.accentVal, UI_ACCENTS, "cobalt");
        localStorage.setItem("folio_accent", state.accent);
        applyAppearanceUi();
        persistUiState();
      });
    });
    $$("#pref-font-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.font = pickEnum(b.dataset.fontVal, UI_FONTS, "editorial");
        localStorage.setItem("folio_font", state.font);
        applyAppearanceUi();
        persistUiState();
      });
    });
    $$("#pref-density-group .seg-btn").forEach((b) => {
      b.addEventListener("click", () => {
        state.density = pickEnum(b.dataset.densityVal, UI_DENSITIES, "comfortable");
        localStorage.setItem("folio_density", state.density);
        applyAppearanceUi();
        applyGridSize();
        persistUiState();
      });
    });

    // Settings overlay
    $("#btn-open-settings").addEventListener("click", () => openSettingsOverlay("libraries"));
    $("#btn-close-settings").addEventListener("click", closeSettingsOverlay);
    $("#settings-overlay").addEventListener("click", (ev) => {
      if (ev.target === $("#settings-overlay")) closeSettingsOverlay();
    });
    $$(".settings-tab").forEach((t) => {
      t.addEventListener("click", () => switchSettingsTab(t.dataset.stab));
    });
    $("#btn-warmup-toggle")?.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/warmup/toggle", "POST", {});
        if (state.lastHealth) state.lastHealth.warmup = res.warmup;
        updateScanPill(state.lastHealth && state.lastHealth.scan, state.lastHealth && state.lastHealth.stats, res.warmup);
        renderSettingsStorage();
        toast(res.warmup && res.warmup.paused ? "已暂停后台缩略图预热" : "已恢复后台缩略图预热");
      } catch (e) {
        toast(e.message);
      }
    });

    $("#ui-state-enabled-switch").addEventListener("change", async (e) => {
      const want = !!e.target.checked;
      try {
        const res = await apiJson("/api/ui-state/settings", "PATCH", { enabled: want });
        state.uiStateEnabled = !!res.enabled;
        localStorage.setItem(UI_STATE_ENABLED_KEY, state.uiStateEnabled ? "1" : "0");
        if (state.uiStateEnabled) {
          lastSavedUiContentStr = "";
          persistUiState({ immediateServer: true });
          toast("已启用浏览位置与状态缓存");
        } else {
          clearTimeout(uiDebounceTimer);
          clearTimeout(uiServerSyncTimer);
          uiDebounceTimer = null;
          uiServerSyncTimer = null;
          uiStateInputDirty = false;
          uiStateServerDirty = false;
          clearLocalUiState();
          toast("已关闭浏览位置缓存（下次刷新将打开默认首页）");
        }
        renderUiCacheCard();
      } catch (err) {
        e.target.checked = !!state.uiStateEnabled;
        toast(err.message);
      }
    });

    $("#btn-ui-state-clear").addEventListener("click", async () => {
      try {
        await apiReq("/api/ui-state", { method: "DELETE" });
        clearTimeout(uiDebounceTimer);
        clearTimeout(uiServerSyncTimer);
        uiDebounceTimer = null;
        uiServerSyncTimer = null;
        uiStateInputDirty = false;
        uiStateServerDirty = false;
        lastSavedUiSnapshot = null;
        lastSavedUiContentStr = "";
        clearLocalUiState();
        state.viewScrolls = { browse: 0, timeline: 0, favorites: 0, recent: 0, albums: 0, smart: 0, ai_duplicates: 0, trash: 0 };
        state.viewPages = { timeline: 1, recent: 1, albums: 1, smart: 1 };
        state.folderScrolls = {};
        state.videoPositions = {};
        state.treeScrollTop = 0;
        state.treeScrollLeft = 0;
        renderUiCacheCard();
        toast("已清除本地与服务端位置缓存");
      } catch (err) {
        toast(err.message);
      }
    });

    $("#pref-lb-paper")?.addEventListener("change", (e) => {
      state.lbPaper = e.target.value === "paper";
      $("#lightbox")?.classList.toggle("paper", !!state.lbPaper);
      persistUiState();
      toast(state.lbPaper ? "看图背景已设为画纸浅底" : "看图背景已设为纯黑影院");
    });
    $("#pref-lb-fit-fill")?.addEventListener("change", (e) => {
      state.lbFitFill = e.target.value !== "native";
      state.lbSessionFitOverride = null;
      localStorage.setItem("folio_lb_fit_fill", state.lbFitFill ? "1" : "0");
      applyLbFitUi();
      persistUiState();
      toast(state.lbFitFill ? "低分辨率图将按视口比例铺满" : "低分辨率图将按 1:1 原始像素显示");
    });
    $("#pref-vp-autonext")?.addEventListener("change", (e) => {
      state.vpAutoNext = !!e.target.checked;
      localStorage.setItem("folio_autonext", state.vpAutoNext ? "1" : "0");
      if ($("#vp-autonext")) $("#vp-autonext").checked = state.vpAutoNext;
      persistUiState();
    });
    $("#pref-strip-pos")?.addEventListener("change", (e) => {
      const next = pickEnum(e.target.value, UI_PREVIEW_MODES, "off");
      state.lbPreviewMode = next;
      localStorage.setItem("folio_preview_mode", next);
      if (next !== "off") {
        state.lbLastPreviewPos = next;
        localStorage.setItem("folio_last_preview_pos", next);
      }
      applyPreviewMode();
      persistUiState();
    });
    $("#btn-pref-grid-reset")?.addEventListener("click", () => {
      state.gridSize = 180;
      localStorage.setItem("folio_grid_size", "180");
      applyGridSize();
      debouncedPersistUiState(250);
      toast("已恢复默认卡片大小");
    });

    const saveCachePolicy = async () => {
      try {
        const rawMb = Number($("#cache-raw-direct")?.value ?? 8);
        updateCacheStrategyHint(rawMb);
        const res = await apiJson("/api/cache/config", "PATCH", {
          raw_direct_mb: rawMb,
          ram_cache_mb: Number($("#cache-ram-limit")?.value ?? 512),
          thumb_workers: Number($("#cache-thumb-workers")?.value ?? 4),
        });
        if (state.lastHealth) state.lastHealth.cache = res.cache;
        renderSettingsStorage();
        toast("内存热缓存与多线程配置已保存并立即生效");
      } catch (err) {
        toast(err.message);
      }
    };
    [$("#cache-raw-direct"), $("#cache-ram-limit"), $("#cache-thumb-workers")].forEach((el) => {
      if (el) el.addEventListener("change", saveCachePolicy);
    });
    $("#btn-clear-ram-cache")?.addEventListener("click", async () => {
      try {
        sharedThumbStore.clear();
        await thumbDiskCache.clear();
        const res = await apiJson("/api/cache/clear-ram", "POST", {});
        if (state.lastHealth) state.lastHealth.cache = res.cache;
        renderSettingsStorage();
        const totalFreed = (res.ram_freed_bytes || 0) + (res.disk_freed_bytes || 0);
        toast(`已释放内存 ${fmtBytes(res.ram_freed_bytes || 0)}，清理磁盘残留 ${fmtBytes(res.disk_freed_bytes || 0)}（共 ${fmtBytes(totalFreed)}）`);
      } catch (err) {
        toast(err.message);
      }
    });

    const lbStripEl = $("#lb-strip");
    lbStripEl?.addEventListener("wheel", (ev) => {
      ev.stopPropagation();
      if (state.lbPreviewMode === "bottom" && Math.abs(ev.deltaY) > Math.abs(ev.deltaX)) {
        ev.preventDefault();
        lbStripEl.scrollLeft += ev.deltaY;
      }
    }, { passive: false });
    lbStripEl?.addEventListener("mouseenter", () => {
      state.lbStripHover = true;
      bumpLbHud();
    });
    lbStripEl?.addEventListener("mouseleave", () => {
      state.lbStripHover = false;
      bumpLbHud();
    });

    // Task Queue & Schedule bindings
    $("#sched-mode").addEventListener("change", syncSchedInputsVisibility);
    const saveSchedule = async () => {
      try {
        const mode = $("#sched-mode").value;
        await apiJson("/api/tasks/schedule", "PATCH", {
          mode,
          enabled: mode !== "off",
          daily_time: $("#sched-time").value || "03:00",
          interval_hours: Number($("#sched-hours").value || 12),
          daily_scan_mode: $("#sched-daily-mode") ? $("#sched-daily-mode").value : "deep",
          auto_thumb_sm: $("#pipe-thumb-sm").checked,
          auto_thumb_lg: $("#pipe-thumb-lg") ? $("#pipe-thumb-lg").checked : false,
          auto_meta: $("#pipe-meta") ? $("#pipe-meta").checked : true,
          auto_ai: $("#pipe-ai").checked,
        });
        toast("定时扫描与流水线配置已保存");
        await Promise.all([renderTasksPane(true), refreshHealth()]);
      } catch (e) {
        toast(e.message);
      }
    };
    $("#btn-save-sched").addEventListener("click", saveSchedule);
    [$("#pipe-thumb-sm"), $("#pipe-thumb-lg"), $("#pipe-meta"), $("#pipe-ai")].filter(Boolean).forEach((el) => {
      el.addEventListener("change", saveSchedule);
    });
    const saveWatcherConfig = async () => {
      try {
        const res = await apiJson("/api/watcher/config", "PATCH", {
          enabled: $("#watcher-enabled").checked,
          debounce_sec: Number($("#watcher-debounce").value || 3),
        });
        renderWatcherCard(res, true);
        toast(res.enabled ? "实时目录监听配置已更新" : "已关闭实时目录监听");
      } catch (e) {
        toast(e.message);
      }
    };
    $("#watcher-enabled")?.addEventListener("change", saveWatcherConfig);
    $("#watcher-debounce")?.addEventListener("change", saveWatcherConfig);
    $("#btn-watcher-reload")?.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/watcher/reload", "POST", {});
        renderWatcherCard(res, false);
        toast("已重建目录监听列表");
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-tasks-pause").addEventListener("click", async () => {
      const res = await apiJson("/api/tasks/pause", "POST", {});
      toast(res.paused ? "任务队列与后台预热已暂停" : "任务队列与后台预热已恢复");
      await Promise.all([renderTasksPane(false), refreshHealth()]);
    });
    $("#btn-tasks-clear").addEventListener("click", async () => {
      await apiJson("/api/tasks/clear", "POST", {});
      toast("已清理已完成的历史记录");
      renderTasksPane(false);
    });
    const enqueueType = async (jt, label) => {
      await apiJson("/api/tasks/enqueue", "POST", { job_type: jt });
      toast(`已加入任务队列：${label}`);
      renderTasksPane(false);
    };
    $("#btn-enqueue-scan").addEventListener("click", async (ev) => {
      await triggerScan("", ev.currentTarget, "fast");
      renderTasksPane(false);
    });
    $("#btn-enqueue-deep-scan")?.addEventListener("click", async (ev) => {
      await triggerScan("", ev.currentTarget, "deep");
      renderTasksPane(false);
    });
    $("#btn-enqueue-meta")?.addEventListener("click", () => enqueueType("meta_index", "GPS 与实况解析"));
    $("#btn-enqueue-sm").addEventListener("click", () => enqueueType("thumb_sm", "全库缩略图补全"));
    $("#btn-enqueue-lg")?.addEventListener("click", () => enqueueType("thumb_lg", "大图高清缓存"));
    $("#btn-enqueue-ai").addEventListener("click", () => enqueueType("ai_index", "智能识别排队"));

    // AI Smart Recognition Settings Bindings
    $("#ai-enabled-switch").addEventListener("change", async () => {
      await apiJson("/api/ai/config", "PATCH", { enabled: $("#ai-enabled-switch").checked });
      toast($("#ai-enabled-switch").checked ? "已开启智能识别" : "已关闭智能识别");
      renderAiSettingsPane(false);
    });
    $("#ai-video-enhanced").addEventListener("change", async () => {
      await apiJson("/api/ai/config", "PATCH", { video_enhanced: $("#ai-video-enhanced").checked });
      toast($("#ai-video-enhanced").checked ? "已开启视频 4 关键帧增强识别" : "已切回视频封面基础识别");
      renderAiSettingsPane(false);
    });
    $("#btn-ai-download").addEventListener("click", async () => {
      try {
        const mir = $("#ai-dl-mirror")?.value || "auto";
        await apiJson("/api/ai/model/download", "POST", { mirror: mir });
        toast("已开始后台下载 SigLIP 2 多模态模型…");
        renderAiSettingsPane(false);
      } catch (e) {
        toast(`下载启动失败：${e.message}`);
      }
    });
    $("#ai-dl-mirror")?.addEventListener("change", async () => {
      const mir = $("#ai-dl-mirror").value || "auto";
      if ($("#ai-cfg-mirror")) $("#ai-cfg-mirror").value = mir;
      await apiJson("/api/ai/config", "PATCH", { mirror: mir });
      toast("已更新多模态模型默认下载源");
    });
    $("#btn-ai-probe")?.addEventListener("click", () => {
      runModelProbe("ai", "/api/ai/model/probe", "/api/ai/config", "#ai-dl-mirror", "#ai-probe-results", "#btn-ai-probe");
    });
    $("#btn-ai-offline-toggle")?.addEventListener("click", () => {
      $("#ai-offline-box")?.classList.toggle("hidden");
    });
    $("#btn-ai-copy-path")?.addEventListener("click", async () => {
      const p = $("#ai-offline-path")?.textContent || "";
      if (!p || p === "--") return;
      try { await navigator.clipboard.writeText(p); toast(`已复制目录：${p}`); }
      catch (_) { toast(`请手动放入目录：${p}`); }
    });
    $("#btn-ai-recheck")?.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/ai/model/recheck", "POST", {});
        toast(res.model_ready ? "检测成功：多模态模型文件已就绪！" : "仍缺少部分模型文件，请核对上方文件名与体积");
        renderAiSettingsPane(false);
      } catch (e) { toast(e.message); }
    });
    $("#btn-ai-advanced").addEventListener("click", () => {
      $("#ai-advanced-box").classList.toggle("hidden");
    });
    $("#btn-ai-save-cfg").addEventListener("click", async () => {
      try {
        await apiJson("/api/ai/config", "PATCH", {
          threads: Number($("#ai-cfg-threads").value || 4),
          batch_size: Number($("#ai-cfg-batch").value || 8),
          min_score: Number($("#ai-cfg-minscore").value || 0.055),
          cat_threshold: Number($("#ai-cfg-catthresh").value || 0.095),
          dup_threshold: Number($("#ai-cfg-dupthresh").value || 0.96),
          mirror: $("#ai-cfg-mirror").value || "auto",
        });
        toast("智能识别高级参数已保存");
        renderAiSettingsPane(true);
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-ai-index-all").addEventListener("click", async () => {
      try {
        await apiJson("/api/ai/index", "POST", { scope_path: "" });
        toast("已加入任务队列：处理全库未识别照片与视频");
        switchSettingsTab("tasks");
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-ai-index-dir").addEventListener("click", () => {
      openFolderPicker({
        title: "选择要进行智能识别的目录",
        startPath: state.path || "",
        showWritable: false,
        onConfirm: async (chosenPath) => {
          try {
            await apiJson("/api/ai/index", "POST", { scope_path: chosenPath, preempt: true });
            toast(`已插队优先识别：${chosenPath}`);
            switchSettingsTab("tasks");
          } catch (e) {
            toast(e.message);
          }
        },
      });
    });
    $("#btn-ai-enhance-videos").addEventListener("click", async () => {
      try {
        await apiJson("/api/ai/index", "POST", { scope_path: "", only_videos_unenhanced: true });
        toast("已入队补充识别未增强的视频关键帧");
        switchSettingsTab("tasks");
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-ai-classify").addEventListener("click", async () => {
      try {
        toast("正在根据特征库重算智能分类…");
        const res = await apiJson("/api/ai/classify", "POST", {});
        toast(`已更新 ${(res.categories || []).length} 个智能分类`);
        renderAiSettingsPane(false);
        if (state.view === "smart") loadSmartView(true);
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-ai-duplicates").addEventListener("click", () => openDuplicatesView());
    $("#btn-ai-reset").addEventListener("click", () => {
      showTrashConfirm("确定重置全部已生成的智能特征向量与智能分类吗？不会删除原图与缩略图缓存。", async () => {
        await apiJson("/api/ai/reset", "POST", {});
        toast("已清空智能识别特征索引");
        renderAiSettingsPane(false);
      });
    });

    // Face Recognition Settings Bindings
    $("#face-enabled-switch")?.addEventListener("change", async () => {
      await apiJson("/api/faces/config", "PATCH", { enabled: $("#face-enabled-switch").checked });
      renderAiSettingsPane(false);
    });
    const saveFaceThresholds = async () => {
      try {
        await apiJson("/api/faces/config", "PATCH", {
          det_threshold: Number($("#face-cfg-det")?.value ?? 0.5),
          cluster_threshold: Number($("#face-cfg-cluster")?.value ?? 0.45),
        });
        toast("人脸识别阈值已保存");
      } catch (e) {
        toast(e.message);
      }
    };
    $("#face-cfg-det")?.addEventListener("change", saveFaceThresholds);
    $("#face-cfg-cluster")?.addEventListener("change", saveFaceThresholds);
    $("#btn-face-download")?.addEventListener("click", async () => {
      try {
        const mir = $("#face-dl-mirror")?.value || "auto";
        await apiJson("/api/faces/model/download", "POST", { mirror: mir });
        toast("已开始后台下载本地人脸模型 (~15 MB)…");
        renderAiSettingsPane(false);
      } catch (e) {
        toast(`下载启动失败：${e.message}`);
      }
    });
    $("#face-dl-mirror")?.addEventListener("change", async () => {
      const mir = $("#face-dl-mirror").value || "auto";
      await apiJson("/api/faces/config", "PATCH", { mirror: mir });
      toast("已更新人脸模型默认下载源");
    });
    $("#btn-face-probe")?.addEventListener("click", () => {
      runModelProbe("face", "/api/faces/model/probe", "/api/faces/config", "#face-dl-mirror", "#face-probe-results", "#btn-face-probe");
    });
    $("#btn-face-offline-toggle")?.addEventListener("click", () => {
      $("#face-offline-box")?.classList.toggle("hidden");
    });
    $("#btn-face-copy-path")?.addEventListener("click", async () => {
      const p = $("#face-offline-path")?.textContent || "";
      if (!p || p === "--") return;
      try { await navigator.clipboard.writeText(p); toast(`已复制目录：${p}`); }
      catch (_) { toast(`请手动放入目录：${p}`); }
    });
    $("#btn-face-recheck")?.addEventListener("click", async () => {
      try {
        const res = await apiJson("/api/faces/model/recheck", "POST", {});
        toast(res.model_ready ? "检测成功：人脸模型文件已就绪！" : "仍缺少部分人脸模型文件，请核对上方文件名与体积");
        renderAiSettingsPane(false);
      } catch (e) { toast(e.message); }
    });
    $("#btn-face-index")?.addEventListener("click", async () => {
      try {
        await apiJson("/api/faces/index", "POST", { scope_path: "" });
        toast("已加入任务队列：人脸检测与聚类");
        switchSettingsTab("tasks");
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-face-cluster")?.addEventListener("click", async () => {
      try {
        toast("正在重新聚类人物人脸…");
        const res = await apiJson("/api/faces/cluster", "POST", { reset: true });
        toast(`聚类完成：共 ${res.people || 0} 位人物`);
        renderAiSettingsPane(false);
        if (state.view === "people") loadPeopleView(true);
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-face-reset")?.addEventListener("click", () => {
      showTrashConfirm("确定清空所有人脸特征、聚类与人物标签吗？不会影响原图文件。", async () => {
        await apiJson("/api/faces/reset", "POST", {});
        toast("已清空人脸数据");
        renderAiSettingsPane(false);
        if (state.view === "people") loadPeopleView(true);
      });
    });

    // Map View Bindings
    const mapCanvas = $("#map-canvas");
    if (mapCanvas) {
      let dragging = false;
      let moved = false;
      let startX = 0, startY = 0;
      mapCanvas.addEventListener("pointerdown", (ev) => {
        dragging = true;
        moved = false;
        startX = ev.clientX;
        startY = ev.clientY;
        mapCanvas.setPointerCapture(ev.pointerId);
      });
      mapCanvas.addEventListener("pointermove", (ev) => {
        const rect = mapCanvas.getBoundingClientRect();
        const lx = ev.clientX - rect.left;
        const ly = ev.clientY - rect.top;
        if (dragging) {
          const dx = ev.clientX - startX;
          const dy = ev.clientY - startY;
          if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
          startX = ev.clientX;
          startY = ev.clientY;
          const [cx, cy] = _latLonToWorldPx(state.mapCam.lat, state.mapCam.lon, state.mapCam.zoom);
          const [nLat, nLon] = _worldPxToLatLon(cx - dx, cy - dy, state.mapCam.zoom);
          state.mapCam.lat = Math.max(-80, Math.min(80, nLat));
          state.mapCam.lon = Math.max(-179.9, Math.min(179.9, nLon));
          state.mapCam._fitted = true;
          renderMapCanvas();
          return;
        }
        const hit = (state.mapScreenClusters || []).find((c) => Math.hypot(c.sx - lx, c.sy - ly) <= 20);
        const tip = $("#map-hover-tip");
        if (hit && tip) {
          tip.textContent = `${hit.location_name || "坐标区域"} · ${hit.count} 项`;
          tip.style.left = `${hit.sx}px`;
          tip.style.top = `${hit.sy}px`;
          tip.classList.remove("hidden");
        } else {
          tip?.classList.add("hidden");
        }
      });
      mapCanvas.addEventListener("pointerup", (ev) => {
        if (!dragging) return;
        dragging = false;
        if (!moved) {
          const rect = mapCanvas.getBoundingClientRect();
          const lx = ev.clientX - rect.left;
          const ly = ev.clientY - rect.top;
          const hit = (state.mapScreenClusters || []).find((c) => Math.hypot(c.sx - lx, c.sy - ly) <= 22);
          if (hit) {
            state.mapLocation = null;
            state.mapBbox = [hit.minLat - 0.05, hit.maxLat + 0.05, hit.minLon - 0.05, hit.maxLon + 0.05];
            renderMapCanvas();
            loadMapMedia(true);
          }
        }
      });
      mapCanvas.addEventListener("wheel", (ev) => {
        ev.preventDefault();
        const delta = ev.deltaY < 0 ? 0.65 : -0.65;
        state.mapCam.zoom = Math.max(1.5, Math.min(15, state.mapCam.zoom + delta));
        state.mapCam._fitted = true;
        renderMapCanvas();
      }, { passive: false });
      window.addEventListener("resize", () => {
        if (state.view === "map") renderMapCanvas();
      });
    }
    const mapSrcSel = $("#map-source-select");
    if (mapSrcSel) {
      mapSrcSel.value = state.mapSource || "auto";
      mapSrcSel.addEventListener("change", () => {
        state.mapSource = mapSrcSel.value || "auto";
        localStorage.setItem("folio_map_source", state.mapSource);
        if (state.mapSource === "auto") {
          ensureAutoMapSource(true);
        }
        renderMapCanvas();
      });
    }
    $("#btn-map-zoom-in")?.addEventListener("click", () => {
      state.mapCam.zoom = Math.min(15, state.mapCam.zoom + 1);
      state.mapCam._fitted = true;
      renderMapCanvas();
    });
    $("#btn-map-zoom-out")?.addEventListener("click", () => {
      state.mapCam.zoom = Math.max(1.5, state.mapCam.zoom - 1);
      state.mapCam._fitted = true;
      renderMapCanvas();
    });
    $("#btn-map-reset")?.addEventListener("click", () => {
      fitMapToPoints((state.mapSummary && state.mapSummary.points) || [], true);
      state.mapLocation = null;
      state.mapBbox = null;
      syncUrlHash();
      renderMapCanvas();
      loadMapView(false);
    });
    $("#btn-map-clear-filter")?.addEventListener("click", () => {
      state.mapLocation = null;
      state.mapBbox = null;
      syncUrlHash();
      loadMapView(false);
    });
    $("#btn-map-refresh")?.addEventListener("click", () => loadMapView(true));
    $("#btn-map-select")?.addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-map-index")?.addEventListener("click", async () => {
      try {
        await apiJson("/api/map/index", "POST", {});
        toast("已加入任务队列：正在解析存量 GPS 地理位置");
        refreshHealth();
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-info-jump-map")?.addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (!m || m.gps_lat == null || m.gps_lon == null) return;
      closeLightbox();
      state.mapLocation = m.location_name || null;
      state.mapBbox = m.location_name ? null : [m.gps_lat - 0.02, m.gps_lat + 0.02, m.gps_lon - 0.02, m.gps_lon + 0.02];
      state.mapCam = { lat: Number(m.gps_lat), lon: Number(m.gps_lon), zoom: 11, _fitted: true };
      switchView("map", { restoreScroll: false });
    });

    // People Wall Bindings
    $("#btn-people-go-settings")?.addEventListener("click", () => openSettingsOverlay("ai"));
    $("#btn-people-refresh")?.addEventListener("click", () => loadPeopleView(true));
    $("#btn-person-back")?.addEventListener("click", () => {
      setSelectMode(false);
      state.curPersonId = null;
      syncUrlHash();
      updateViewChrome();
      loadPeopleView(true);
    });
    $("#btn-person-select")?.addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-person-rename")?.addEventListener("click", () => {
      if (!state.curPerson) return;
      showPrompt("重命名人物", state.curPerson.name, async (name) => {
        await apiJson(`/api/people/${state.curPerson.id}`, "PATCH", { name });
        toast(`已更名为「${name}」`);
        loadPeopleView(true);
      });
    });
    $("#btn-people-merge-mode")?.addEventListener("click", () => {
      state.peopleMergeMode = true;
      state.peopleMergeSelected.clear();
      toast("请依次点选要合并的多位人物，第一项将作为主保留人物");
      $("#btn-people-merge-mode")?.classList.add("hidden");
      $("#btn-people-merge-confirm")?.classList.remove("hidden");
      $("#btn-people-merge-cancel")?.classList.remove("hidden");
      renderPeopleWall();
    });
    $("#btn-people-merge-cancel")?.addEventListener("click", () => {
      state.peopleMergeMode = false;
      state.peopleMergeSelected.clear();
      loadPeopleView(false);
    });
    $("#btn-people-merge-confirm")?.addEventListener("click", async () => {
      const ids = Array.from(state.peopleMergeSelected);
      if (ids.length < 2) {
        toast("请至少选择 2 位人物再合并");
        return;
      }
      try {
        await apiJson("/api/people/merge", "POST", { target_id: ids[0], source_ids: ids.slice(1) });
        toast(`已合并 ${ids.length} 位人物`);
        state.peopleMergeMode = false;
        state.peopleMergeSelected.clear();
        loadPeopleView(true);
      } catch (e) {
        toast(e.message);
      }
    });

    // Multi-user Auth & Account Bindings
    $("#btn-account-pill")?.addEventListener("click", () => openSettingsOverlay("users"));
    $("#auth-login-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const errBox = $("#auth-err");
      errBox?.classList.add("hidden");
      try {
        const isSetup = !!(state.auth && state.auth.needs_setup);
        const url = isSetup ? "/api/auth/setup" : "/api/auth/login";
        const body = isSetup
          ? {
              username: $("#auth-username").value.trim(),
              display_name: $("#auth-display-name").value.trim(),
              password: $("#auth-password").value,
              enable_auth: true,
            }
          : {
              username: $("#auth-username").value.trim(),
              password: $("#auth-password").value,
            };
        await apiJson(url, "POST", body);
        window.location.reload();
      } catch (e) {
        if (errBox) {
          errBox.textContent = e.message || "登录失败";
          errBox.classList.remove("hidden");
        }
      }
    });
    $("#auth-enabled-switch")?.addEventListener("change", async () => {
      const target = $("#auth-enabled-switch").checked;
      try {
        const res = await apiJson("/api/auth/settings", "PATCH", { enabled: target });
        applyAuthUi(res);
        toast(target ? "已开启多用户登录验证" : "已切回单用户免密模式");
        renderUsersSettingsPane();
      } catch (e) {
        $("#auth-enabled-switch").checked = !target;
        toast(e.message);
      }
    });
    $("#form-inline-admin-setup")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        const res = await apiJson("/api/auth/setup", "POST", {
          username: $("#setup-inline-user").value.trim(),
          display_name: $("#setup-inline-name").value.trim(),
          password: $("#setup-inline-pass").value,
          enable_auth: !!$("#auth-enabled-switch")?.checked,
        });
        applyAuthUi(res);
        toast("管理员账号已创建");
        renderUsersSettingsPane();
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-user-add")?.addEventListener("click", () => openUserModal(null));
    $("#btn-change-my-pw")?.addEventListener("click", () => {
      showPrompt("请输入当前原密码", "", async (oldPw) => {
        showPrompt("请输入新密码（至少 4 位）", "", async (newPw) => {
          try {
            await apiJson("/api/auth/password", "POST", { old_password: oldPw, new_password: newPw });
            toast("密码修改成功");
          } catch (e) {
            toast(e.message);
          }
        });
      });
    });
    $("#user-edit-form")?.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      try {
        const role = $("#um-role").value;
        const perms = [];
        if (role !== "admin") {
          $$(".um-lib-read").forEach((chk) => {
            if (!chk.checked) return;
            const lid = Number(chk.dataset.libId);
            const wChk = $(`.um-lib-write[data-lib-id="${lid}"]`);
            perms.push({ library_id: lid, can_write: !!(wChk && wChk.checked && !wChk.disabled) });
          });
        }
        const payload = {
          display_name: $("#um-display-name").value.trim(),
          role,
          enabled: $("#um-enabled").checked,
          library_permissions: perms,
        };
        const pw = $("#um-password").value;
        if (pw) payload.password = pw;
        if (state.editingUserId) {
          await apiJson(`/api/users/${state.editingUserId}`, "PATCH", payload);
          toast("用户权限已更新");
        } else {
          payload.username = $("#um-username").value.trim();
          await apiJson("/api/users", "POST", payload);
          toast("新用户已创建");
        }
        $("#modal-user-edit").classList.add("hidden");
        renderUsersSettingsPane();
      } catch (e) {
        toast(e.message);
      }
    });

    $("#btn-add-library").addEventListener("click", () => {
      openFolderPicker({
        title: "添加媒体目录到图库",
        startPath: "",
        showWritable: true,
        onConfirm: async (chosenPath) => {
          try {
            const writable = $("#picker-writable").checked;
            const res = await apiJson("/api/libraries", "POST", { path: chosenPath, writable });
            toast(`已添加图库「${res.library.name}」，正在后台扫描…`);
            await Promise.all([renderSettingsLibraries(), refreshHealth()]);
          } catch (e) {
            toast(e.message);
          }
        },
      });
    });

    $("#picker-confirm").addEventListener("click", async () => {
      if (pickerState.continuous && pickerState.mode === "gallery") {
        const curP = pickerState.path;
        if (!curP || !pickerState.onToggleDir) return;
        const linkInfo = pickerState.getLinkState ? pickerState.getLinkState(curP) : { state: "none" };
        if (linkInfo.state === "covered") return;
        await pickerState.onToggleDir({ path: curP, name: curP.split("/").pop() || curP }, linkInfo.state !== "linked");
        return;
      }
      const fn = pickerState.onConfirm;
      const p = pickerState.path;
      closeModal("modal-picker");
      if (fn && p) await fn(p);
    });

    $("#inline-create-album").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const inp = $("#new-album-inline-name");
      const nm = inp.value.trim();
      if (!nm) return;
      const payload = { name: nm, recursive: true };
      if (albumPickSource.mediaIds.length) payload.media_ids = albumPickSource.mediaIds;
      if (albumPickSource.dirPaths.length) payload.dir_paths = albumPickSource.dirPaths;
      const dirCnt = albumPickSource.dirPaths.length;
      const res = await apiJson("/api/albums", "POST", payload);
      inp.value = "";
      closeModal("modal-album-pick");
      if (state.selectMode) setSelectMode(false);
      const addedCnt = res.added ?? albumPickSource.mediaIds.length;
      toast(
        dirCnt > 0
          ? `已创建相册「${res.album.name}」并导入 ${dirCnt} 个文件夹（共 ${addedCnt} 项）`
          : `已创建相册「${res.album.name}」并加入 ${addedCnt} 项`
      );
      if (state.view === "albums") loadAlbumsView(true);
    });

    // Sticky Up button & Sibling Nav & Scans & Dir Actions
    $("#btn-dir-up").addEventListener("click", () => {
      if (!state.curDir || !state.curDir.path) return;
      openFolder(state.curDir.parent_path || "");
    });
    const bindSiblingControl = (btnId, hoverId, getTarget) => {
      const btn = $(btnId);
      const card = $(hoverId);
      if (!btn || !card) return;
      const showCard = () => {
        if (btn.disabled || !card.childElementCount) return;
        card.classList.remove("hidden");
      };
      const hideCard = () => card.classList.add("hidden");
      btn.addEventListener("click", () => {
        const target = getTarget();
        if (target) openSiblingDir(target);
      });
      btn.addEventListener("mouseenter", showCard);
      btn.addEventListener("focus", showCard);
      btn.addEventListener("mouseleave", hideCard);
      btn.addEventListener("blur", hideCard);
    };
    bindSiblingControl("#btn-dir-prev", "#prev-hover-card", () => state.siblings && state.siblings.prev);
    bindSiblingControl("#btn-dir-next", "#next-hover-card", () => state.siblings && state.siblings.next);
    $("#btn-global-scan").addEventListener("click", () => openSettingsOverlay("tasks"));
    $("#btn-scan-dir").addEventListener("click", (ev) => triggerScan(state.path, ev.currentTarget));
    $("#btn-dir-album")?.addEventListener("click", () => {
      if (!state.path) return;
      openAlbumPicker({ dirPath: state.path });
    });
    $("#btn-dir-more")?.addEventListener("click", (ev) => {
      ev.stopPropagation();
      $("#dir-more-menu")?.classList.toggle("hidden");
    });
    document.addEventListener("click", (ev) => {
      const anchor = $("#dir-more-anchor");
      if (anchor && !anchor.contains(ev.target)) $("#dir-more-menu")?.classList.add("hidden");
    });
    $("#btn-dir-ai").addEventListener("click", async () => {
      $("#dir-more-menu")?.classList.add("hidden");
      if (!state.path) return;
      try {
        await apiJson("/api/ai/index", "POST", { scope_path: state.path, preempt: true });
        toast("已插队优先识别当前目录，后台大任务将在完成后自动续跑");
        await refreshHealth();
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-open-reader").addEventListener("click", () => openReader(0));
    $("#btn-dir-fav").addEventListener("click", async () => {
      if (!state.curDir || !state.curDir.path) return;
      const next = !state.curDir.is_favorite;
      await apiJson("/api/favorite/dir", "POST", { path: state.curDir.path, favorite: next });
      state.curDir.is_favorite = next;
      const favBtn = $("#btn-dir-fav");
      favBtn.classList.toggle("btn-fav-active", next);
      favBtn.title = next ? "已收藏（点击取消 · F）" : "收藏当前目录 (F)";
      favBtn.querySelector(".fav-ico").innerHTML = icon("heart", 15, next ? "icon-filled" : "");
      toast(next ? "已收藏当前目录" : "已取消目录收藏");
    });
    $("#btn-dir-rename").addEventListener("click", () => {
      if (!state.curDir) return;
      showPrompt("重命名文件夹", state.curDir.name, async (newName) => {
        const res = await apiJson("/api/dir/rename", "POST", { path: state.curDir.path, new_name: newName });
        toast(`已重命名为：${newName}`);
        state.treeChildren.clear();
        if (res.directory) await openFolder(res.directory.path);
      });
    });
    $("#btn-dir-trash").addEventListener("click", () => {
      $("#dir-more-menu")?.classList.add("hidden");
      if (!state.curDir) return;
      const dp = state.curDir.path;
      const par = state.curDir.parent_path || "";
      showTrashConfirm(`确定将文件夹「${state.curDir.name}」移到回收站吗？删除后将在回收站保留 30 天，期间可还原。`, async () => {
        await apiJson("/api/trash/move", "POST", { dir_path: dp });
        toast("目录已移入回收站");
        state.treeChildren.clear();
        await refreshHealth();
        await openFolder(par);
      });
    });

    // Selection & Batch bar
    $("#btn-select-mode").addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-tl-select").addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-ai-select").addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-ai-back").addEventListener("click", () => returnFromAiView());
    $("#batch-cancel").addEventListener("click", () => setSelectMode(false));
    $("#batch-select-all").addEventListener("click", () => {
      const allDirsSel = state.subdirs.length > 0 && state.subdirs.every((d) => state.selectedDirs.has(d.path));
      const allMediaSel = state.media.length > 0 && state.media.every((m) => state.selectedIds.has(m.id));
      const everythingSelected =
        (state.subdirs.length > 0 || state.media.length > 0) &&
        (state.subdirs.length === 0 || allDirsSel) &&
        (state.media.length === 0 || allMediaSel);
      if (everythingSelected) {
        state.subdirs.forEach((d) => state.selectedDirs.delete(d.path));
        state.media.forEach((m) => state.selectedIds.delete(m.id));
      } else {
        state.subdirs.forEach((d) => state.selectedDirs.add(d.path));
        state.media.forEach((m) => state.selectedIds.add(m.id));
      }
      updateBatchBar();
      rerenderSelectionDecorations();
    });
    $("#batch-add-album").addEventListener("click", () =>
      openAlbumPicker({
        mediaIds: Array.from(state.selectedIds),
        dirPaths: Array.from(state.selectedDirs),
      })
    );
    $("#batch-remove-album")?.addEventListener("click", async () => {
      if (!state.curAlbumId || !state.selectedIds.size) return;
      const ids = Array.from(state.selectedIds);
      try {
        const res = await apiJson(`/api/albums/${state.curAlbumId}/media`, "DELETE", { media_ids: ids });
        invalidateAlbumCache();
        setSelectMode(false);
        toast(`已从相册移出 ${res.removed ?? ids.length} 项（硬盘原文件未删除）`);
        loadAlbumsView(true, { forceRefresh: true });
      } catch (e) {
        toast(e.message);
      }
    });
    $("#batch-move").addEventListener("click", () => handleMoveOrCopy("move", Array.from(state.selectedIds)));
    $("#batch-copy").addEventListener("click", () => handleMoveOrCopy("copy", Array.from(state.selectedIds)));
    $("#batch-trash").addEventListener("click", () => handleTrashMedia(Array.from(state.selectedIds)));

    // Timeline / Albums / Trash buttons
    $("#btn-clear-day").addEventListener("click", () => {
      state.timelineDay = null;
      state.timelineMonth = null;
      syncUrlHash();
      loadTimeline(true);
    });
    $("#btn-favs-select")?.addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-favs-refresh")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.classList.add("btn-scanning");
      const t0 = performance.now();
      try {
        await loadFavoritesView(true);
        const remain = 220 - (performance.now() - t0);
        if (remain > 0) await new Promise((r) => setTimeout(r, remain));
        toast("已刷新收藏列表");
      } catch (e) {
        toast(`刷新失败：${e.message}`);
      } finally {
        btn.classList.remove("btn-scanning");
      }
    });
    $("#btn-smart-back")?.addEventListener("click", () => {
      setSelectMode(false);
      state.smartCat = null;
      syncUrlHash();
      loadSmartView(true);
    });
    $("#btn-smart-select")?.addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-smart-refresh")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.classList.add("btn-scanning");
      const t0 = performance.now();
      try {
        await loadSmartView(true);
        const remain = 220 - (performance.now() - t0);
        if (remain > 0) await new Promise((r) => setTimeout(r, remain));
        toast("已刷新智能分类");
      } catch (e) {
        toast(`刷新失败：${e.message}`);
      } finally {
        btn.classList.remove("btn-scanning");
      }
    });
    $("#btn-dup-refresh")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.classList.add("btn-scanning");
      const t0 = performance.now();
      try {
        await loadDuplicatesView();
        const remain = 220 - (performance.now() - t0);
        if (remain > 0) await new Promise((r) => setTimeout(r, remain));
        toast("已完成相似项查重");
      } finally {
        btn.classList.remove("btn-scanning");
      }
    });
    $("#btn-new-album").addEventListener("click", () => {
      showPrompt("新建相册", "", async (name) => {
        await apiJson("/api/albums", "POST", { name });
        toast(`已创建相册：${name}`);
        loadAlbumsView(true);
      });
    });
    $("#btn-album-back").addEventListener("click", () => {
      setSelectMode(false);
      if (state.albumSourceFilter) {
        exitAlbumSourceFilter();
        return;
      }
      state.curAlbumId = null;
      state.curAlbum = null;
      state.albumSources = [];
      state.albumSourceFilter = null;
      invalidateAlbumCache({ clearAlbum: true });
      syncUrlHash();
      loadAlbumsView(true);
      persistUiState();
    });
    const getPickerLinkState = (dirPath) => {
      const norm = (dirPath || "").replace(/\/+$/, "");
      if (!norm) return { state: "none", source: null, ancestor: "" };
      const exact = state.albumSources.find((s) => s.kind === "linked" && s.dir_path === norm);
      if (exact) return { state: "linked", source: exact, ancestor: "" };
      const anc = state.albumSources.find(
        (s) => s.kind === "linked" && s.recursive && norm.startsWith(s.dir_path + "/")
      );
      if (anc) return { state: "covered", source: anc, ancestor: anc.name || anc.dir_path };
      return { state: "none", source: null, ancestor: "" };
    };

    const pickFolderIntoCurAlbum = async () => {
      if (!state.curAlbumId) return;
      const albName = (state.curAlbum && state.curAlbum.name) || "当前相册";
      try {
        const latest = await apiGet(`/api/albums/${state.curAlbumId}/sources`);
        if (latest.album) state.curAlbum = latest.album;
        if (Array.isArray(latest.sources)) {
          state.albumSources = latest.sources;
          state.albumCache.albumId = Number(state.curAlbumId);
          state.albumCache.sourcesLoaded = true;
        }
      } catch (_) {}

      await openFolderPicker({
        title: `导入文件夹到相册「${albName}」（可连续勾选）`,
        startPath: state.path || "",
        showWritable: false,
        mode: "gallery",
        continuous: true,
        getLinkState: getPickerLinkState,
        getStatusText: () => {
          const linkedCnt = state.albumSources.filter((s) => s.kind === "linked").length;
          const totalItems = state.curAlbum ? state.curAlbum.item_count : 0;
          return `已关联 ${linkedCnt} 个来源 · 相册共 ${totalItems} 项`;
        },
        onToggleDir: async (dirObj, shouldAdd) => {
          const dp = dirObj.path;
          if (!dp || pickerState.busyPaths.has(dp)) return;
          pickerState.busyPaths.add(dp);
          renderGalleryPickerList();
          updatePickerContinuousUI();
          try {
            if (shouldAdd) {
              const res = await apiJson(`/api/albums/${state.curAlbumId}/media`, "POST", {
                dir_path: dp,
                recursive: true,
              });
              if (res.album) state.curAlbum = res.album;
              if (Array.isArray(res.sources)) state.albumSources = res.sources;
              pickerState.sessionAdded += Number(res.added || 0);
              toast(
                res.added > 0
                  ? `已加入「${dirObj.name}」（+${res.added} 项）`
                  : `已关联「${dirObj.name}」`
              );
            } else {
              const link = getPickerLinkState(dp);
              const payload = (link.source && link.source.source_id != null)
                ? { source_id: link.source.source_id, remove_media: true }
                : { dir_path: dp, recursive: true, remove_media: true };
              const res = await apiJson(`/api/albums/${state.curAlbumId}/sources`, "DELETE", payload);
              if (res.album) state.curAlbum = res.album;
              if (Array.isArray(res.sources)) state.albumSources = res.sources;
              pickerState.sessionRemoved += Number(res.removed_media || 0);
              toast(`已取消关联「${dirObj.name}」（移出 ${res.removed_media ?? 0} 项）`);
            }
            // Refresh underlying modals & album grid immediately while keeping picker open (preserve state.albumSources!)
            state.albumCache.albumId = Number(state.curAlbumId);
            state.albumCache.sourcesLoaded = true;
            state.albumCache.allPhotos = null;
            state.albumCache.bySource.clear();
            renderAlbumSourcesBar();
            renderAlbumTree();
            if ($("#modal-album-sources") && !$("#modal-album-sources").classList.contains("hidden")) {
              renderAlbumSourcesModal();
            }
            if (state.albumViewMode === "sources" && !state.albumSourceFilter) {
              renderAlbumViewFromState();
            } else {
              loadAlbumsView(true).catch(() => {});
            }
          } catch (e) {
            toast(e.message);
          } finally {
            pickerState.busyPaths.delete(dp);
            renderGalleryPickerList();
            updatePickerContinuousUI();
          }
        },
      });
    };
    $("#btn-album-add-dir")?.addEventListener("click", pickFolderIntoCurAlbum);
    $("#btn-album-sources")?.addEventListener("click", () => openAlbumSourcesModal());
    $("#btn-album-sources-add")?.addEventListener("click", pickFolderIntoCurAlbum);
    $("#album-sources-search")?.addEventListener("input", (e) => {
      state.albumSourceModalState.query = e.target.value || "";
      renderAlbumSourcesModal();
    });
    $("#album-sources-sort")?.addEventListener("change", (e) => {
      state.albumSourceModalState.sort = e.target.value || "grouped";
      renderAlbumSourcesModal();
    });
    $$("#album-sources-filter-tabs .album-src-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.albumSourceModalState.tab = btn.dataset.srctab || "all";
        renderAlbumSourcesModal();
      });
    });
    $("#btn-album-sources-sel-all")?.addEventListener("click", () => {
      const filtered = _getFilteredModalSources();
      const ms = state.albumSourceModalState;
      const allSel = filtered.length > 0 && filtered.every((s) => ms.selectedKeys.has(_albumSourceKey(s)));
      if (allSel) {
        filtered.forEach((s) => ms.selectedKeys.delete(_albumSourceKey(s)));
      } else {
        filtered.forEach((s) => ms.selectedKeys.add(_albumSourceKey(s)));
      }
      renderAlbumSourcesModal();
    });
    $("#btn-album-sources-batch-rm")?.addEventListener("click", () => {
      if (!state.curAlbumId) return;
      const ms = state.albumSourceModalState;
      const targets = state.albumSources.filter((s) => ms.selectedKeys.has(_albumSourceKey(s)));
      if (!targets.length) return;
      const totalItems = targets.reduce((acc, s) => acc + (s.album_count || 0), 0);
      showTrashConfirm(
        `确定将选中的 ${targets.length} 个来源目录（约 ${totalItems} 项）从当前相册批量移出吗？硬盘原文件不会被删除。`,
        async () => {
          try {
            const items = targets.map((s) => (
              s.source_id != null
                ? { source_id: s.source_id }
                : { dir_path: s.dir_path, recursive: false }
            ));
            const r = await apiJson(`/api/albums/${state.curAlbumId}/sources`, "DELETE", {
              items,
              remove_media: true,
            });
            ms.selectedKeys.clear();
            invalidateAlbumCache();
            if (r.album) state.curAlbum = r.album;
            if (Array.isArray(r.sources)) state.albumSources = r.sources;
            toast(`已批量移出 ${r.removed_sources ?? targets.length} 个来源（移除 ${r.removed_media ?? 0} 项，硬盘原文件未删除）`);
            await loadAlbumsView(true, { forceRefresh: true });
            renderAlbumSourcesModal();
          } catch (e) {
            toast(e.message);
          }
        },
        { title: "批量移出相册来源", okLabel: "批量移出" }
      );
    });
    $("#album-sources-grid-search")?.addEventListener("input", (e) => {
      state.albumSourceGridState.query = e.target.value || "";
      if (state.view === "albums" && state.albumViewMode === "sources") renderAlbumSourcesGrid();
    });
    $("#album-sources-grid-sort")?.addEventListener("change", (e) => {
      state.albumSourceGridState.sort = e.target.value || "name";
      renderAlbumTree();
      if (state.view === "albums" && state.albumViewMode === "sources") renderAlbumSourcesGrid();
    });
    $("#btn-album-sources-sync-all")?.addEventListener("click", async (ev) => {
      if (!state.curAlbumId) return;
      const btn = ev.currentTarget;
      btn.disabled = true;
      try {
        const r = await apiJson(`/api/albums/${state.curAlbumId}/sources/sync`, "POST", {});
        invalidateAlbumCache();
        toast(r.added > 0 ? `已全部同步，新增 ${r.added} 项` : "已全部同步，暂无新增项目");
        await loadAlbumsView(true, { forceRefresh: true });
        renderAlbumSourcesModal();
      } catch (e) {
        toast(e.message);
      } finally {
        btn.disabled = false;
      }
    });
    $("#picker-filter")?.addEventListener("input", (e) => {
      pickerState.filter = e.target.value || "";
      if (pickerState.mode === "gallery") renderGalleryPickerList();
    });
    $("#btn-albums-refresh")?.addEventListener("click", async (ev) => {
      const btn = ev.currentTarget;
      btn.classList.add("btn-scanning");
      const t0 = performance.now();
      try {
        await Promise.all([loadAlbumsView(true, { forceRefresh: true }), refreshHealth()]);
        const remain = 220 - (performance.now() - t0);
        if (remain > 0) await new Promise((r) => setTimeout(r, remain));
        toast("已刷新当前列表");
      } catch (e) {
        toast(`刷新失败：${e.message}`);
      } finally {
        btn.classList.remove("btn-scanning");
      }
    });
    $("#btn-album-reader")?.addEventListener("click", () => {
      if (state.media.length) openReader(0);
    });
    $("#btn-album-select")?.addEventListener("click", () => setSelectMode(!state.selectMode));
    $("#btn-album-rename").addEventListener("click", () => {
      if (!state.curAlbum) return;
      showPrompt("重命名相册", state.curAlbum.name, async (name) => {
        await apiJson(`/api/albums/${state.curAlbumId}`, "PATCH", { name });
        invalidateAlbumCache();
        loadAlbumsView(true, { forceRefresh: true });
      });
    });
    $("#btn-album-delete").addEventListener("click", () => {
      if (!state.curAlbum) return;
      showTrashConfirm(
        `确定删除自定义相册「${state.curAlbum.name}」吗？相册内的原图文件不会被删除。`,
        async () => {
          await apiJson(`/api/albums/${state.curAlbumId}`, "DELETE");
          state.curAlbumId = null;
          state.curAlbum = null;
          state.albumSources = [];
          state.albumSourceFilter = null;
          invalidateAlbumCache({ clearAlbum: true });
          syncUrlHash();
          loadAlbumsView(true);
          persistUiState();
        },
        { title: "删除自定义相册", okLabel: "删除相册" }
      );
    });
    $("#btn-trash-empty").addEventListener("click", () => {
      showTrashConfirm("确定彻底清空回收站吗？清空后所有回收站项目将无法恢复。", async () => {
        await apiJson("/api/trash/empty", "POST", {});
        toast("回收站已清空");
        await Promise.all([refreshHealth(), loadTrash()]);
      });
    });

    // Controls: Cover Style / Media Kind / Sort / Grid Card Size
    const commitGridSize = (nextVal) => {
      state.gridSize = clampGridSize(nextVal);
      localStorage.setItem("folio_grid_size", String(state.gridSize));
      applyGridSize();
      debouncedPersistUiState(250);
    };
    const gridSlider = $("#grid-size-slider");
    if (gridSlider) {
      gridSlider.value = String(clampGridSize(state.gridSize));
      gridSlider.addEventListener("input", (e) => commitGridSize(e.target.value));
      gridSlider.addEventListener("dblclick", () => {
        commitGridSize(180);
        toast("已恢复默认卡片大小");
      });
    }
    $("#btn-grid-smaller")?.addEventListener("click", () => commitGridSize(state.gridSize - 30));
    $("#btn-grid-larger")?.addEventListener("click", () => commitGridSize(state.gridSize + 30));

    $$("#cover-style-group .seg-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.coverStyle === state.coverStyle);
      btn.addEventListener("click", () => {
        state.coverStyle = btn.dataset.coverStyle;
        localStorage.setItem("folio_cover_style", state.coverStyle);
        $$("#cover-style-group .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderSubdirs();
        persistUiState();
      });
    });
    $$("#media-kind-group .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.mediaKind = btn.dataset.kind;
        $$("#media-kind-group .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        window.scrollTo(0, 0);
        reloadCurrentView();
        persistUiState();
      });
    });
    $("#sort-select").value = state.sort;
    $("#sort-select").addEventListener("change", (e) => {
      state.sort = e.target.value;
      localStorage.setItem("folio_sort", state.sort);
      window.scrollTo(0, 0);
      loadBrowse(state.path, true);
      persistUiState();
    });
    const updateSortOrderIcon = () => {
      $("#btn-sort-order").innerHTML = icon(state.order === "asc" ? "arrow-up" : "arrow-down", 14);
    };
    updateSortOrderIcon();
    $("#btn-sort-order").addEventListener("click", () => {
      state.order = state.order === "asc" ? "desc" : "asc";
      localStorage.setItem("folio_order", state.order);
      updateSortOrderIcon();
      window.scrollTo(0, 0);
      loadBrowse(state.path, true);
      persistUiState();
    });

    // Lightbox HUD & Actions
    $("#lightbox").addEventListener("mousemove", bumpLbHud);
    $("#lb-close").addEventListener("click", closeLightbox);
    $("#lb-prev").addEventListener("click", () => stepLightbox(-1));
    $("#lb-next").addEventListener("click", () => stepLightbox(1));

    const toggleFullscreen = async () => {
      try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await $("#lightbox").requestFullscreen();
      } catch (_) {}
    };
    $("#lb-fullscreen-btn").addEventListener("click", toggleFullscreen);
    $("#vp-fs-btn").addEventListener("click", toggleFullscreen);
    document.addEventListener("fullscreenchange", () => {
      if (!state.lbOpen) return;
      applyPreviewMode();
      updateVideoPlayerUi(state.media[state.lbIndex]);
      if (state.lbZoom > 1) applyLbTransform();
    });

    const setPreviewMode = (mode) => {
      const next = pickEnum(mode, UI_PREVIEW_MODES, "off");
      state.lbPreviewMode = next;
      localStorage.setItem("folio_preview_mode", next);
      if (next !== "off") {
        state.lbLastPreviewPos = next;
        localStorage.setItem("folio_last_preview_pos", next);
      }
      applyPreviewMode();
      bumpLbHud();
      persistUiState();
    };
    const toggleLastPreviewStrip = () => {
      setPreviewMode(state.lbPreviewMode === "off" ? (state.lbLastPreviewPos || "bottom") : "off");
    };
    $$(".lb-strip-pos-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pos = btn.dataset.stripPos;
        setPreviewMode(state.lbPreviewMode === pos ? "off" : pos);
        btn.blur();
      });
    });
    $("#lb-fav-btn").addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      if (!m) return;
      const next = !m.is_favorite;
      await apiJson("/api/favorite/media", "POST", { id: m.id, favorite: next });
      m.is_favorite = next;
      $("#lb-fav-btn").classList.toggle("fav-on", next);
      $("#lb-fav-btn").innerHTML = icon("star", 17, next ? "icon-filled" : "");
    });
    $("#lb-orig-btn").addEventListener("click", () => {
      loadOriginalForCurrent();
    });
    $("#lb-zoom-btn").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (!m || m.kind !== "image") return;
      if (state.lbZoom > 1) resetLbTransform();
      else {
        state.lbZoom = 2;
        applyLbTransform();
      }
    });
    $("#lb-album-btn").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (m) openAlbumPicker([m.id]);
    });
    $("#lb-live-btn")?.addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (!m || m.kind !== "image" || !m.is_live) return;
      if (lbLiveActive) stopLightboxLive();
      else {
        if (state.lbZoom > 1) resetLbTransform();
        playLightboxLive(m, { holdMode: false });
      }
      bumpLbHud();
    });
    $("#lb-trash-btn").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (m) handleTrashMedia([m.id]);
    });

    const toggleInfoDrawer = (open) => {
      state.lbInfoOpen = open !== undefined ? !!open : !state.lbInfoOpen;
      $("#lb-info-drawer").classList.toggle("open", state.lbInfoOpen);
      $("#lb-info-drawer").setAttribute("aria-hidden", state.lbInfoOpen ? "false" : "true");
      $("#lb-info-btn").classList.toggle("active-btn", state.lbInfoOpen);
      if (state.lbInfoOpen && state.media[state.lbIndex]) populateInfoDrawer(state.media[state.lbIndex]);
      bumpLbHud();
    };
    $("#lb-info-btn").addEventListener("click", () => toggleInfoDrawer());
    $("#drawer-close").addEventListener("click", () => toggleInfoDrawer(false));

    // Overflow Menu
    $("#lb-more-btn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      $("#lb-overflow-menu").classList.toggle("hidden");
    });
    document.addEventListener("click", (ev) => {
      if (!$("#lb-more-btn").contains(ev.target) && !$("#lb-overflow-menu").contains(ev.target)) {
        $("#lb-overflow-menu").classList.add("hidden");
      }
      if (!ev.target.closest(".vp-pop-anchor")) {
        $("#vp-speed-menu").classList.add("hidden");
        $("#vp-settings-menu").classList.add("hidden");
      }
    });
    $("#menu-slideshow").addEventListener("click", () => {
      $("#lb-overflow-menu").classList.add("hidden");
      if (state.lbSlideActive) stopSlideshow();
      else startSlideshow();
    });
    $("#lb-slideshow-pill").addEventListener("click", stopSlideshow);
    $("#menu-reader").addEventListener("click", () => {
      $("#lb-overflow-menu").classList.add("hidden");
      const curIdx = state.lbIndex;
      closeLightbox();
      openReader(curIdx);
    });
    $("#menu-same-day").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (!m || !m.day_key) return;
      $("#lb-overflow-menu").classList.add("hidden");
      closeLightbox();
      state.timelineDay = m.day_key;
      state.timelineMonth = null;
      switchView("timeline");
    });
    $("#menu-set-cover").addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      if (!m || !state.path) return;
      $("#lb-overflow-menu").classList.add("hidden");
      await apiJson("/api/dir/cover", "POST", { path: state.path, media_id: m.id });
      toast(`已设为当前目录封面：${m.name}`);
    });
    $("#menu-move").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (m) handleMoveOrCopy("move", [m.id]);
    });
    $("#menu-copy").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (m) handleMoveOrCopy("copy", [m.id]);
    });
    $("#menu-refresh-thumb").addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (!m) return;
      thumbLoader.invalidate(m.id);
      await apiJson(`/api/thumb/${m.id}/refresh`, "POST");
      const v = `?size=sm&v=${Date.now()}`;
      m.thumb_sm = `/api/thumb/${m.id}${v}`;
      const gridImg = document.querySelector(`#media-grid .media-card[data-media-id="${m.id}"] img.media-thumb`);
      if (gridImg) gridImg.src = m.thumb_sm;
      toast("缩略图缓存已刷新");
    });
    $("#menu-transcode").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (!m || m.kind !== "video") return;
      state.lbTranscode = !state.lbTranscode;
      state.lbTranscodeMode = "auto";
      loadLightboxVideo(m);
    });
    $("#menu-copy-video-url")?.addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (!m || m.kind !== "video" || !m.raw_url) return;
      const absUrl = new URL(m.raw_url, window.location.origin).href;
      const ok = await copyTextToClipboard(absUrl);
      toast(ok ? "已复制视频直链，可直接粘贴到 PotPlayer / MPV 播放" : `视频直链：${absUrl}`);
    });
    $("#menu-fit-toggle")?.addEventListener("click", () => {
      $("#lb-overflow-menu").classList.add("hidden");
      const m = state.media[state.lbIndex];
      if (!m || m.kind !== "image") return;
      state.lbSessionFitOverride = !isLbFillMode();
      resetLbTransform();
      applyLbFitUi();
      toast(isLbFillMode() ? "已切换为按视口比例铺满" : "已切换为 1:1 原始像素");
    });
    $("#menu-bg-toggle").addEventListener("click", () => {
      $("#lb-overflow-menu").classList.add("hidden");
      state.lbPaper = !state.lbPaper;
      $("#lightbox").classList.toggle("paper", state.lbPaper);
      persistUiState();
    });
    $("#menu-similar").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#lb-overflow-menu").classList.add("hidden");
      if (m) openAiSimilarSearch(m);
    });
    $("#btn-info-similar").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (m) openAiSimilarSearch(m);
    });

    // Info drawer rename + EXIF + tags
    $("#btn-info-rename").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      if (!m) return;
      $("#info-rename-row").classList.remove("hidden");
      $("#info-rename-input").value = m.name;
      $("#info-rename-input").focus();
      $("#info-rename-input").select();
    });
    $("#info-rename-cancel").addEventListener("click", () => $("#info-rename-row").classList.add("hidden"));
    $("#info-rename-save").addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      const newName = $("#info-rename-input").value.trim();
      if (!m || !newName) return;
      try {
        const res = await apiJson("/api/media/rename", "POST", { id: m.id, new_name: newName });
        Object.assign(m, res.media);
        populateInfoDrawer(m);
        toast(`已重命名为：${m.name}`);
        reloadCurrentView();
      } catch (e) {
        toast(e.message);
      }
    });
    $("#btn-load-exif").addEventListener("click", async () => {
      const m = state.media[state.lbIndex];
      if (!m) return;
      const box = $("#info-exif-box");
      if (!box.classList.contains("hidden")) {
        box.classList.add("hidden");
        $("#btn-load-exif").textContent = "展开查看";
        return;
      }
      const res = await apiGet(`/api/media/${m.id}/exif`);
      box.innerHTML = "";
      for (const f of res.fields || []) {
        const row = document.createElement("div");
        row.className = "exif-row";
        row.innerHTML = `<span class="exif-k"></span><span class="exif-v"></span>`;
        row.children[0].textContent = f.label;
        row.children[1].textContent = f.value;
        box.appendChild(row);
      }
      box.classList.remove("hidden");
      $("#btn-load-exif").textContent = "收起";
    });
    $("#tag-add-form").addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const m = state.media[state.lbIndex];
      const inp = $("#tag-add-input");
      const tag = inp.value.trim();
      if (!m || !tag) return;
      const res = await apiJson(`/api/media/${m.id}/tags`, "POST", { tag });
      inp.value = "";
      renderDrawerTags(m.id, res.tags || []);
    });

    // --- Custom Video Player Bindings ---
    const vidEl = $("#lb-video");
    const togglePlay = () => {
      if (!state.lbOpen || vidEl.classList.contains("hidden")) return;
      state.vpHasStarted = true;
      $("#vp-center-play").classList.add("hidden");
      if (vidEl.paused) {
        vidEl.play().catch(() => {});
        showOsd("播放");
      } else {
        vidEl.pause();
        showOsd("暂停");
      }
      bumpLbHud();
    };
    $("#vp-play-btn").addEventListener("click", togglePlay);
    $("#vp-center-play").addEventListener("click", togglePlay);
    vidEl.addEventListener("click", togglePlay);
    vidEl.addEventListener("dblclick", toggleFullscreen);

    vidEl.addEventListener("play", () => {
      state.vpHasStarted = true;
      $("#vp-center-play").classList.add("hidden");
      updateVideoPlayerUi(state.media[state.lbIndex]);
      bumpLbHud();
    });
    vidEl.addEventListener("pause", () => {
      updateVideoPlayerUi(state.media[state.lbIndex]);
      bumpLbHud();
      captureCurrentVideoPosition();
      persistUiState();
    });
    vidEl.addEventListener("timeupdate", () => {
      updateVideoPlayerUi(state.media[state.lbIndex]);
      const now = Date.now();
      if (state.uiStateEnabled && now - lastVidPosSaveAt >= 2000) {
        lastVidPosSaveAt = now;
        captureCurrentVideoPosition();
        debouncedPersistUiState(800);
      }
    });
    vidEl.addEventListener("progress", () => updateVideoPlayerUi(state.media[state.lbIndex]));
    vidEl.addEventListener("loadedmetadata", () => updateVideoPlayerUi(state.media[state.lbIndex]));
    vidEl.addEventListener("volumechange", () => updateVideoPlayerUi(state.media[state.lbIndex]));
    vidEl.addEventListener("error", () => {
      const m = state.media[state.lbIndex];
      if (!m || m.kind !== "video") return;
      const curPos = state.lbTranscode
        ? (state.lbTranscodeSeek || 0) + (vidEl.currentTime || 0)
        : (vidEl.currentTime || 0);
      if (!state.lbTranscode) {
        state.lbTranscode = true;
        state.lbTranscodeMode = "auto";
        toast("原画编码不受当前浏览器直接解码，自动切换兼容转码…");
        loadLightboxVideo(m, curPos, state.vpHasStarted);
      } else if (state.lbTranscodeMode !== "encode") {
        state.lbTranscodeMode = "encode";
        toast("直通封装失败，切换完整兼容重编码…");
        loadLightboxVideo(m, curPos, state.vpHasStarted);
      }
    });
    vidEl.addEventListener("ended", () => {
      captureCurrentVideoPosition(true);
      persistUiState();
      if (state.vpAutoNext) stepLightbox(1, { autoPlayVideo: true, auto: true });
    });

    // Progress bar drag & hover timestamp preview
    const pWrap = $("#vp-progress-wrap");
    const hoverTip = $("#vp-hover-tip");
    let scrubbing = false;
    const calcRatio = (clientX) => {
      const rect = pWrap.getBoundingClientRect();
      return Math.max(0, Math.min(1, (clientX - rect.left) / Math.max(1, rect.width)));
    };
    const seekByRatio = (ratio, commit = false) => {
      const m = state.media[state.lbIndex];
      const dur = state.lbTranscode && m && m.duration ? Number(m.duration) : (Number.isFinite(vidEl.duration) ? vidEl.duration : 0);
      if (!dur) return;
      const target = ratio * dur;
      $("#vp-played").style.width = `${ratio * 100}%`;
      $("#vp-thumb").style.left = `${ratio * 100}%`;
      $("#vp-time").textContent = `${fmtDuration(target)} / ${fmtDuration(dur)}`;
      if (!state.lbTranscode) {
        if (commit || isTimeBuffered(vidEl, target)) {
          vidEl.currentTime = target;
        }
      } else if (commit && m) {
        loadLightboxVideo(m, target, !vidEl.paused || state.vpHasStarted);
      }
    };
    pWrap.addEventListener("pointerdown", (ev) => {
      scrubbing = true;
      state.vpScrubbing = true;
      pWrap.classList.add("dragging");
      seekByRatio(calcRatio(ev.clientX), false);
    });
    pWrap.addEventListener("pointermove", (ev) => {
      const m = state.media[state.lbIndex];
      const dur = state.lbTranscode && m && m.duration ? Number(m.duration) : (Number.isFinite(vidEl.duration) ? vidEl.duration : 0);
      const r = calcRatio(ev.clientX);
      if (dur > 0) {
        hoverTip.textContent = fmtDuration(r * dur) || "00:00";
        hoverTip.style.left = `${r * 100}%`;
        hoverTip.classList.remove("hidden");
      }
    });
    pWrap.addEventListener("pointerleave", () => {
      if (!scrubbing) hoverTip.classList.add("hidden");
    });
    window.addEventListener("pointermove", (ev) => {
      if (!scrubbing) return;
      seekByRatio(calcRatio(ev.clientX), false);
    });
    window.addEventListener("pointerup", (ev) => {
      if (!scrubbing) return;
      scrubbing = false;
      state.vpScrubbing = false;
      pWrap.classList.remove("dragging");
      hoverTip.classList.add("hidden");
      seekByRatio(calcRatio(ev.clientX), true);
    });

    // Speed menu
    $("#vp-speed-btn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      $("#vp-settings-menu").classList.add("hidden");
      $("#vp-speed-menu").classList.toggle("hidden");
    });
    $$("#vp-speed-menu .vp-pop-item").forEach((b) => {
      b.addEventListener("click", () => {
        state.vpSpeed = Number(b.dataset.rate || "1");
        localStorage.setItem("folio_speed", String(state.vpSpeed));
        vidEl.playbackRate = state.vpSpeed;
        $("#vp-speed-menu").classList.add("hidden");
        updateVideoPlayerUi(state.media[state.lbIndex]);
        showOsd(`倍速 ${state.vpSpeed}x`);
        persistUiState();
      });
    });

    // Auto-next switch
    $("#vp-autonext").checked = state.vpAutoNext;
    $("#vp-autonext").addEventListener("change", (e) => {
      state.vpAutoNext = !!e.target.checked;
      localStorage.setItem("folio_autonext", state.vpAutoNext ? "1" : "0");
      updateVideoPlayerUi(state.media[state.lbIndex]);
      toast(state.vpAutoNext ? "已开启自动连播" : "已关闭自动连播");
      persistUiState();
    });

    // Volume
    $("#vp-vol-btn").addEventListener("click", () => {
      vidEl.muted = !vidEl.muted;
      showOsd(vidEl.muted ? "已静音" : `音量 ${Math.round(vidEl.volume * 100)}%`);
      updateVideoPlayerUi(state.media[state.lbIndex]);
    });
    $("#vp-vol-slider").addEventListener("input", (e) => {
      const v = Math.max(0, Math.min(1, Number(e.target.value)));
      state.vpVolume = v;
      localStorage.setItem("folio_volume", String(v));
      vidEl.muted = v === 0;
      vidEl.volume = v;
      updateVideoPlayerUi(state.media[state.lbIndex]);
      debouncedPersistUiState(300);
    });

    // PiP
    $("#vp-pip-btn").addEventListener("click", async () => {
      try {
        if (document.pictureInPictureElement) await document.exitPictureInPicture();
        else if (vidEl.requestPictureInPicture) await vidEl.requestPictureInPicture();
      } catch (_) {}
    });

    // Video Settings menu
    $("#vp-settings-btn").addEventListener("click", (ev) => {
      ev.stopPropagation();
      $("#vp-speed-menu").classList.add("hidden");
      $("#vp-settings-menu").classList.toggle("hidden");
    });
    $("#vp-mode-native").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#vp-settings-menu").classList.add("hidden");
      if (!m || !state.lbTranscode) return;
      state.lbTranscode = false;
      loadLightboxVideo(m);
    });
    $("#vp-mode-transcode").addEventListener("click", () => {
      const m = state.media[state.lbIndex];
      $("#vp-settings-menu").classList.add("hidden");
      if (!m || state.lbTranscode) return;
      state.lbTranscode = true;
      loadLightboxVideo(m);
    });
    $("#vp-loop-btn").addEventListener("click", () => {
      state.vpLoop = !state.vpLoop;
      localStorage.setItem("folio_vid_loop", state.vpLoop ? "1" : "0");
      $("#vp-settings-menu").classList.add("hidden");
      updateVideoPlayerUi(state.media[state.lbIndex]);
      persistUiState();
    });

    // Image Zoom, Pan & Touch Swipe
    const lbImg = $("#lb-img");
    const lbStage = $("#lb-stage");
    lbStage.addEventListener("wheel", (ev) => {
      if (!state.lbOpen || lbImg.classList.contains("hidden")) return;
      ev.preventDefault();
      const delta = ev.deltaY < 0 ? 0.25 : -0.25;
      state.lbZoom = Math.min(5, Math.max(1, Number((state.lbZoom + delta).toFixed(2))));
      if (state.lbZoom === 1) {
        state.lbPanX = 0;
        state.lbPanY = 0;
      }
      applyLbTransform();
    }, { passive: false });
    lbImg.addEventListener("dblclick", () => {
      clearTimeout(lbLiveHoldTimer);
      lbLiveHoldTimer = null;
      if (lbLivePlayingHold) stopLightboxLive();
      if (state.lbZoom > 1) resetLbTransform();
      else {
        state.lbZoom = 2.2;
        applyLbTransform();
      }
    });
    let dragging = false, dragX = 0, dragY = 0, baseX = 0, baseY = 0;
    lbImg.addEventListener("mousedown", (ev) => {
      if (state.lbZoom <= 1) {
        if (ev.button === 0) {
          const cur = state.media[state.lbIndex];
          if (cur && cur.kind === "image" && cur.is_live) {
            clearTimeout(lbLiveHoldTimer);
            lbLiveHoldTimer = setTimeout(() => {
              lbLiveHoldTimer = null;
              playLightboxLive(cur, { holdMode: true });
            }, 220);
          }
        }
        return;
      }
      ev.preventDefault();
      dragging = true;
      dragX = ev.clientX;
      dragY = ev.clientY;
      baseX = state.lbPanX;
      baseY = state.lbPanY;
      lbImg.style.cursor = "grabbing";
    });
    window.addEventListener("mousemove", (ev) => {
      if (!dragging) return;
      state.lbPanX = baseX + (ev.clientX - dragX);
      state.lbPanY = baseY + (ev.clientY - dragY);
      applyLbTransform();
    });
    window.addEventListener("mouseup", () => {
      clearTimeout(lbLiveHoldTimer);
      lbLiveHoldTimer = null;
      if (lbLivePlayingHold) stopLightboxLive();
      if (dragging) {
        dragging = false;
        applyLbTransform();
      }
    });
    lbImg.addEventListener("mouseleave", () => {
      clearTimeout(lbLiveHoldTimer);
      lbLiveHoldTimer = null;
      if (lbLivePlayingHold) stopLightboxLive();
    });

    if (window.ResizeObserver) {
      const lbRo = new ResizeObserver(() => {
        if (!state.lbOpen) return;
        if (state.lbPreviewMode !== "off") renderPreviewStrips();
        if (state.lbZoom > 1) applyLbTransform();
      });
      lbRo.observe($("#lb-body"));
      lbRo.observe($("#lb-stage"));
    }
    let touchX = 0, touchY = 0;
    lbStage.addEventListener("touchstart", (ev) => {
      if (ev.touches.length === 1) {
        touchX = ev.touches[0].clientX;
        touchY = ev.touches[0].clientY;
        const cur = state.media[state.lbIndex];
        if (state.lbZoom <= 1 && cur && cur.kind === "image" && cur.is_live) {
          clearTimeout(lbLiveHoldTimer);
          lbLiveHoldTimer = setTimeout(() => {
            lbLiveHoldTimer = null;
            playLightboxLive(cur, { holdMode: true });
          }, 240);
        }
      } else {
        clearTimeout(lbLiveHoldTimer);
        lbLiveHoldTimer = null;
      }
    }, { passive: true });
    lbStage.addEventListener("touchmove", (ev) => {
      if (ev.touches.length === 1 && lbLiveHoldTimer) {
        if (Math.abs(ev.touches[0].clientX - touchX) > 10 || Math.abs(ev.touches[0].clientY - touchY) > 10) {
          clearTimeout(lbLiveHoldTimer);
          lbLiveHoldTimer = null;
        }
      }
    }, { passive: true });
    lbStage.addEventListener("touchend", (ev) => {
      clearTimeout(lbLiveHoldTimer);
      lbLiveHoldTimer = null;
      if (lbLivePlayingHold) {
        stopLightboxLive();
        return;
      }
      if (state.lbZoom > 1 || ev.changedTouches.length !== 1) return;
      const dx = ev.changedTouches[0].clientX - touchX;
      const dy = ev.changedTouches[0].clientY - touchY;
      if (Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(dy) * 1.4) stepLightbox(dx < 0 ? 1 : -1);
    });

    // Reader controls
    $("#reader-close").addEventListener("click", closeReader);
    $("#reader-top-btn").addEventListener("click", () => $("#reader-scroll").scrollTo({ top: 0, behavior: "smooth" }));
    $("#reader-gap-btn").addEventListener("click", () => {
      state.readerSeamless = !state.readerSeamless;
      localStorage.setItem("folio_reader_seamless", state.readerSeamless ? "1" : "0");
      applyReaderPrefs();
      persistUiState();
    });
    $$("#reader-width-group .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.readerWidth = btn.dataset.width;
        localStorage.setItem("folio_reader_width", state.readerWidth);
        applyReaderPrefs();
        persistUiState();
      });
    });
    $("#reader-to-lb").addEventListener("click", () => {
      const counterTxt = $("#reader-counter").textContent || "1 / 1";
      const curIdx = Math.max(0, (parseInt(counterTxt, 10) || 1) - 1);
      closeReader();
      openLightbox(curIdx);
    });

    // Global Keyboard Shortcuts (Escape unwinds stack & steps up folders; paused videos switch via arrows, active videos seek via arrows!)
    document.addEventListener("keydown", (ev) => {
      const tag = (ev.target && ev.target.tagName) || "";
      const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(tag);
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === "k") {
        ev.preventDefault();
        $("#global-search").focus();
        $("#global-search").select();
        return;
      }
      if (!typing && ev.key === "/") {
        ev.preventDefault();
        $("#global-search").focus();
        return;
      }
      if (ev.key === "Escape") {
        // 1. Open modals (highest priority)
        for (const mid of ["modal-prompt", "modal-confirm", "modal-picker", "modal-album-pick", "modal-album-sources"]) {
          if (!$(`#${mid}`)?.classList.contains("hidden")) {
            closeModal(mid);
            return;
          }
        }
        // 2. Inline file rename in drawer
        if (!$("#info-rename-row").classList.contains("hidden")) {
          $("#info-rename-row").classList.add("hidden");
          return;
        }
        // 3. Popovers & overflow menus
        for (const pid of ["lb-overflow-menu", "vp-speed-menu", "vp-settings-menu", "search-popover", "dir-more-menu"]) {
          if (!$(`#${pid}`)?.classList.contains("hidden")) {
            if (pid === "search-popover") closeSearchPopover();
            else $(`#${pid}`).classList.add("hidden");
            return;
          }
        }
        // 4. Settings overlay
        if (!$("#settings-overlay").classList.contains("hidden")) {
          closeSettingsOverlay();
          return;
        }
        // 5. Vertical reader
        if (state.readerOpen) {
          closeReader();
          return;
        }
        // 6. Fullscreen Lightbox (let browser exit fullscreen on Escape, otherwise close Lightbox)
        if (state.lbOpen) {
          if (!document.fullscreenElement) closeLightbox();
          return;
        }
        // 7. Batch select mode or located focus ring
        if (state.selectMode) {
          setSelectMode(false);
          return;
        }
        if (state.locatedMediaId) {
          clearLocatedMedia();
          return;
        }
        // 8. Blurred focused search bar
        if (document.activeElement === $("#global-search")) {
          $("#global-search").blur();
          return;
        }
        // 9. Filtered album source -> album root; single album -> albums grid; single smart category -> smart grid
        if (state.view === "albums" && state.curAlbumId) {
          if (state.albumSourceFilter) {
            exitAlbumSourceFilter();
            return;
          }
          state.curAlbumId = null;
          state.curAlbum = null;
          state.albumSources = [];
          state.albumSourceFilter = null;
          invalidateAlbumCache({ clearAlbum: true });
          syncUrlHash();
          loadAlbumsView(true);
          persistUiState();
          return;
        }
        if (state.view === "people" && state.curPersonId) {
          state.curPersonId = null;
          syncUrlHash();
          updateViewChrome();
          loadPeopleView(true);
          return;
        }
        if (state.view === "map" && (state.mapLocation || state.mapBbox)) {
          state.mapLocation = null;
          state.mapBbox = null;
          syncUrlHash();
          loadMapView(false);
          return;
        }
        if (state.view === "smart" && state.smartCat) {
          state.smartCat = null;
          syncUrlHash();
          loadSmartView(true);
          return;
        }
        // 9b. AI search / similar result views -> return to previous view
        if (["ai_search", "ai_similar"].includes(state.view)) {
          returnFromAiView();
          return;
        }
        // 10. Timeline day/month filter -> full timeline
        if (state.view === "timeline" && (state.timelineDay || state.timelineMonth)) {
          state.timelineDay = null;
          state.timelineMonth = null;
          syncUrlHash();
          loadTimeline(true);
          return;
        }
        // 11. Folder view -> step up one level all the way to root
        if (state.view === "browse" && state.path) {
          openFolder((state.curDir && state.curDir.parent_path) || "");
          return;
        }
        return;
      }
      if (typing) return;

      if (state.lbOpen) {
        bumpLbHud();
        const m = state.media[state.lbIndex];
        const isVid = m && m.kind === "video";
        const videoSeekMode = isVid && state.vpHasStarted;

        if (videoSeekMode && ev.key === "ArrowLeft") {
          ev.preventDefault();
          const target = Math.max(0, (vidEl.currentTime || 0) - 5);
          if (!state.lbTranscode) vidEl.currentTime = target;
          showOsd("快退 5 秒");
          return;
        }
        if (videoSeekMode && ev.key === "ArrowRight") {
          ev.preventDefault();
          if (ev.repeat) return;
          if (!state.vpHoldTimer && !state.vpFastForward) {
            state.vpHoldTimer = setTimeout(() => {
              state.vpHoldTimer = null;
              state.vpFastForward = true;
              state.vpSavedRate = vidEl.playbackRate || state.vpSpeed || 1;
              vidEl.playbackRate = 3.0;
              if (vidEl.paused) vidEl.play().catch(() => {});
              showOsd("3.0x 快进中…", true);
            }, 280);
          }
          return;
        }
        if (isVid && (ev.key === "ArrowUp" || ev.key === "ArrowDown")) {
          ev.preventDefault();
          const delta = ev.key === "ArrowUp" ? 0.1 : -0.1;
          const v = Math.max(0, Math.min(1, Number((vidEl.volume + delta).toFixed(2))));
          state.vpVolume = v;
          localStorage.setItem("folio_volume", String(v));
          vidEl.muted = v === 0;
          vidEl.volume = v;
          showOsd(`音量 ${Math.round(v * 100)}%`);
          updateVideoPlayerUi(m);
          return;
        }
        if (isVid && ev.key.toLowerCase() === "m") {
          ev.preventDefault();
          vidEl.muted = !vidEl.muted;
          showOsd(vidEl.muted ? "已静音" : `音量 ${Math.round(vidEl.volume * 100)}%`);
          updateVideoPlayerUi(m);
          return;
        }

        const inPopMenu = !!(ev.target && ev.target.closest && ev.target.closest(".lb-overflow-menu, .vp-popover"));
        if (ev.key === "ArrowLeft" || ev.key.toLowerCase() === "a" || ev.key === "PageUp") {
          ev.preventDefault();
          stepLightbox(-1, { repeat: ev.repeat });
        } else if (ev.key === "ArrowRight" || ev.key.toLowerCase() === "d" || ev.key === "PageDown") {
          ev.preventDefault();
          stepLightbox(1, { repeat: ev.repeat });
        } else if (!inPopMenu && ev.key === " ") {
          ev.preventDefault();
          if (isVid) togglePlay();
          else stepLightbox(1, { repeat: ev.repeat });
        } else if (!inPopMenu && ev.key === "Enter") {
          if (isVid) {
            ev.preventDefault();
            toggleFullscreen();
          } else if (state.lbBoundaryPrompt) {
            ev.preventDefault();
            confirmBoundaryJump();
          }
        } else if (ev.key.toLowerCase() === "l" && m && m.kind === "image" && m.is_live) {
          ev.preventDefault();
          $("#lb-live-btn")?.click();
        } else if (ev.key.toLowerCase() === "p") {
          toggleLastPreviewStrip();
        } else if (ev.key.toLowerCase() === "i") {
          $("#lb-info-btn").click();
        } else if (ev.key.toLowerCase() === "f") {
          $("#lb-fav-btn").click();
        } else if (ev.key.toLowerCase() === "r") {
          $("#menu-reader").click();
        } else if (ev.key === "Delete") {
          $("#lb-trash-btn").click();
        }
      } else if (!state.readerOpen && $("#settings-overlay").classList.contains("hidden")) {
        const modalOpen = ["modal-prompt", "modal-confirm", "modal-picker", "modal-album-pick", "modal-album-sources"]
          .some((mid) => !$(`#${mid}`)?.classList.contains("hidden"));
        if (!modalOpen && (ev.key === "Backspace" || (ev.altKey && ev.key === "ArrowUp"))) {
          if (state.view === "albums" && state.curAlbumId && state.albumSourceFilter) {
            ev.preventDefault();
            exitAlbumSourceFilter();
            return;
          }
          if (state.view === "browse" && state.path) {
            ev.preventDefault();
            openFolder((state.curDir && state.curDir.parent_path) || "");
            return;
          }
        }
        if (!modalOpen && state.view === "albums" && state.curAlbumId && state.albumSourceFilter) {
          if ((ev.key === "[" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) || (ev.altKey && ev.key === "ArrowLeft")) {
            const nb = _getAlbumSourceNeighbors();
            if (nb.prev) {
              ev.preventDefault();
              selectAlbumSource(nb.prev);
              return;
            }
          } else if ((ev.key === "]" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) || (ev.altKey && ev.key === "ArrowRight")) {
            const nb = _getAlbumSourceNeighbors();
            if (nb.next) {
              ev.preventDefault();
              selectAlbumSource(nb.next);
              return;
            }
          }
        }
        if (ev.key === "Enter" && state.locatedMediaId) {
          const idx = state.media.findIndex((x) => x.id === state.locatedMediaId);
          if (idx >= 0) {
            ev.preventDefault();
            clearLocatedMedia();
            openLightbox(idx);
            return;
          }
        }
        if (state.view === "browse") {
          if (ev.key.toLowerCase() === "r" && state.media.length) {
            openReader(0);
          } else if (state.path && ((ev.key === "[" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) || (ev.altKey && ev.key === "ArrowLeft"))) {
            if (state.siblings && state.siblings.prev) {
              ev.preventDefault();
              openSiblingDir(state.siblings.prev);
            }
          } else if (state.path && ((ev.key === "]" && !ev.ctrlKey && !ev.metaKey && !ev.altKey) || (ev.altKey && ev.key === "ArrowRight"))) {
            if (state.siblings && state.siblings.next) {
              ev.preventDefault();
              openSiblingDir(state.siblings.next);
            }
          }
        }
      }
    });

    document.addEventListener("keyup", (ev) => {
      if (!state.lbOpen || ev.key !== "ArrowRight") return;
      const m = state.media[state.lbIndex];
      if (!m || m.kind !== "video" || !state.vpHasStarted) return;
      if (state.vpHoldTimer) {
        clearTimeout(state.vpHoldTimer);
        state.vpHoldTimer = null;
        const vidEl = $("#lb-video");
        const dur = Number.isFinite(vidEl.duration) ? vidEl.duration : (m.duration || 0);
        const target = Math.min(dur || (vidEl.currentTime + 5), (vidEl.currentTime || 0) + 5);
        if (!state.lbTranscode) vidEl.currentTime = target;
        showOsd("快进 5 秒");
      } else if (state.vpFastForward) {
        resetVideoFastForward();
      }
    });

    window.addEventListener("blur", resetVideoFastForward);

    window.addEventListener("scroll", () => {
      updateWindowScrollTopFab();
      if (state.restoringUiState || state.lbOpen || state.readerOpen || !state.uiStateEnabled) return;
      debouncedPersistUiState(300);
    }, { passive: true });

    $("#tree-root")?.addEventListener("scroll", () => {
      updateTreeScrollChrome();
      if (state.restoringUiState || !state.uiStateEnabled || isMobile()) return;
      state.treeScrollTop = clampScroll($("#tree-root").scrollTop);
      state.treeScrollLeft = clampScroll($("#tree-root").scrollLeft);
      debouncedPersistUiState(300);
    }, { passive: true });

    window.addEventListener("pagehide", () => flushUiStateToServer({ useBeacon: true }));
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "hidden") flushUiStateToServer({ useBeacon: true });
    });

    const io = new IntersectionObserver((entries) => {
      if (entries.some((e) => e.isIntersecting)) loadNextPage();
    }, { rootMargin: "320px 0px" });
    io.observe($("#scroll-sentinel"));
  }

  async function init() {
    state.restoringUiState = true;
    if (window.FolioIcons) window.FolioIcons.hydrate(document);
    const hashParams = readUrlHashParams();
    const localEnabled = localStorage.getItem(UI_STATE_ENABLED_KEY) !== "0";
    state.uiStateEnabled = localEnabled;

    const localUi = localEnabled ? loadLocalUiState() : null;
    if (localEnabled) {
      if ("scrollRestoration" in history) history.scrollRestoration = "manual";
      if (localUi) {
        applyUiSnapshotToState(localUi, { preserveNav: hashParams.hasExplicit });
      }
    }
    if (hashParams.hasExplicit) {
      if (hashParams.view) state.view = hashParams.view;
      if (hashParams.path !== null) state.path = hashParams.path;
      state.timelineDay = hashParams.timelineDay;
      state.curAlbumId = hashParams.curAlbumId;
      state.curPersonId = hashParams.curPersonId;
      state.mapLocation = hashParams.mapLocation;
      state.smartCat = hashParams.smartCat;
    }

    applyLayoutAndControlsUi();
    setupSearch();
    bindEvents();

    const health = await refreshHealth();
    if (health && health.auth && health.auth.enabled && !health.auth.user) {
      state.restoringUiState = false;
      return;
    }
    const serverEnabled = health && typeof health.ui_state_enabled === "boolean" ? health.ui_state_enabled : localEnabled;
    state.uiStateEnabled = serverEnabled;
    localStorage.setItem(UI_STATE_ENABLED_KEY, serverEnabled ? "1" : "0");

    let serverUi = null;
    if (state.uiStateEnabled) {
      serverUi = health ? normalizeUiState(health.ui_state) : null;
      const chosenUi = pickLatestUiState(localUi, serverUi);
      if (chosenUi) {
        applyUiSnapshotToState(chosenUi, { preserveNav: hashParams.hasExplicit });
        applyLayoutAndControlsUi();
        if (serverUi && (!localUi || (serverUi.updatedAt || 0) > (localUi.updatedAt || 0))) {
          writeLocalUiState(serverUi);
        }
      }
      if (hashParams.hasExplicit) {
        if (hashParams.view) state.view = hashParams.view;
        if (hashParams.path !== null) state.path = hashParams.path;
        state.timelineDay = hashParams.timelineDay;
        state.curAlbumId = hashParams.curAlbumId;
        state.curPersonId = hashParams.curPersonId;
        state.mapLocation = hashParams.mapLocation;
        state.smartCat = hashParams.smartCat;
      }
    } else {
      clearLocalUiState();
      state.viewScrolls = { browse: 0, timeline: 0, favorites: 0, recent: 0, albums: 0, people: 0, map: 0, smart: 0, ai_duplicates: 0, trash: 0 };
      state.viewPages = { timeline: 1, recent: 1, albums: 1, people: 1, map: 1, smart: 1 };
      state.folderScrolls = {};
      state.videoPositions = {};
      if (!hashParams.hasExplicit) {
        state.view = "browse";
        state.path = "";
        state.timelineDay = null;
        state.curAlbumId = null;
        state.curPersonId = null;
        state.mapLocation = null;
        state.smartCat = null;
      }
    }

    updateViewChrome();
    try {
      if (userNavigated) return;
      if (state.view === "browse") {
        if (state.uiStateEnabled && state.treeExpanded.size > 1) {
          await reloadExpandedTree();
        }
        if (userNavigated) return;
        const ok = await openFolder(state.path, {
          expandTarget: false,
          restoreScroll: state.uiStateEnabled,
          fallbackAncestors: true,
          fromInit: true,
        });
        if (!ok || userNavigated) return;
        if (state.uiStateEnabled && state.treeScrollTop > 0) {
          restoreTreeScroll(state.treeScrollTop, state.treeScrollLeft);
        } else if (state.path) {
          requestAnimationFrame(() => scrollActiveTreeRowIntoView({ smooth: false }));
        }
      } else if (state.view === "albums" && state.curAlbumId) {
        let loaded = false;
        try {
          await loadAlbumsView(true);
          loaded = true;
        } catch (_) {
          if (userNavigated) return;
          state.curAlbumId = null;
          syncUrlHash();
          await loadAlbumsView(true);
        }
        if (loaded && !userNavigated && state.uiStateEnabled) {
          await restoreWindowScroll(state.viewScrolls.albums || 0, state.viewPages.albums || 1);
        }
      } else if (state.view === "smart" && state.smartCat) {
        let loaded = false;
        try {
          await loadSmartView(true);
          loaded = true;
        } catch (_) {
          if (userNavigated) return;
          state.smartCat = null;
          syncUrlHash();
          await loadSmartView(true);
        }
        if (loaded && !userNavigated && state.uiStateEnabled) {
          await restoreWindowScroll(state.viewScrolls.smart || 0, state.viewPages.smart || 1);
        }
      } else {
        await reloadCurrentView();
        if (!userNavigated && state.uiStateEnabled) {
          await restoreWindowScroll(state.viewScrolls[state.view] || 0, state.viewPages[state.view] || 1);
        }
      }
    } finally {
      state.restoringUiState = false;
      updateTreeScrollChrome();
      updateWindowScrollTopFab();
    }

    if (state.uiStateEnabled && localUi && (!serverUi || (localUi.updatedAt || 0) > (serverUi.updatedAt || 0))) {
      persistUiState({ immediateServer: true });
    }
  }

  init().catch((err) => toast(`初始化异常：${err.message}`));
})();
