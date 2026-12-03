# Complete Project Audit — Health Diagnosis Platform

**Audit Date:** December 2, 2026  
**Repository:** `https://github.com/donthireddyharini/Health-Diagnosis.git`  
**Frontend Production URL:** `https://health-diagnosis-one.vercel.app/`  

---

## 1. Executive Summary & Provenance Findings

**Health Diagnosis** consolidates three independent computer-vision and deep-learning medical projects behind a unified React frontend and Python Flask API (`app.py`, backed by `model_loader.py`):

1. **Brain Cancer Detection (`brain_cancer_detection/`):** Sourced from Devansh Tyagi (`Ares19v/brain-cancer-detection`, Hugging Face `devanshty/brain-cancer-detection`). PyTorch/`timm` **EfficientNet-B0** 4-class MRI classifier (`weights/efficientnet_b0.pth`, 16.35 MB) plus standalone FastAPI service (`brain_cancer_detection/backend/main.py`) and multiple `.py` training/validation scripts in `brain_cancer_detection/scripts/`. Also contains an unused trained tumor-localization YOLOv8n checkpoint (`brain_cancer_detection/backend/runs/detect/train4/weights/best.pt`).
2. **Eye Disease Detection (`eye_disease_detection/`):** Sourced from Mohammad Ibrahim (`mdiibrahim/Eye-Disease-Detection`). TensorFlow/Keras **VGG-16** transfer-learning 5-class classifier (`models/eye_disease_model.h5`, 169.51 MB) trained on Kaggle retinal images + Unsplash negative samples (`Unknown`).
3. **Bone Fracture Detection (`bone_fracture_detection/`):** Sourced from **`ashita03/Bone-Fracture-Detection`** (Streamlit + YOLOv8m + Faster R-CNN ResNet-50 + SSD300 VGG-16), *not* `mdciri/YOLOv7-Bone-Fracture-Detection` (which is a YOLOv7 + ONNX repository absent from this codebase). Active checkpoints on disk are `weights/yolov8.pt` (52.02 MB, Ultralytics YOLOv8m) and `weights/Resnet.pt` (165.83 MB, Torchvision Faster R-CNN). `weights/model_vgg.pt` (referenced in `bone_fracture_detection/vgg.py`) is not present in the repository.

---

## 2. Master Inventory Matrix

| Module | Model | Framework | Training Notebook / Script | Checkpoint | Inference File | API Endpoint | Status |
|---|---|---|---|---|---|---|---|
| **Brain** | EfficientNet-B0 (4-class MRI) | PyTorch / `timm` | `brain_cancer_detection/scripts/retrain_gpu.py` (+ `train_*.py`); Notebook `Brain_Tumor_Detection_EfficientNet_B0.ipynb` is **inference-only** | `weights/efficientnet_b0.pth` (16,348,191 B) | `model_loader.py` (`ModelRegistry.predict_brain`), `app.py` | `POST /api/brain/predict`, `GET /api/brain/health` | **Verified & Operational** |
| **Brain (Unused Extra)** | YOLOv8n (4-class Brain Tumor Detection) | Ultralytics YOLO | `brain_cancer_detection/backend/train_yolo.py` + `runs/detect/train4/results.csv` | `brain_cancer_detection/backend/runs/detect/train4/weights/best.pt` (6,250,538 B) | Standalone in `runs/` | Not wired to `app.py` | **Trained Unused Checkpoint** |
| **Eye** | VGG-16 Transfer Learning (5-class Fundus + Unknown) | TensorFlow / Keras | `eye_disease_detection/models/eye_diseases_detection_vgg16.ipynb` | `models/eye_disease_model.h5` (169,508,672 B) | `model_loader.py` (`ModelRegistry.predict_eye`), `app.py` | `POST /api/eye/predict`, `GET /api/eye/health` | **Verified & Operational** |
| **Bone (Active Default)** | YOLOv8m (7-class Fracture Detection) | Ultralytics YOLO | Trained externally (`yolov8m.pt`, 100 epochs, `imgsz=640`); reproducible Colab pipeline added at `notebooks/colab/Bone_Fracture_YOLOv8_Colab_Training.ipynb` | `weights/yolov8.pt` (52,015,041 B) | `model_loader.py` (`ModelRegistry.predict_bone`), `app.py` | `POST /api/bone/predict`, `GET /api/bone/health` | **Verified & Operational** |
| **Bone (Secondary)** | Faster R-CNN ResNet-50 FPN (`num_classes=7`) | PyTorch / Torchvision | `Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb` (interrupted at Epoch 1, batch 13/228); fixed 8-class Colab notebook added | `weights/Resnet.pt` (165,832,722 B) | `model_loader.py` (`ModelRegistry.predict_bone`), `app.py` | `POST /api/bone/predict` (`model_name="FastRCNN with ResNet"`) | **Loads & Runs (Background Class 0 Collision Caveat)** |
| **Bone (Missing Weights)** | SSD300 VGG-16 | PyTorch / Torchvision | `bone_fracture_detection/notebooks/vgg_16_final.ipynb` (20 epochs, T4) | `weights/model_vgg.pt` (**MISSING**) | `bone_fracture_detection/vgg.py` | `POST /api/bone/predict` (`model_name="VGG16"` -> HTTP 503) | **Blocked (Missing `model_vgg.pt`)** |

---

## 3. Critical Bugs Discovered & Fixes Implemented

### Bug 1: `/api/bone/predict` Used Hardcoded Coordinates & OpenCV Sobel Heuristics Instead of Neural Networks
- **Before:** `app.py` inspected `case_id`, `expected_class`, and filename substrings (`forearm`, `wrist`, `elbow`, `test1`, `test2`, `test3`) to return hardcoded boxes and confidences (e.g. `0.964`), and fell back to Sobel edge contours + image aspect ratio (`aspect_ratio > 2.2 -> wrist positive`) for custom images. Neither `weights/yolov8.pt` nor `weights/Resnet.pt` was ever loaded in `app.py`.
- **Fix:** Created `model_loader.py` (`ModelRegistry`) to load real `weights/yolov8.pt` (YOLOv8m) and `weights/Resnet.pt` (Faster R-CNN ResNet-50), removed all `case_id` / `expected_class` / filename / Sobel logic from `app.py` and `BoneFracture.js`, and added explicit HTTP `503` reporting when `model_vgg.pt` is missing.

### Bug 2: Frontend Fabricated Predictions When Backend Was Offline
- **Before:** `BrainDisease.js` (`generateBrainInference`), `EyeDisease.js` (`generateEyeInference`), and `BoneFracture.js` (`generateClientSideInference`) returned hardcoded predictions and pixel-brightness/RGB-ratio guesses when backend calls failed; `BrainDisease.js` also hardcoded a green `"Model Online"` indicator even when offline, and Tab 4 PDF reports fell back to static strings (`GLIOMA 98.36%`, `Forearm Fracture 96.4%`).
- **Fix:** Removed all client-side inference fabrications (`generateBrainInference`, `generateEyeInference`, `generateClientSideInference`), restored `timeout: 30000` in `frontend/src/api.js`, implemented real error banners when the ML backend is unreachable or returns `400`/`503`, and wired `BoneFracture.js` PDF export to `jsPDF`.

### Bug 3: Mislabeled / Synthetic Sample Images in `frontend/public/samples/`
- **Finding:**
  - `frontend/public/samples/eye/*.jpg` were generated synthetically by `create_retina_samples.py` using `PIL.ImageDraw.ellipse`. Genuine VGG-16 (`eye_disease_model.h5`) properly flags `diabetic_retinopathy.jpg` (synthetic dots) as `Unknown` (93.51%).
  - `frontend/public/samples/bone/forearm_fracture.jpg` is identical to `test1.jpg` (which depicts a **shoulder/humerus** radiograph), `wrist_fracture.jpg` is identical to `test2.jpg` (which depicts a **forearm** shaft fracture, detected by `yolov8.pt` at 76.46%), `elbow_fracture.jpg` is identical to `test3.jpg` (a **hand/finger** radiograph), and `normal_bone.jpg`, `humerus_fracture.jpg`, `shoulder_fracture.jpg`, `fingers_fracture.jpg` are synthetic grayscale `L`-mode drawings.

### Bug 4: Faster R-CNN `num_classes=7` Background Label Collision & Legacy `rcnnres.py` Bugs
- **Finding:** Both `Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb` and `bone_fracture_detection/rcnnres.py` set `FastRCNNPredictor(in_features, num_classes=7)` while passing dataset labels `0..6` (`classes[0] = 'elbow positive'`). Torchvision Faster R-CNN reserves label `0` for `__background__`, preventing `Resnet.pt` from ever predicting `elbow positive` (verified in `Transfer Learning -Test (1).ipynb` outputs where `yp = {1, 2, 4, 5}`). `rcnnres.py` also used invalid `preTrained=True`, un-assigned `content.half()`, and `torch.argmax(annotation["scores"][0])`.
- **Fix:** `model_loader.py` preprocesses `Resnet.pt` inputs identically to training (`256x256`), applies `torchvision.ops.nms(..., 0.45)`, rescales boxes back to `(W, H)`, surfaces an explicit warning regarding class `0`, and a fixed 8-class Colab training notebook was added at `notebooks/colab/Bone_Fracture_FasterRCNN_Fixed_Colab_Training.ipynb`.

### Bug 5: Hardcoded Secrets & Latent `logger` `NameError` in `app.py`
- **Before:** `app.py` contained hardcoded `'your-secret-key-change-this-in-production'`, `'jwt-secret-key-change-this-in-production'`, placeholder Gmail SMTP credentials, and referenced undefined `logger.warning(...)` in `/api/auth/google`.
- **Fix:** Replaced with environment variables + `secrets.token_hex(32)` runtime fallback and initialized Python `logging`.

---

## 4. Duplicate & Redundant Artifacts Identified (Preserved for Reference)

- `notebooks/1_Brain_Tumor_Detection_EfficientNet_B0.ipynb` == `brain_cancer_detection/notebooks/Brain_Tumor_Detection_EfficientNet_B0.ipynb`
- `notebooks/2_Eye_Disease_Detection_VGG16.ipynb` == `eye_disease_detection/models/eye_diseases_detection_vgg16.ipynb`
- `notebooks/3_Bone_Fracture_Faster_RCNN_ResNet.ipynb` == `bone_fracture_detection/notebooks/Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb`
- `notebooks/4_Bone_Fracture_VGG16_Transfer_Learning.ipynb` == `bone_fracture_detection/notebooks/vgg_16_final.ipynb`
- `notebooks/Bone_Fracture_Transfer_Learning_Test.ipynb` == `bone_fracture_detection/notebooks/Transfer Learning -Test (1).ipynb`
- `notebooks/Bone_Fracture_VGG_Transfer_Learning.ipynb` == `bone_fracture_detection/notebooks/VGG_Transfer_Learning.ipynb`
- `weights/efficientnet_b0.pth` == `brain_cancer_detection/weights/efficientnet_b0.pth` (SHA256 `920fabef14eb4b0b...`)
- `models/eye_disease_model.h5` == `eye_disease_detection/models/eye_disease_model.h5` (SHA256 `75b8c79128383cd2...`)
- Legacy standalone apps (`brain_cancer_detection/backend/main.py`, `eye_disease_detection/app.py`, `bone_fracture_detection/app.py`) remain untouched; main unified backend is `app.py` + `model_loader.py`.
