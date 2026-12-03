# Model Training & Jupyter Notebook Verification Report

This audit inspected **all 13 `.ipynb` notebooks** (7 unique notebooks plus 6 copies under `notebooks/`), along with every Python training script in `brain_cancer_detection/scripts/` and `brain_cancer_detection/backend/train_yolo.py`.

---

## 1. Notebook Verification Matrix

| Notebook | Architecture | Dataset Referenced | Colab GPU Metadata | Training Code Present | Execution Evidence (Cell Outputs) | Checkpoint Referenced | Verified Status |
|---|---|---|---|---|---|---|---|
| `brain_cancer_detection/notebooks/Brain_Tumor_Detection_EfficientNet_B0.ipynb` (`notebooks/1_...`) | EfficientNet-B0 (`timm`) | Sample MRI images only | None | **No** (**Inference & Demo Only**) | None (`exec=None`, 0/4 outputs) | Reads `weights/efficientnet_b0.pth` | **Inference-Only Notebook** (actual training done in `scripts/retrain_gpu.py`) |
| `eye_disease_detection/models/eye_diseases_detection_vgg16.ipynb` (`notebooks/2_...`) | VGG-16 + GAP + Dense(256,128,5) | `gunavenkatdoddi/eye-diseases-classification` + `lprdosmil/unsplash-random-images-collection` | Yes (`gpuType: T4`, `accelerator: GPU`) | **Yes** (`model.fit()`, Adam `1e-5`, EarlyStopping, ReduceLROnPlateau, class weights) | Yes (12/15 cells have saved outputs; `Epoch 1..10` stream, val acc peak `0.8072`, classification report accuracy `0.81` on 1,001 val samples) | Saves `models/eye_disease_model.h5` | **Verified Training + Saved Checkpoint Matches Disk** |
| `bone_fracture_detection/notebooks/Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb` (`notebooks/3_...`) | Faster R-CNN ResNet-50 FPN (`num_classes=7`) | `pkdarabi/bone-fracture-detection-computer-vision-project` (3,641 train images) | Yes (`A100-SXM4-40GB`, `accelerator: GPU`) | **Yes** (`trainarc`, `evalarc`, Adam `3e-5`, 30 epochs) | **Interrupted in Epoch 1** (`6% 13/228 [04:56]` -> `KeyboardInterrupt` in Cell 25) | `/content/drive/.../Fast RCNN/model.pt` (**NOT saved in this run**) | **Incomplete Training Run** (`weights/Resnet.pt` originated externally from `ashita03` Drive) |
| `bone_fracture_detection/notebooks/Transfer Learning -Test (1).ipynb` (`notebooks/Bone_Fracture_Transfer_Learning_Test.ipynb`) | Faster R-CNN ResNet-50 FPN (`num_classes=7`) | `Data/test` (169 images observed in `y_true` length) | Yes (`gpuType: V100`, `accelerator: GPU`) | **No** (**Evaluation / Inference Only**) | Yes (8/15 cells; shows `yt={0,1,2,4,5,6}` vs `yp={1,2,4,5}` proving class `0` never predicted) | Loads `FullyTrainedModel.pt` | **Evaluation-Only Notebook** |
| `bone_fracture_detection/notebooks/vgg_16_final.ipynb` (`notebooks/4_...`) | SSD300 VGG-16 (`num_classes=7` modified headers + unused `.classifier`) | `/content/drive/.../aa_nn_project/Data` (3,631 train images) | Yes (`gpuType: T4`, `papermill` 7,704s) | **Yes** (`trainarc`, `evalarc`, Adam `5e-5`, 20 epochs) | Yes (7/15 cells; completed all 20 epochs, `Best Val Loss: 5.1762` at Epoch 3, saved `FullyTrainedModel.pt`) | `Trained_Models/model.pt` & `FullyTrainedModel.pt` | **Trained in Notebook, Checkpoint (`model_vgg.pt`) Missing from Repo** |
| `bone_fracture_detection/notebooks/VGG_Transfer_Learning.ipynb` (`notebooks/Bone_Fracture_VGG_Transfer_Learning.ipynb`) | SSD300 VGG-16 (`num_classes=7`) | `NEW_DATA/test` (169 images) | Yes (`gpuType: T4`, `accelerator: GPU`) | **No** (**Evaluation / Inference Only**) | Yes (8/16 cells; `yt={0,1,2,4,5,6}`, `yp={1,2,4,5,6}`) | Loads `FullyTrainedModel (1).pt` | **Evaluation-Only Notebook** |
| `notebooks/5_Health_Diagnosis_MultiModal_Inference_Pipeline.ipynb` | Multi-Modal API Client | Local sample files | None | **No** (**API Test Client Only**) | None (`exec=None`, 0/5 outputs) | Calls `localhost:5000/api/*` | **Demo Client Only** |

---

## 2. Python Training Scripts Verification (Outside Notebooks)

### Brain Cancer (`brain_cancer_detection/scripts/`)
- **`retrain_gpu.py`**: Full PyTorch AMP mixed-precision retraining script using `datasets/brain_mri/Training` and `Testing`, `WeightedRandomSampler`, `CrossEntropyLoss(weight=[5.0, 1.2, 1.5, 1.2])`, `AdamW(lr=3e-5)`, `CosineAnnealingLR(T_max=20)`, and best-val-loss checkpoint saving to `weights/efficientnet_b0.pth`. Built for NVIDIA RTX 5060 Blackwell (`sm_120`).
- **`train_classifier.py`**, **`train_balanced.py`**, **`train_fast.py`**, **`train_high_util.py`**, **`train_robust.py`**, **`train_stable.py`**, **`train_ultimate.py`**, **`refine_classifier.py`**: Historical iterative PyTorch training experiments saving to `weights/efficientnet_b0.pth`. Note that datasets (`datasets/brain_mri/`) are excluded from the repository (`.gitignore` / omitted due to size), so `weights/efficientnet_b0.pth` on disk is pre-trained and verified directly against inference & external architecture compatibility.
- **`brain_cancer_detection/backend/train_yolo.py`**: Trained `yolov8n.pt` for 50 epochs on `brain-tumor-mri-2/data.yaml`; `brain_cancer_detection/backend/runs/detect/train4/results.csv` records all 50 epochs completing (`Epoch 50: precision=0.9465, recall=0.90326, mAP50=0.95487, mAP50-95=0.78048`).

### Bone YOLOv8m (`weights/yolov8.pt`)
- No YOLOv8 training `.ipynb` was originally included in `bone_fracture_detection/notebooks/`. However, inspecting `weights/yolov8.pt` `train_args` inside the checkpoint confirms it was trained with Ultralytics on `/content/drive/MyDrive/Colab Notebooks/Data/FullBoneFracture/data.yaml` using base `yolov8m.pt`, `epochs=100`, `imgsz=640`, `batch=32`, `optimizer=AdamW`, `cos_lr=True`, 7 classes.

---

## 3. Reproducible Colab Training Pipelines Added (`notebooks/colab/`)

To address the incomplete Faster R-CNN run, the `num_classes=7` background-collision bug, and the missing SSD/YOLOv8 notebooks, three clean Google Colab training notebooks were created:
1. `notebooks/colab/Bone_Fracture_FasterRCNN_Fixed_Colab_Training.ipynb` (`num_classes=8` with `+1` label offset, duplicate-image overlap audit, full train/val loops, `MeanAveragePrecision`, confusion matrix)
2. `notebooks/colab/Bone_Fracture_SSD_VGG16_Fixed_Colab_Training.ipynb` (`num_classes=8` via `SSDClassificationHead`, exports `model_vgg.pt`)
3. `notebooks/colab/Bone_Fracture_YOLOv8_Colab_Training.ipynb` (reproducible `yolov8m.pt` training on Kaggle dataset + separate `split='test'` `mAP` evaluation)
