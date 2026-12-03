# Known Limitations, Security Advisories & Open Items

## 1. Model & Dataset Limitations

1. **Bone Fracture `VGG16` (SSD300) Weights Missing:**
   - `weights/model_vgg.pt` (referenced in `bone_fracture_detection/vgg.py`) is not included in the repository. Calling `POST /api/bone/predict` with `model_name="VGG16"` returns **HTTP 503** with instructions to train/export it via `notebooks/colab/Bone_Fracture_SSD_VGG16_Fixed_Colab_Training.ipynb`.
2. **Bone Fracture `FastRCNN with ResNet` (`weights/Resnet.pt`) 7-Class Background Collision:**
   - `Resnet.pt` was originally trained with `num_classes=7` while passing labels `0..6`. Torchvision Faster R-CNN treats label `0` (`elbow positive`) as `__background__`, so `Resnet.pt` cannot emit `elbow positive` predictions. Use `YoloV8` (`weights/yolov8.pt`, YOLOv8m) as the primary detector, or retrain ResNet using `notebooks/colab/Bone_Fracture_FasterRCNN_Fixed_Colab_Training.ipynb` (`num_classes=8`).
3. **Synthetic Demo Images in `frontend/public/samples/`:**
   - **Eye:** `frontend/public/samples/eye/*.jpg` were synthetically drawn by `create_retina_samples.py` using PIL shapes rather than real retinal fundus photographs. Running the real `eye_disease_model.h5` CNN against those synthetic images can yield low confidence or `Unknown` (`93.51%` on synthetic `diabetic_retinopathy.jpg`). Upload genuine clinical retinal fundus scans for meaningful predictions.
   - **Bone:** `forearm_fracture.jpg` (`test1.jpg`), `wrist_fracture.jpg` (`test2.jpg`), and `elbow_fracture.jpg` (`test3.jpg`) have mismatched sample filenames relative to their actual X-ray anatomy (`test2.jpg` is actually a mid-shaft forearm fracture detected at `76.46%` by `yolov8.pt`), and `normal_bone.jpg`, `humerus_fracture.jpg`, `shoulder_fracture.jpg`, and `fingers_fracture.jpg` are synthetic grayscale drawings. Backend inference completely ignores filenames/presets and runs purely on pixel tensors.
4. **Full Kaggle Datasets Not Committed in Git:**
   - Raw datasets (`datasets/brain_mri`, Eye dataset, Kaggle Bone dataset) are too large for Git and are not present on disk; therefore full-dataset test-split metrics in `MODEL_EVALUATION_REPORT.md` rely on notebook logs/documentation plus live verification on repository sample images.
5. **External Model Hosting Requirement for Vercel:**
   - Frontend deployed on Vercel (`https://health-diagnosis-one.vercel.app/`) requires `REACT_APP_API_URL` to point to a deployed ML backend (`app.py`, >= 2–4 GB RAM). Until a cloud ML backend URL is configured on Vercel, Vercel cannot run local `localhost:5000` inference for remote visitors.

---

## 2. Security & Privacy Advisories

1. **Credential Rotation Required (`GOOGLE_CLIENT_SECRET`):**
   - Although git history (`git log --all -S GOCSPX`) confirms zero commits containing `GOCSPX` (GitHub Push Protection blocked earlier push attempts), a Google OAuth `Client secret` was previously displayed in user-uploaded chat screenshots and `.env` locally. **Rotate/revoke this client secret in Google Cloud Console** and generate fresh credentials before production use.
2. **Backend Secret Management Fixed:**
   - Hardcoded fallback `SECRET_KEY` and `JWT_SECRET_KEY` strings in `app.py` were replaced with `os.environ.get(...)` plus ephemeral runtime `secrets.token_hex(32)` fallback for local runs. Always set explicit strong `SECRET_KEY` and `JWT_SECRET_KEY` env vars in production so JWT tokens survive server restarts.
3. **Google Auth Token Fallback Notice (`GoogleAuthButton.js`):**
   - `GoogleAuthButton.js` decodes the signed Google Identity Services credential when the Flask backend is unreachable to allow UI navigation on Vercel static hosting. Note that such client-only sessions do *not* possess a Flask-issued JWT (`getProfile`/`consultations` require a reachable backend issuing `/api/auth/google` JWTs).
4. **Uploaded Medical Imagery Privacy:**
   - `model_loader.py` processes all diagnostic uploads purely **in memory (`io.BytesIO`)** without persisting patient images to disk in `/api/*/predict`, avoiding unencrypted PHI accumulation on the server.
5. **Medical Disclaimer:**
   - All predictions from EfficientNet-B0, VGG-16, YOLOv8m, and Faster R-CNN are **educational computer-aided decision-support demonstrations only**, not cleared clinical medical diagnoses.
