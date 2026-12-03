# Model Checkpoint Verification Report

All weight files on disk were audited for existence, file size, Git LFS pointer status, SHA-256 checksums, framework compatibility, and actual runtime loading.

---

## 1. Checkpoint Inventory & Integrity Audit

| File Path | Size (Bytes) | SHA-256 (Prefix) | Git LFS Pointer? | Architecture Match & Keys | Load Status |
|---|---|---|---|---|---|
| `weights/efficientnet_b0.pth` | 16,348,191 B | `920fabef14eb4b0b...` | **No** (Real binary) | `timm` `efficientnet_b0` `OrderedDict` (360 keys; `classifier.weight`: `[4, 1280]`) | **Loads & Predicts Cleanly** |
| `brain_cancer_detection/weights/efficientnet_b0.pth` | 16,348,191 B | `920fabef14eb4b0b...` | **No** (Identical copy) | Same as above | **Valid (Duplicate)** |
| `models/eye_disease_model.h5` | 169,508,672 B | `75b8c79128383cd2...` | **No** (Real binary) | Keras HDF5 VGG-16 (`input=(None, 224, 224, 3)`, `output=(None, 5)`, 25 layers) | **Loads & Predicts Cleanly** |
| `eye_disease_detection/models/eye_disease_model.h5` | 169,508,672 B | `75b8c79128383cd2...` | **No** (Identical copy) | Same as above | **Valid (Duplicate)** |
| `weights/yolov8.pt` | 52,015,041 B | `a9ec6402356251ea...` | **No** (Real binary) | Ultralytics `DetectionModel` (**YOLOv8m**, `nc=7`, `imgsz=640`, 100 epochs `FullBoneFracture`) | **Loads & Predicts Cleanly** |
| `weights/Resnet.pt` | 165,832,722 B | `b9e31919bd889d88...` | **No** (Real binary) | Torchvision `fasterrcnn_resnet50_fpn` `OrderedDict` (295 keys; `cls_score.weight`: `[7, 1024]`) | **Loads Cleanly (7-class background bug noted)** |
| `weights/model_vgg.pt` | *N/A* | *N/A* | **MISSING** | Referenced by `bone_fracture_detection/vgg.py` | **Missing — Fails HTTP 503 Explicitly** |
| `brain_cancer_detection/backend/runs/detect/train4/weights/best.pt` | 6,250,538 B | `551acf1ab5459144...` | **No** (Real binary) | Ultralytics YOLOv8n (`nc=4`: Glioma, Meningioma, No Tumor, Pituitary) | **Valid (Unused by `app.py`)** |
| `brain_cancer_detection/backend/yolov8n.pt` | 6,549,796 B | `f59b3d833e2ff32e...` | **No** (Real binary) | Base COCO pretrained YOLOv8n | **Base Pretrained Only** |
| `brain_cancer_detection/backend/yolo26n.pt` | 5,544,453 B | `9b09cc8bf347f0fc...` | **No** (Real binary) | Base YOLO checkpoint | **Unused** |

---

## 2. Git LFS & Deployment Storage Notice

- `.gitattributes` specifies `*.pth`, `*.h5`, `*.pt` under Git LFS (`filter=lfs diff=lfs merge=lfs -text`).
- Locally, all weights listed above are full materialized binaries (not 130-byte LFS text pointers). `model_loader.py` explicitly runs `_is_lfs_pointer(path)` on startup/load so any unresolved LFS pointer on a fresh clone raises a clear `CheckpointUnavailableError` (`503`) rather than a cryptic pickle/HDF5 error.
- **Original Download Sources:**
  - Brain EfficientNet-B0: `https://huggingface.co/devanshty/brain-cancer-detection` (`efficientnet_b0.pth`, also referenced as `brain_model.pth` in `EVAL.md`/`README.md`)
  - Eye VGG-16: `https://drive.google.com/uc?id=11nt9ilopu9RmYIjCeAhOjaQbaREG3PG-` (`eye_disease_model.h5`)
  - Bone weights folder (`ashita03`): `https://drive.google.com/drive/folders/15LnW-DVp9VOx7-hPbCGKrfb8Ot0m_qlA?usp=sharing`

---

## 3. Central Caching & Safety Architecture (`model_loader.py`)

`model_loader.py` implements:
- Absolute path resolution rooted at `os.path.dirname(os.path.abspath(__file__))`.
- Thread-safe `threading.Lock()` singleton caching (`_brain_model`, `_eye_model`, `_bone_yolo`, `_bone_resnet`) so models are loaded **once** and never re-loaded per request.
- Optional startup preloading (skip via `SKIP_MODEL_PRELOAD=1` for fast test harnesses).
- Strict prohibition against substituting dummy outputs on failure.
