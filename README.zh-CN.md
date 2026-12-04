# Folio

[English](./README.md) · [简体中文](./README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](./LICENSE)
[![Python](https://img.shields.io/badge/Python-3.12%20%7C%20Starlette%20%7C%20SQLite%20WAL-green.svg)]()
[![Local AI](https://img.shields.io/badge/AI-Local%20ONNX%20Zero%20Upload-orange.svg)]()

**Folio** 是一款面向十万级本地照片与视频的自托管 NAS 图库与画册管理应用。  
兼顾**原生文件夹目录树体验**、**时间轴与支持多文件夹来源管理的虚拟相册**、**Live Photo 实况与 HEIC 原生解码**、**离线 GPS 足迹地图**、**纯本地 ONNX 多模态识图与人脸聚类**以及**可选的多用户权限隔离**。

---

## 界面预览

| 文件夹目录树与画册网格 | 全屏看图器与 EXIF / GPS 详情抽屉 |
| :---: | :---: |
| ![文件夹目录树与画册网格](docs/screenshots/folder-browse.jpg) | ![全屏看图器与详情抽屉](docs/screenshots/lightbox-viewer.jpg) |

| 相册多文件夹来源统一管理 | 离线 GPS 照片足迹地图与聚类 |
| :---: | :---: |
| ![相册多文件夹来源管理](docs/screenshots/album-sources.jpg) | ![离线 GPS 照片足迹地图](docs/screenshots/gps-map.jpg) |

---

## 核心特性

- **高性能十万级索引与分级缓存**
  - SQLite WAL + 复合索引 + FTS5 全文搜索 + 真自然数字排序（`1, 2, 10, 12`）。
  - 磁盘仅保存轻量化小图 WebP 缓存（`480px`），高清大图（`2048px`）由纯内存 LRU + JPEG Draft 按需实时加速，不额外浪费 SSD 空间。
- **文件夹 + 时间轴 + 自定义相册多来源统一管理**
  - 保留原生多级文件夹目录树（双向面包屑联动、分支折叠、`[` / `]` 同级切换、搜索结果聚光直达定位、单目录秒级快扫不排队）。
  - 自定义虚拟相册支持**多文件夹来源管理**（`album_sources`）：相册内按来源目录快速筛选、目录新增照片一键同步、文件夹重命名自动跟随、按来源安全移除（存在父子重叠来源时保留重合项目，且绝不删除硬盘原文件）。
- **画册连看 & HDR 兼容看图/播放器**
  - 内置无缝竖向连看阅读器（`720` / `960` / `1200` / 满屏切换）及灯箱悬浮底部/左/右侧预览条。
  - 全屏看图器（拖拽边界约束、幻灯片）与自定义视频播放器（画中画 PiP、倍速/进度预览、自动连播、兼容 H.264 转码兜底、Chrome 原画 HDR 直通）。
- **Live Photo 实况照片 & HEIC/HEIF 全栈支持**
  - 自动识别并折叠 **Apple 实况照片**（同目录配对 `.heic/.jpg + .mov/.mp4`）与 **Android 动态照片**（单文件内嵌 MP4，经 `/api/live/{id}` HTTP `206 Range` 零拷贝流式播放），改名/移动/回收站自动同步伴随文件。
  - 集成 `pillow-heif`，在浏览器中透明流畅预览 `.heic/.heif` 照片，下载原文件仍保留原始 `.heic`。
- **离线 GPS 照片足迹地图（高速批量解析流水线）**
  - 自动提取图片 EXIF GPS (`0x8825`) 与视频 QuickTime/MP4 ISO-6709 定位原子，内置全球主要城市离线坐标库（零外部地理编码请求）。
  - 存量 `gps_index` 专为机械盘优化：64KB 极速文件头与 TIFF `0x8825` 预判跳过无 GPS 图片、按目录顺序读盘、4 线程并发读头、每 256 项批量提交事务并自动协调后台缩略图预热让路。
  - 地图底图默认**自动优选**并发测速识别可用源（支持 `Carto`、`高德` 自动 WGS-84 → GCJ-02 纠偏、`ArcGIS`、`OSM` 及内置全球矢量海岸线离线轮廓兜底）。
- **纯本地 ONNX 智能识图 & 人脸人物相册（零上传）**
  - **以文搜图 / 以图搜图 / 智能分类 / 相似去重**：基于本地 `SigLIP 2 Base-256 INT8` 多模态 ONNX 模型（支持多语言自然语言语义检索）。
  - **人物头像墙与聚类**：基于轻量级 `InsightFace buffalo_sc`（`det_500m.onnx` + `w600k_mbf.onnx`，合计 ~15.4 MB，纯 NumPy SCRFD + 5 点 ArcFace 对齐，无需 PyTorch 或 OpenCV），支持人脸检测、增量聚类、人物改名与同人合并。
  - 模型下载内置**多源并发探测与自动优选**（自动优选 / Hugging Face 官方 / HF-Mirror / ModelScope），并附离线直链清单与本地文件校验。
- **文件管理 & 可选多用户权限隔离**
  - 同盘原子 30 天回收站（保护硬链接不复制）、重命名/移动/复制、EXIF/视频编码详情面板。
  - 默认采用**单用户免密直连模式**（`FOLIO_AUTH_ENABLED=0`）；需要家庭共享时可在「系统设置 → 账号与用户」初始化管理员并按账号分配图库可访问/可写入权限，个人收藏与私有相册完全隔离。

---

## 快速开始（Docker Compose）

1. 复制模板文件：

```bash
cp .env.example .env
cp docker-compose.example.yml docker-compose.yml
```

2. 编辑 `.env`（或 `docker-compose.yml`），将 `MEDIA_HOST_PATH` 改为您宿主机上的照片/视频目录：

```env
FOLIO_PORT=9096
FOLIO_TZ=Asia/Shanghai
MEDIA_HOST_PATH=/path/to/your/photos
FOLIO_ALLOWED_ROOTS=/media
FOLIO_DEFAULT_LIBRARY=/media
FOLIO_AUTH_ENABLED=0
```

3. 构建并启动容器（也可取消注释 `docker-compose.yml` 中的 `image: ghcr.io/v-hiker/folio:latest` 直接拉取镜像）：

```bash
docker compose up -d --build
```

4. 在浏览器打开 `http://<服务器IP>:9096/` 即可使用，后续可在 **系统设置 → 图库目录** 中图形化挂载更多文件夹。

---

## 环境变量说明

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `FOLIO_HOST` | `0.0.0.0` | 容器内 HTTP 绑定地址 |
| `FOLIO_PORT` | `9096` | Web 服务监听端口 |
| `FOLIO_TZ` | `UTC` | 时区，用于时间轴分组与定时扫描（如 `Asia/Shanghai`） |
| `FOLIO_DATA_DIR` | `/data` | SQLite 索引、WebP 缩略图缓存与本地 ONNX 模型存储路径 |
| `FOLIO_ALLOWED_ROOTS` | `/media` | 允许容器浏览挂载的根目录白名单（逗号分隔） |
| `FOLIO_DEFAULT_LIBRARY` | 空 | 可选：首次启动时自动接入为默认图库的容器路径 |
| `FOLIO_VOLUME_LABELS` | 空 | 可选：挂载路径显示别名（如 `/media=家庭相册`） |
| `FOLIO_AUTH_ENABLED` | `0` | 是否强制多用户登录鉴权（`0` 为单用户免密，`1` 为强制登录） |

---

## 模型离线预下载说明（可选）

可在 **系统设置 → 智能识别** 中使用自带的多源并发探测一键自动优选下载，也可提前下载后放入 `$FOLIO_DATA_DIR/models` 对应目录再点击「重新检测本地文件」：

### 多模态识图模型（`SigLIP 2 Base-256 INT8`）
存放目录：`data/models/siglip2-base-patch16-256/`

| 文件名 | 约大小 | 官方直链 |
| --- | --- | --- |
| `tokenizer.model` | ~4.2 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/tokenizer.model |
| `vision_model_int8.onnx` | ~95 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/onnx/vision_model_int8.onnx |
| `text_model_int8.onnx` | ~284 MB | https://huggingface.co/onnx-community/siglip2-base-patch16-256-ONNX/resolve/main/onnx/text_model_int8.onnx |

### 人脸检测与聚类模型（`InsightFace buffalo_sc`）
存放目录：`data/models/buffalo_sc/`

| 文件名 | 约大小 | 官方直链 |
| --- | --- | --- |
| `det_500m.onnx` | ~2.5 MB | https://huggingface.co/deepghs/insightface/resolve/main/buffalo_s/det_500m.onnx |
| `w600k_mbf.onnx` | ~13.6 MB | https://huggingface.co/deepghs/insightface/resolve/main/buffalo_s/w600k_mbf.onnx |

*(设置面板同时提供 HF-Mirror 与 ModelScope 镜像直链及实时连通性延迟探测。)*

---

## 技术栈

- **后端**：Python 3.12 + Starlette + Uvicorn + SQLite WAL / FTS5
- **媒体处理**：Pillow + `pillow-heif` + FFmpeg / FFprobe
- **本地 AI 推理**：ONNX Runtime + NumPy + SentencePiece
- **前端**：原生 HTML5 / CSS3 / Vanilla JS + Canvas Web Mercator 地图 + 内置 Lucide SVG 图标集

---

## 本地开发与测试

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
node --check app/static/icons.js
node --check app/static/app.js
```

使用自定义测试目录启动：

```bash
FOLIO_ALLOWED_ROOTS=/tmp/photos FOLIO_DEFAULT_LIBRARY=/tmp/photos FOLIO_DATA_DIR=/tmp/folio_data python -m app.server
```

---

## 开源协议

[MIT License](./LICENSE)
