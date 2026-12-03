# Google Colab Reproducible Training Guide

Use Google Colab (T4 / L4 / A100 GPU) to reproduce or improve any of the three models cleanly.

---

## 1. Brain Cancer (EfficientNet-B0, PyTorch)
- **Existing Verified Script:** `brain_cancer_detection/scripts/retrain_gpu.py` (or run in Colab).
- **Dataset:** Kaggle `masoudnickparvar/brain-tumor-mri-dataset` (`Training` + `Testing`, 4 folders: `glioma`, `meningioma`, `notumor`, `pituitary`).
- **Keep Class Order Identical:** `['GLIOMA', 'MENINGIOMA', 'HEALTHY', 'PITUITARY']` matching `ImageFolder` alphabetical sorting (`glioma=0, meningioma=1, notumor=2, pituitary=3`).
- **Existing Checkpoint Status:** `weights/efficientnet_b0.pth` is already verified and operational; **retraining is not required** unless fine-tuning on new institutional MRI scans.

---

## 2. Eye Disease (VGG-16, TensorFlow/Keras)
- **Existing Training Notebook:** `eye_disease_detection/models/eye_diseases_detection_vgg16.ipynb`.
- **Important Recommended Improvement Before Retraining:**
  1. Separate `validation_datagen = ImageDataGenerator(rescale=1./255)` (NO random rotation/brightness/zoom on validation data) and carve out an un-augmented test split.
  2. Plot confusion matrices using `list(train_data.class_indices.keys())` (`['Unknown', 'cataract', 'diabetic_retinopathy', 'glaucoma', 'normal']`) so axis labels match numeric indices `0..4`.
- **Existing Checkpoint Status:** `models/eye_disease_model.h5` is verified and matches `EYE_CATEGORIES` index-for-index.

---

## 3. Bone Fracture Detection (Colab Notebooks in `notebooks/colab/`)

Three clean, fixed Google Colab notebooks have been added under `notebooks/colab/`:

1. **`notebooks/colab/Bone_Fracture_YOLOv8_Colab_Training.ipynb`**
   - Downloads `pkdarabi/bone-fracture-detection-computer-vision-project` via `kagglehub`.
   - Trains `yolov8m.pt` (`imgsz=640`, `AdamW`, `cos_lr=True`) with validation patience.
   - Evaluates strictly on `split='test'` (`mAP@0.5`, `mAP@0.5:0.95`) and exports `yolov8.pt`.

2. **`notebooks/colab/Bone_Fracture_FasterRCNN_Fixed_Colab_Training.ipynb`**
   - **Fixes `num_classes=8`** (`0 = __background__`, `1..7 = original classes + 1`) so `elbow positive` (`class_id 0` in YOLO txt) is no longer swallowed as background.
   - Audits MD5 image hashes across `train`/`valid`/`test` to flag cross-split duplicates.
   - Evaluates `MeanAveragePrecision` (`mAP@0.5`, `mAP@0.5:0.95`) and per-class precision/recall/F1 on the separate test split.
   - **Note:** If you deploy the new 8-class `Resnet_fixed_8class.pt`, update `FastRCNNPredictor(in_features, num_classes=8)` and subtract 1 from predicted labels in `model_loader.py`!

3. **`notebooks/colab/Bone_Fracture_SSD_VGG16_Fixed_Colab_Training.ipynb`**
   - Replaces `vgg_16_final.ipynb`'s broken header replacement with `SSDClassificationHead(..., NUM_CLASSES=8)` at native `300x300` resolution.
   - Exports `weights/model_vgg.pt` needed to enable the `VGG16` option in `/api/bone/predict`.
