# Deployment & Environment Compatibility Guide

## 1. Critical Deployment Architecture Constraint (Vercel vs ML Backend)

Empirical memory and dependency measurements taken during end-to-end verification (`tests/test_end_to_end.py`):
- Combined ML runtime RSS memory with Brain (`EfficientNet-B0`), Eye (`VGG-16`), and Bone (`YOLOv8m` + `Faster R-CNN ResNet-50`) loaded: **`1655.55 MB` (~1.66 GB RAM)**
- Combined model weights size on disk: **`~403 MB`** (`16.3 MB` + `169.5 MB` + `52.0 MB` + `165.8 MB`)
- Framework stack: Python 3.10–3.13, `torch`, `torchvision`, `timm`, `tensorflow`/`keras`, `ultralytics`, `opencv-python-headless`.

### Why Vercel Serverless Cannot Run the Python ML Backend Directly
1. Vercel Python Serverless Functions enforce a **250 MB unzipped deployment limit** — PyTorch + TensorFlow + Ultralytics + 403 MB of weights far exceed this limit.
2. Static frontend hosting on **Vercel (`https://health-diagnosis-one.vercel.app/`)** must point `REACT_APP_API_URL` to a dedicated **ML Backend API server** with **>= 4 GB RAM** (e.g., Render Standard, Railway, AWS ECS/Fargate, Google Cloud Run `4Gi` / `2 vCPU`, or Hugging Face Spaces).
3. Previously, client-side heuristic fallbacks masked an offline backend with fabricated results; those fallbacks have been **removed** so the UI strictly requires a live ML backend.

---

## 2. Recommended Production Topology

```
[ React 18 SPA on Vercel ]  --(HTTPS REST JSON + Multipart)-->  [ Flask ML API (`app.py` + `model_loader.py`) on Cloud Run / Render / EC2 (4GB+ RAM) ]
```

### Environment Variables

#### Backend (`.env` on ML Host — NEVER commit to Git)
```env
SECRET_KEY=<generate-strong-64-char-random-hex>
JWT_SECRET_KEY=<generate-strong-64-char-random-hex>
DATABASE_URI=sqlite:///health_diagnosis.db
GOOGLE_CLIENT_ID=<your-oauth-client-id>.apps.googleusercontent.com
GOOGLE_CLIENT_SECRET=<rotated-oauth-client-secret>
MAIL_SERVER=smtp.gmail.com
MAIL_PORT=587
MAIL_USE_TLS=true
MAIL_USERNAME=
MAIL_PASSWORD=
SKIP_MODEL_PRELOAD=0
```

#### Frontend (`frontend/.env` / Vercel Environment Variables)
```env
REACT_APP_API_URL=https://<your-ml-backend-domain>/api
REACT_APP_GOOGLE_CLIENT_ID=<your-oauth-client-id>.apps.googleusercontent.com
CI=false
GENERATE_SOURCEMAP=false
```

---

## 3. Local Full-Stack Startup Verification

### Terminal 1 — Python ML & API Backend (`http://localhost:5000`)
```bash
python -m venv venv
# Windows: venv\Scripts\activate  |  Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
python app.py
```
Verify backend health:
```bash
curl http://localhost:5000/api/health
```

### Terminal 2 — React Frontend (`http://localhost:3000`)
```bash
cd frontend
npm install
npm start
```

---

## 4. Dependency Compatibility Notes
- **Tested Working Stack (Windows x64):** Python `3.13.5`, `torch 2.14.1+cpu`, `torchvision 0.29.1+cpu`, `timm 1.0.31`, `tensorflow 2.21.0`, `keras 3.15.1`, `ultralytics 8.4.184`, `opencv 5.0.0`, `numpy 2.2.2`, `pillow 11.1.0`, `flask 3.1.3`.
- **Linux Server Deployment:** Use `opencv-python-headless` (already specified in `requirements.txt`) to avoid `libGL.so.1` missing shared-library crashes inside slim Docker containers.
- **Lazy vs Eager Loading:** For lower startup latency or memory-constrained hosts where only one modality is queried, set `SKIP_MODEL_PRELOAD=1` so each model loads lazily on its first prediction request and remains cached thereafter.
