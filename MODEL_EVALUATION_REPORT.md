# Model Evaluation and Scientific Validation Report

This report separates **historical metrics reported in source documentation**, **observed metrics inside saved notebook/training logs**, and **current live verification on available repository samples**, without fabricating unmeasured numbers.

---

## 1. Brain Cancer Detection — EfficientNet-B0 (`weights/efficientnet_b0.pth`)

- **Reported Historical Metrics (`brain_cancer_detection/README.md` & `EVAL.md`):**
  - Training dataset: Brain Tumour MRI Dataset (`masoudnickparvar/brain-tumor-mri-dataset`, 7,023 images across Training/Testing splits).
  - Reported internal Top-1 accuracy: `95.6%`; external unseen accuracy: `83.3%` on 30 random samples from Figshare Navoneel Chakrabarty binary MRI dataset.
- **Scientific Validity Check:**
  - `brain_cancer_detection/scripts/validate_model.py` and `validate_external.py` properly separate `Training` vs `Testing` directories and an independent external dataset (`Figshare`).
  - However, `datasets/` is excluded from git (`.gitignore`), so the full 7,023-image / external test splits could not be re-evaluated locally in this audit without re-downloading from Kaggle.
- **Observed Unused Companion Checkpoint (`brain_cancer_detection/backend/runs/detect/train4/results.csv`):**
  - Trained 50 epochs (`YOLOv8n`) on `brain-tumor-mri-2/data.yaml`: Epoch 50 logged `precision=0.9465`, `recall=0.90326`, `mAP@0.5=0.95487`, `mAP@0.5:0.95=0.78048`.
- **Current Sample Inference Verification (4 Held-Out MRI Samples in `frontend/public/samples/`):**
  - `glioma.jpg`: `GLIOMA` (`98.36%`)
  - `meningioma.jpg`: `MENINGIOMA` (`98.05%`)
  - `pituitary.jpg`: `PITUITARY` (`99.43%`)
  - `healthy.jpg`: `HEALTHY` (`99.75%`)

---

## 2. Eye Disease Detection — VGG-16 (`models/eye_disease_model.h5`)

- **Observed Validation Outputs (`eye_disease_detection/models/eye_diseases_detection_vgg16.ipynb`, Cell 34):**
  - Dataset: `gunavenkatdoddi/eye-diseases-classification` + 1,000 Unsplash random images (`Unknown`). Split: `4,018` train (80%) / `1,001` validation (20%).
  - **Recorded Classification Report (on `val_data`, n = 1,001):**
    - `Unknown`: Precision `0.99`, Recall `0.99`, F1 `0.99`, Support `160`
    - `cataract`: Precision `0.87`, Recall `0.86`, F1 `0.87`, Support `207`
    - `diabetic_retinopathy`: Precision `0.84`, Recall `0.88`, F1 `0.86`, Support `219`
    - `glaucoma`: Precision `0.71`, Recall `0.59`, F1 `0.64`, Support `201`
    - `normal`: Precision `0.68`, Recall `0.75`, F1 `0.71`, Support `214`
    - **Overall Validation Accuracy:** `0.81` (`81%`), **Macro Avg F1:** `0.81`, **Weighted Avg F1:** `0.81`.
- **Scientific Audit Caveats Identified:**
  1. **Validation Augmentation Leakage:** `ImageDataGenerator(..., validation_split=0.2, rotation_range=25, ...)` applied heavy training augmentations to the **validation** split too, and evaluated on the validation split (`val_data`) rather than a strict third held-out test set without augmentation.
  2. **Confusion Matrix Label Bug in Notebook Cell 37:** Cell 37 passed `CATEGORIES` (`["cataract", ..., "Unknown"]`) instead of `list(train_data.class_indices.keys())` (`["Unknown", "cataract", ...]`), mislabeling the saved heatmap axes despite `app.py` / Cell 34 using the correct `class_indices` order!
  3. **Glaucoma vs Normal Overlap:** Glaucoma recall (`0.59`) and Normal precision (`0.68`) show significant clinical overlap, reinforcing the importance of the `<70%` low-confidence warning.
  4. **Synthetic Demo Images:** `frontend/public/samples/eye/*.jpg` were generated synthetically via `create_retina_samples.py`; full accuracy evaluation requires real retinal fundus datasets (e.g., `gunavenkatdoddi/eye-diseases-classification`).

---

## 3. Bone Fracture Detection

### 3A. YOLOv8m (`weights/yolov8.pt`)
- **Checkpoint Provenance:** Trained for `100` epochs on `/content/drive/MyDrive/Colab Notebooks/Data/FullBoneFracture/data.yaml` at `imgsz=640`, `batch=32`, `AdamW`, `cos_lr=True`. Exact `results.csv` from that Colab run was not stored in the repo.
- **Live Verification on Authentic X-rays (`bone_fracture_detection/test_images/`):**
  - `test2.jpg` (`159x512`, real fractured forearm X-ray): Detects `forearm fracture` at **`76.46%`** (`augment=True`, box `[91, 159, 124, 217]`) and `61.42%` (`augment=False`).
  - `test1.jpg` (`420x512`, shoulder/humerus X-ray): Low-confidence detection (`humerus`, `11.7%`), correctly falling below default `0.25` threshold when strict threshold is active.
  - `test3.jpg` (`173x512`, hand/finger X-ray): Detects `fingers positive` at `21.27%` (`augment=True`).

### 3B. Faster R-CNN ResNet-50 (`weights/Resnet.pt`)
- **Scientific Audit Findings (`Transfer Learning -Test (1).ipynb` & `Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb`):**
  - The training notebook in `bone_fracture_detection/notebooks/` interrupted during Epoch 1 (`13/228`), while `Transfer Learning -Test (1).ipynb` evaluated an external `FullyTrainedModel.pt` across 169 test images:
    - `set(y_true) = {0, 1, 2, 4, 5, 6}`
    - `set(y_pred) = {1, 2, 4, 5}` -> **Class `0` (`elbow positive`) achieved `0%` recall** because `num_classes=7` reserved label `0` as Faster R-CNN background!
  - Quantitative mAP@0.5 / mAP@0.5:0.95 was never computed in the original notebooks (only top-1 first-box classification confusion matrix with zero NMS or score thresholding).

### 3C. SSD300 VGG-16 (`vgg_16_final.ipynb`)
- **Notebook Loss History:** Trained 20 epochs on T4 (`Best Val Loss: 5.1762` at Epoch 3; validation loss rose to `5.602` by Epoch 20 indicating overfitting after Epoch 3). Shares the same `num_classes=7` background-class bug, and `model_vgg.pt` is absent from `weights/`.
- **Patient-Level Leakage Warning:** Dataset filenames in Kaggle's Roboflow-exported `pkdarabi/bone-fracture-detection-computer-vision-project` sometimes split augmented views of the same patient across `train`/`valid`/`test` unless deduplicated/grouped by patient ID (`Bone_Fracture_*` hash audit added to `notebooks/colab/`).
