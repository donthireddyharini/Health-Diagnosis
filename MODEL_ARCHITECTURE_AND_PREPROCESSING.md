# Model Architecture and Preprocessing Specification

Every diagnostic modality in **Health Diagnosis** uses a strictly isolated preprocessing pipeline matched to its training pipeline inside `model_loader.py`.

---

## 1. Shared Upload & Image Integrity Validation (`validate_and_load_image`)
Before modality-specific transforms run:
1. Rejects empty byte payloads (`0` bytes) -> HTTP `400`.
2. Rejects files exceeding `16 MB` (`16 * 1024 * 1024` bytes) -> HTTP `400`.
3. Runs `PIL.Image.open(...).verify()` to detect truncated or corrupt files (`UnidentifiedImageError`) -> HTTP `400`.
4. Restricts image format to `JPEG`, `JPG`, `PNG`, `BMP`, `WEBP`, `TIFF` -> HTTP `400` otherwise.
5. Applies `ImageOps.exif_transpose()`, composites transparent `RGBA` / `LA` / `P` images over black background, and converts grayscale (`L`) or color to canonical `RGB`.

---

## 2. Brain Cancer Module — NeuroScan AI
- **Model Architecture:** `timm.create_model("efficientnet_b0", pretrained=False, num_classes=4)`
- **Checkpoint:** `weights/efficientnet_b0.pth` (`OrderedDict`, 360 tensors, final linear head `[4, 1280]`)
- **Dataset Order (`ImageFolder` alphabetical):** `['glioma', 'meningioma', 'notumor', 'pituitary']`
- **Class Mapping:**
  - Index `0` -> `GLIOMA`
  - Index `1` -> `MENINGIOMA`
  - Index `2` -> `HEALTHY`
  - Index `3` -> `PITUITARY`
- **Preprocessing Pipeline (Exact Match to `retrain_gpu.py` `VAL_TRANSFORM` & `validate_model.py`):**
  1. Convert to `RGB`
  2. `transforms.Resize((224, 224))`
  3. `transforms.ToTensor()` (`float32` scaled `[0.0, 1.0]`, shape `(3, 224, 224)`)
  4. `transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225])`
  5. Unsqueeze batch dimension -> `(1, 3, 224, 224)`
- **Inference Post-Processing:** Softmax over 4 logits (`dim=1`). If `max_prob < 0.75`, output is safety-gated to `INCONCLUSIVE` while preserving the 4-class probability distribution.

---

## 3. Eye Disease Module — OphthaScan AI
- **Model Architecture:** TensorFlow/Keras `Functional` model: `VGG16(include_top=False, input_shape=(224,224,3))` -> `GlobalAveragePooling2D` -> `Dense(256, relu)` -> `Dropout(0.5)` -> `Dense(128, relu)` -> `Dropout(0.3)` -> `Dense(5, softmax)`
- **Checkpoint:** `models/eye_disease_model.h5` (14,879,557 total parameters; 169,508,672 B)
- **Exact `train_data.class_indices` from `eye_diseases_detection_vgg16.ipynb` Cell 19:**
  - `0`: `Unknown`
  - `1`: `Cataract` (`cataract`)
  - `2`: `Diabetic Retinopathy` (`diabetic_retinopathy`)
  - `3`: `Glaucoma` (`glaucoma`)
  - `4`: `Normal` (`normal`)
- **Preprocessing Pipeline (Exact Match to `ImageDataGenerator(rescale=1./255)`):**
  1. Convert to `RGB`
  2. Resize to `(224, 224)`
  3. Convert to `np.float32` and divide by `255.0` (range `[0.0, 1.0]`) — **Note:** Does *not* use Caffe BGR `vgg16.preprocess_input` because training used `ImageDataGenerator(rescale=1./255)`.
  4. Expand batch axis -> `(1, 224, 224, 3)`
- **Post-Processing:** Argmax over 5-class softmax probabilities, top-3 sorted predictions, low-confidence warning (`< 70%`), and explicit `Unknown` out-of-distribution alert.

---

## 4. Bone Fracture Module — OsteoVision AI

### Active Primary Model: `YoloV8` (`weights/yolov8.pt`)
- **Architecture:** Ultralytics **YOLOv8m** (`nc=7`, `depth_multiple=0.67`, `width_multiple=0.75`)
- **Class Mapping (`yolo.names`):**
  - `0`: `elbow positive`
  - `1`: `fingers positive`
  - `2`: `forearm fracture`
  - `3`: `humerus fracture`
  - `4`: `humerus`
  - `5`: `shoulder fracture`
  - `6`: `wrist positive`
- **Preprocessing & Inference:** RGB `PIL.Image` passed to `yolo.predict(img, conf=eff_thresh, imgsz=640, augment=True)` with letterbox scaling, NMS, and coordinate inverse-projection back to original `(W, H)`.

### Secondary Model: `FastRCNN with ResNet` (`weights/Resnet.pt`)
- **Architecture:** Torchvision `fasterrcnn_resnet50_fpn` with `FastRCNNPredictor(1024, num_classes=7)`
- **Preprocessing (Exact Match to `Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb` `FractureData`):**
  1. Resize to `(256, 256)` (`IS=256`)
  2. `ToTensor()` (`float32` RGB `[0.0, 1.0]`, shape `(1, 3, 256, 256)`)
  3. Apply `torchvision.ops.nms(..., iou_threshold=0.45)`, filter by `score >= threshold`, and rescale boxes by `(W/256.0, H/256.0)`.
- **Known Architectural Limitation:** Trained with `num_classes=7` while labels are `0..6`, causing class `0` (`elbow positive`) to collide with Faster R-CNN background index `0`. Surface warning returned on inference; use `notebooks/colab/Bone_Fracture_FasterRCNN_Fixed_Colab_Training.ipynb` (`num_classes=8`) for retraining.

### Tertiary Model: `VGG16` (`SSD300`)
- **Status:** Checkpoint `weights/model_vgg.pt` does not exist on disk. Backend cleanly rejects with HTTP `503` without fabricating results.
