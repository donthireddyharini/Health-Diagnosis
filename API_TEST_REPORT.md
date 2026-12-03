# API & End-to-End Integration Test Report

**Test Suite:** `tests/test_end_to_end.py`  
**Execution Command:** `python tests/test_end_to_end.py`  
**Result:** **7 / 7 test cases PASSED (`OK` in 27.710s)**  
**Frontend Build Command:** `cd frontend && npm run build` -> **Compiled successfully (0 errors, 0 warnings)**

---

## 1. Verification Matrix

| Test | Brain (`EfficientNet-B0`) | Eye (`VGG-16`) | Bone (`YOLOv8m` / `Faster R-CNN`) |
|---|---|---|---|
| **Model loads** | PASS (`weights/efficientnet_b0.pth` on CPU) | PASS (`models/eye_disease_model.h5` `(224,224,3)->(5,)`) | PASS (`yolov8.pt`, `Resnet.pt`); `VGG16` (`model_vgg.pt`) returns `503` cleanly |
| **Preprocessing works** | PASS (RGB, Grayscale `L`, `RGBA` -> `224x224` ImageNet norm) | PASS (`RGB`, `224x224`, `float32 / 255.0`) | PASS (YOLOv8 letterbox 640 / ResNet `256x256` + scale-back) |
| **Inference works** | PASS (`93.54 ms` warm) | PASS (`282.56–701.52 ms` warm) | PASS (`1017.85 ms` warm YOLO, `2171.18 ms` warm ResNet) |
| **Correct class mapping** | PASS (`glioma->GLIOMA`, `meningioma->MENINGIOMA`, `pituitary->PITUITARY`, `healthy->HEALTHY`) | PASS (Matches `train_data.class_indices` `{'Unknown':0, 'cataract':1, ...}`) | PASS (`yolo.names` 0..6 exact match; no filename/case hints) |
| **API works** | PASS (`GET /api/brain/health`, `POST /api/brain/predict`) | PASS (`GET /api/eye/health`, `POST /api/eye/predict`) | PASS (`GET /api/bone/health`, `POST /api/bone/predict`) |
| **Invalid image handling** | PASS (HTTP `400` on missing, empty bytes, corrupt payload) | PASS (HTTP `400` on missing, empty bytes, corrupt payload) | PASS (HTTP `400` on missing, empty, corrupt, bad threshold/model; `503` on missing VGG16) |
| **Frontend integration** | PASS (`BrainDisease.js` calls `/api/brain/predict`, no fallback fake outputs) | PASS (`EyeDisease.js` calls `/api/eye/predict`, no fallback fake outputs) | PASS (`BoneFracture.js` calls `/api/bone/predict`, no `case_id`/client Canvas cheat) |

---

## 2. Detailed Observed Test Results

### Brain Cancer (`test_03_brain_real_inference_all_four_classes`)
Tested against genuine MRI samples in `frontend/public/samples/`:
- `glioma.jpg` -> `GLIOMA` (**98.36%**, `all=[98.36, 0.16, 0.48, 0.99]`)
- `meningioma.jpg` -> `MENINGIOMA` (**98.05%**, `all=[1.41, 98.05, 0.21, 0.33]`)
- `pituitary.jpg` -> `PITUITARY` (**99.43%**, `all=[0.03, 0.52, 0.03, 99.43]`)
- `healthy.jpg` -> `HEALTHY` (**99.75%**, `all=[0.15, 0.04, 99.75, 0.05]`)

### Eye Disease (`test_04_eye_real_inference_and_unknown_rejection`)
- 5-class probability vector sums to `100.0%` (±0.5 rounding), `top_3` populated, `Unknown` warning & `<70%` low-confidence warning triggered cleanly when applicable.
- Note: Existing `frontend/public/samples/eye/*.jpg` are synthetic PIL ellipse drawings (`create_retina_samples.py`), not real retinal fundus photographs; on those synthetic images, the real trained VGG-16 flags `diabetic_retinopathy.jpg` as `Unknown` (`93.51%`).

### Bone Fracture (`test_05` & `test_06`)
- Anti-cheating invariance verified: sending `bone_fracture_detection/test_images/test2.jpg` (`159x512` real X-ray) with spoofed filename `"normal_bone.jpg"`, `case_id="normal"`, and `expected_class="shoulder fracture"` returned the exact same real YOLOv8m output (`forearm fracture`, **`76.46%`** confidence, box `[91, 159, 124, 217]`) as `"arbitrary_scan_xyz.jpg"`.
- Verified decoded JPEG annotated image dimensions match original `(159, 512)`.
- Verified `FastRCNN with ResNet` (`Resnet.pt`) loads, runs NMS + box rescaling back to `(159, 512)`, and includes explicit `num_classes=7` background-class warning.
- Verified `VGG16` returns HTTP `503` explaining missing `weights/model_vgg.pt`.

---

## 3. Resource & Latency Measurements (CPU — Native Windows Python 3.13.5)

- **Warm Brain Latency (`EfficientNet-B0`):** `93.54 ms`
- **Warm Eye Latency (`VGG-16`):** `282.56 ms` (post-warmup) / `701.52 ms` (first post-load call)
- **Warm Bone Latency (`YOLOv8m`, `imgsz=640`, `augment=True`):** `1017.85 ms`
- **Warm Bone Latency (`Faster R-CNN ResNet-50`, `256x256`):** `2171.18 ms`
- **Combined Process RSS Memory (All 4 DL Models Cached):** `1655.55 MB` (~1.66 GB RSS; Python traced heap peak `437.76 MB`)
