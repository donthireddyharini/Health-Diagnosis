"""
Central Model Loader & Inference Engine for Health Diagnosis
==========================================================
Provides thread-safe, cached loading, startup/lazy validation, modality-specific
preprocessing matching training pipelines, and genuine neural-network inference for:
  1. Brain Tumor MRI Classification (EfficientNet-B0, PyTorch + timm)
  2. Eye Retinal Disease Classification (VGG-16, TensorFlow / Keras)
  3. Bone Fracture Object Detection (YOLOv8m via Ultralytics; Faster R-CNN ResNet-50 via Torchvision)

Never falls back to dummy outputs, hardcoded predictions, or image-processing heuristics.
"""

from __future__ import annotations

import base64
import io
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger("health_diagnosis.models")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# ── Verified Checkpoint Paths ─────────────────────────────────────────────────
BRAIN_WEIGHTS_CANDIDATES = [
    os.path.join(BASE_DIR, "weights", "efficientnet_b0.pth"),
    os.path.join(BASE_DIR, "brain_cancer_detection", "weights", "efficientnet_b0.pth"),
]
EYE_MODEL_CANDIDATES = [
    os.path.join(BASE_DIR, "models", "eye_disease_model.h5"),
    os.path.join(BASE_DIR, "eye_disease_detection", "models", "eye_disease_model.h5"),
]
BONE_YOLO_WEIGHTS = os.path.join(BASE_DIR, "weights", "yolov8.pt")
BONE_RESNET_WEIGHTS = os.path.join(BASE_DIR, "weights", "Resnet.pt")
BONE_VGG_WEIGHTS = os.path.join(BASE_DIR, "weights", "model_vgg.pt")

MAX_IMAGE_BYTES = 16 * 1024 * 1024  # 16 MB
ALLOWED_IMAGE_FORMATS = {"JPEG", "JPG", "PNG", "BMP", "WEBP", "TIFF"}
DISCLAIMER = "This is an educational AI decision-support prediction, not a clinical medical diagnosis."

# ── Verified Class Mappings (Exact Match to Training Datasets) ────────────────
# Brain: datasets/brain_mri/Training ImageFolder alphabetical order:
# ['glioma', 'meningioma', 'notumor', 'pituitary']
BRAIN_CLASSES = ["GLIOMA", "MENINGIOMA", "HEALTHY", "PITUITARY"]
BRAIN_CONF_THRESHOLD = 0.75

# Eye: eye_diseases_detection_vgg16.ipynb ImageDataGenerator.class_indices:
# {'Unknown': 0, 'cataract': 1, 'diabetic_retinopathy': 2, 'glaucoma': 3, 'normal': 4}
EYE_CATEGORIES = ["Unknown", "Cataract", "Diabetic Retinopathy", "Glaucoma", "Normal"]
EYE_CONF_WARNING_THRESHOLD = 70.0

# Bone: Kaggle FullBoneFracture data.yaml / Faster R-CNN classes list (7 classes 0..6)
BONE_CLASSES = [
    "elbow positive",
    "fingers positive",
    "forearm fracture",
    "humerus fracture",
    "humerus",
    "shoulder fracture",
    "wrist positive",
]

BONE_NAME_MAP = {
    "elbow positive": "Elbow Joint Fracture (Olecranon / Supracondylar)",
    "fingers positive": "Phalangeal Finger Fracture",
    "forearm fracture": "Forearm Fracture (Diaphyseal Radius & Ulna)",
    "humerus fracture": "Humerus Mid-Shaft Fracture",
    "humerus": "Humerus Region (No Fracture Class Label)",
    "shoulder fracture": "Shoulder Fracture (Clavicle / Proximal Humerus)",
    "wrist positive": "Wrist Fracture (Distal Radius / Colles' Fracture)",
}

BONE_CLINICAL_INFO = {
    "elbow positive": {
        "anatomical_region": "Elbow Joint (Distal Humerus / Olecranon)",
        "fracture_type": "Intra-articular / Supracondylar Cortical Break",
        "urgency": "Urgent Orthopedic Evaluation",
        "management": [
            "Posterior long-arm splint immobilization at 90 degrees",
            "Assess neurovascular integrity (radial, median, ulnar nerves)",
            "Urgent orthopedic surgical fixation consultation",
        ],
        "imaging_recommendations": "AP, lateral, and oblique elbow views; CT if intra-articular comminution suspected",
    },
    "fingers positive": {
        "anatomical_region": "Hand / Phalangeal Digits",
        "fracture_type": "Phalangeal Shaft / Tuft Discontinuity",
        "urgency": "Moderate / Splinting Indicated",
        "management": [
            "Aluminum splint immobilization or buddy-taping",
            "Assess rotational deformity and extensor tendon function",
            "Follow-up radiography in 7-10 days to monitor alignment",
        ],
        "imaging_recommendations": "PA, lateral, and oblique views of the isolated digit",
    },
    "forearm fracture": {
        "anatomical_region": "Forearm (Radius and Ulna)",
        "fracture_type": "Diaphyseal Cortical Discontinuity / Both-Bone Fracture",
        "urgency": "High / Closed Reduction vs ORIF",
        "management": [
            "Immediate immobilization in sugar-tong or long-arm splint",
            "Evaluate for compartment syndrome (pain with passive finger extension)",
            "Orthopedic consult for open reduction internal fixation (ORIF)",
        ],
        "imaging_recommendations": "Full-length AP and lateral views of forearm including wrist and elbow joints",
    },
    "humerus fracture": {
        "anatomical_region": "Upper Arm (Humerus Diaphysis)",
        "fracture_type": "Transverse or Spiral Diaphyseal Fracture",
        "urgency": "High / Radial Nerve Risk",
        "management": [
            "Coaptation splint or Sarmiento functional brace",
            "Careful serial assessment of radial nerve function (wrist drop, sensation)",
            "Orthopedic evaluation for intramedullary nailing or plating if unstable",
        ],
        "imaging_recommendations": "Full-length AP and lateral views of the entire humerus",
    },
    "humerus": {
        "anatomical_region": "Upper Arm (Humerus)",
        "fracture_type": "Intact Humerus Label — No Fracture Class Detected",
        "urgency": "Routine Clinical Correlation",
        "management": [
            "Correlate radiologic findings with clinical point tenderness",
            "Symptomatic care and rest if soft-tissue strain suspected",
            "Repeat dedicated orthogonal views if pain persists",
        ],
        "imaging_recommendations": "Baseline humerus series",
    },
    "shoulder fracture": {
        "anatomical_region": "Shoulder Girdle (Clavicle / Proximal Humerus)",
        "fracture_type": "Clavicular or Neer Proximal Humerus Fracture",
        "urgency": "Moderate-High / Sling Immobilization",
        "management": [
            "Sling or collar-and-cuff immobilization",
            "Early pendular exercises when pain allows if non-displaced",
            "Orthopedic consult if significant displacement or neurovascular compromise",
        ],
        "imaging_recommendations": "Shoulder trauma series (AP, scapular Y, and axillary views)",
    },
    "wrist positive": {
        "anatomical_region": "Wrist (Distal Radius / Colles' / Smith's)",
        "fracture_type": "Distal Metaphyseal Cortical Incongruity with Dorsal Tilt",
        "urgency": "High / Splinting and Alignment Check",
        "management": [
            "Sugar-tong or radial gutter splint",
            "Hematoma block and closed reduction if displaced",
            "Orthopedic referral for operative volar locked plating if unstable or intra-articular",
        ],
        "imaging_recommendations": "Zero-rotation PA, true lateral, and oblique wrist views",
    },
    "no_detection": {
        "anatomical_region": "Skeletal Radiograph",
        "fracture_type": "No Fracture Detected Above Confidence Threshold",
        "urgency": "Clinical Correlation Required",
        "management": [
            "No localized fracture exceeded the selected confidence threshold",
            "If focal bony tenderness persists clinically, obtain additional views or CT/MRI",
        ],
        "imaging_recommendations": "Correlate with orthopedic physical examination and orthogonal radiographs",
    },
}

EYE_CLINICAL_DETAILS = {
    "Cataract": {
        "name": "Cataract",
        "summary": "Clouding of the eye's natural crystalline lens causing blurry vision and glare.",
        "symptoms": ["Blurry vision", "Halos around lights", "Faded colors", "Night vision difficulty"],
        "actions": [
            "Consult ophthalmologist for slit-lamp evaluation",
            "UV-protective eyewear",
            "Evaluate need for intraocular lens (IOL) surgery",
        ],
        "severity": "Moderate to High",
    },
    "Diabetic Retinopathy": {
        "name": "Diabetic Retinopathy",
        "summary": "Microvascular retinal complication caused by systemic hyperglycemia damaging retinal blood vessels.",
        "symptoms": ["Floaters", "Fluctuating or blurred vision", "Dark spots", "Progressive vision loss"],
        "actions": [
            "Immediate dilated retinal examination & OCT",
            "Tight glycemic (HbA1c) and blood pressure control",
            "Consider anti-VEGF therapy or laser photocoagulation",
        ],
        "severity": "High",
    },
    "Glaucoma": {
        "name": "Glaucoma",
        "summary": "Optic neuropathy typically associated with elevated intraocular pressure.",
        "symptoms": ["Gradual peripheral vision loss", "Tunnel vision", "Often asymptomatic early"],
        "actions": [
            "Comprehensive tonometry & visual field testing",
            "Prescription IOP-lowering eye drops",
            "Laser trabeculoplasty if indicated",
        ],
        "severity": "High",
    },
    "Normal": {
        "name": "Normal Retina",
        "summary": "Healthy retinal tissue with unremarkable optic disc, macula, and vascular architecture.",
        "symptoms": ["No signs of vascular damage, hemorrhaging, or exudates detected"],
        "actions": [
            "Maintain regular annual comprehensive eye exams",
            "Wear UV-blocking sunglasses",
        ],
        "severity": "Normal / Healthy",
    },
    "Unknown": {
        "name": "Unknown / Out-of-Distribution",
        "summary": "The uploaded image does not match a recognized retinal pathology class or is out-of-distribution.",
        "symptoms": ["Unrecognized retinal pattern, non-fundus photograph, or insufficient clarity"],
        "actions": [
            "Re-upload a high-resolution clinical retinal fundus photograph",
            "Ensure proper illumination without motion blur",
            "Seek formal clinical ophthalmic examination",
        ],
        "severity": "Inconclusive",
    },
}


class ImageValidationError(ValueError):
    """Raised when an uploaded file fails image integrity/format validation."""


class CheckpointUnavailableError(RuntimeError):
    """Raised when a required trained model checkpoint is missing or incompatible."""


def validate_and_load_image(file_bytes: bytes) -> Image.Image:
    """Validate raw upload bytes and decode safely into a normalized RGB PIL Image."""
    if not file_bytes:
        raise ImageValidationError("Empty file received. Please upload a valid JPEG or PNG image.")
    if len(file_bytes) > MAX_IMAGE_BYTES:
        raise ImageValidationError(
            f"Uploaded image exceeds maximum allowed size ({MAX_IMAGE_BYTES // (1024 * 1024)} MB)."
        )
    try:
        img = Image.open(io.BytesIO(file_bytes))
        img.verify()
    except (UnidentifiedImageError, Exception) as exc:
        raise ImageValidationError(
            "Could not decode image file. Please upload a valid non-corrupt JPEG, PNG, BMP, or WEBP image."
        ) from exc

    # Re-open after verify() since verify() closes/exhausts the image stream
    img = Image.open(io.BytesIO(file_bytes))
    fmt = (img.format or "").upper()
    if fmt and fmt not in ALLOWED_IMAGE_FORMATS:
        raise ImageValidationError(
            f"Unsupported image format '{fmt}'. Supported formats: {', '.join(sorted(ALLOWED_IMAGE_FORMATS))}."
        )

    # Apply EXIF orientation if present, handle RGBA/palette alpha cleanly, and convert to RGB
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (0, 0, 0))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    return img.convert("RGB")


def _is_lfs_pointer(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(64).startswith(b"version https://git-lfs.github.com/spec/v1")
    except OSError:
        return False


def _is_real_checkpoint(path: str) -> bool:
    return os.path.isfile(path) and os.path.getsize(path) > 1024 and not _is_lfs_pointer(path)


def _first_existing(paths: List[str]) -> Optional[str]:
    for p in paths:
        if _is_real_checkpoint(p):
            return p
    return None


class ModelRegistry:
    """Thread-safe lazy/startup model cache and inference manager."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._tf_infer_lock = threading.Lock()
        self._brain_model = None
        self._brain_device = None
        self._brain_transform = None
        self._brain_error: Optional[str] = None

        self._eye_model = None
        self._eye_error: Optional[str] = None

        self._bone_yolo = None
        self._bone_yolo_error: Optional[str] = None

        self._bone_resnet = None
        self._bone_resnet_error: Optional[str] = None

    # ── Brain EfficientNet-B0 ────────────────────────────────────────────────
    def get_brain_model(self):
        if self._brain_model is not None:
            return self._brain_model, self._brain_device, self._brain_transform

        with self._lock:
            if self._brain_model is not None:
                return self._brain_model, self._brain_device, self._brain_transform

            path = _first_existing(BRAIN_WEIGHTS_CANDIDATES)
            if not path:
                self._brain_error = f"Brain weights not found in {BRAIN_WEIGHTS_CANDIDATES}"
                raise CheckpointUnavailableError(self._brain_error)
            if _is_lfs_pointer(path):
                self._brain_error = f"Brain checkpoint {path} is an unresolved Git LFS pointer."
                raise CheckpointUnavailableError(self._brain_error)

            import timm
            import torch
            from torchvision import transforms

            device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
            model = timm.create_model("efficientnet_b0", pretrained=False, num_classes=4).to(device)
            state_dict = torch.load(path, map_location=device, weights_only=True)
            model.load_state_dict(state_dict)
            model.eval()

            transform = transforms.Compose([
                transforms.Resize((224, 224)),
                transforms.ToTensor(),
                transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
            ])

            self._brain_model = model
            self._brain_device = device
            self._brain_transform = transform
            self._brain_error = None
            logger.info("Brain EfficientNet-B0 loaded from %s on %s", path, device)
            return self._brain_model, self._brain_device, self._brain_transform

    def predict_brain(self, file_bytes: bytes) -> Dict[str, Any]:
        t0 = time.perf_counter()
        img = validate_and_load_image(file_bytes)
        model, device, transform = self.get_brain_model()

        import torch

        tensor = transform(img).unsqueeze(0).to(device)
        with torch.no_grad():
            logits = model(tensor)
            probs = torch.nn.functional.softmax(logits, dim=1)[0]
            confidence, predicted_idx = torch.max(probs, dim=0)

        conf_prob = float(confidence.item())
        conf_pct = round(conf_prob * 100.0, 2)
        raw_class = BRAIN_CLASSES[int(predicted_idx.item())]
        breakdown = {
            cls_name: round(float(probs[i].item()) * 100.0, 2)
            for i, cls_name in enumerate(BRAIN_CLASSES)
        }

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if conf_prob < BRAIN_CONF_THRESHOLD:
            return {
                "success": True,
                "module": "brain",
                "prediction": "INCONCLUSIVE",
                "diagnosis": "INCONCLUSIVE",
                "confidence": conf_pct,
                "confidence_score": round(conf_prob, 4),
                "status": "Inconclusive — Not a clear Brain MRI",
                "warning": "Low confidence score (<75%). Please upload a clear, high-quality Brain MRI scan.",
                "predictions": breakdown,
                "model_used": "EfficientNet-B0 (PyTorch/timm)",
                "inference_time_ms": elapsed_ms,
                "disclaimer": DISCLAIMER,
            }

        status = "Healthy" if raw_class == "HEALTHY" else "Tumor Detected"
        return {
            "success": True,
            "module": "brain",
            "prediction": raw_class,
            "diagnosis": raw_class,
            "confidence": conf_pct,
            "confidence_score": round(conf_prob, 4),
            "status": status,
            "warning": None,
            "predictions": breakdown,
            "model_used": "EfficientNet-B0 (PyTorch/timm)",
            "inference_time_ms": elapsed_ms,
            "disclaimer": DISCLAIMER,
        }

    # ── Eye VGG-16 Keras ─────────────────────────────────────────────────────
    def get_eye_model(self):
        if self._eye_model is not None:
            return self._eye_model

        with self._lock:
            if self._eye_model is not None:
                return self._eye_model

            path = _first_existing(EYE_MODEL_CANDIDATES)
            if not path:
                self._eye_error = f"Eye model checkpoint not found in {EYE_MODEL_CANDIDATES}"
                raise CheckpointUnavailableError(self._eye_error)
            if _is_lfs_pointer(path):
                self._eye_error = f"Eye checkpoint {path} is an unresolved Git LFS pointer."
                raise CheckpointUnavailableError(self._eye_error)

            from tensorflow import keras

            model = keras.models.load_model(path)
            self._eye_model = model
            self._eye_error = None
            logger.info("Eye VGG-16 loaded from %s (input=%s, output=%s)", path, model.input_shape, model.output_shape)
            return self._eye_model

    def predict_eye(self, file_bytes: bytes) -> Dict[str, Any]:
        t0 = time.perf_counter()
        img = validate_and_load_image(file_bytes)
        model = self.get_eye_model()

        # Preprocessing matches training notebook ImageDataGenerator(rescale=1./255, target_size=(224,224))
        img_resized = img.resize((224, 224))
        arr = np.asarray(img_resized, dtype=np.float32) / 255.0
        batch = np.expand_dims(arr, axis=0)

        with self._tf_infer_lock:
            preds = model.predict(batch, verbose=0)[0]
        pred_idx = int(np.argmax(preds))
        diagnosis = EYE_CATEGORIES[pred_idx]
        conf_prob = float(preds[pred_idx])
        conf_pct = round(conf_prob * 100.0, 2)

        breakdown = {
            cat: round(float(prob) * 100.0, 2)
            for cat, prob in zip(EYE_CATEGORIES, preds)
        }
        top_3 = [
            {"class": cat, "probability": prob}
            for cat, prob in sorted(breakdown.items(), key=lambda x: x[1], reverse=True)[:3]
        ]

        low_conf_warning = None
        if conf_pct < EYE_CONF_WARNING_THRESHOLD:
            low_conf_warning = (
                "The model is not confident about this prediction (below 70%). "
                "Please upload a clearer retinal fundus image or seek specialist evaluation."
            )

        unknown_warning = None
        if diagnosis == "Unknown":
            unknown_warning = (
                "This image was classified as Unknown / Out-of-Distribution and does not match "
                "trained clinical retinal categories."
            )

        status = (
            "Normal"
            if diagnosis == "Normal"
            else ("Inconclusive" if diagnosis == "Unknown" else "Pathology Detected")
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        return {
            "success": True,
            "module": "eye",
            "prediction": diagnosis,
            "diagnosis": diagnosis,
            "confidence": conf_pct,
            "confidence_score": round(conf_prob, 4),
            "status": status,
            "predictions": breakdown,
            "top_3": top_3,
            "warning": low_conf_warning,
            "unknown_warning": unknown_warning,
            "clinical_info": EYE_CLINICAL_DETAILS.get(diagnosis, EYE_CLINICAL_DETAILS["Unknown"]),
            "model_used": "VGG16 Transfer Learning (Keras/TensorFlow)",
            "inference_time_ms": elapsed_ms,
            "disclaimer": DISCLAIMER,
        }

    # ── Bone YOLOv8m ─────────────────────────────────────────────────────────
    def get_bone_yolo(self):
        if self._bone_yolo is not None:
            return self._bone_yolo

        with self._lock:
            if self._bone_yolo is not None:
                return self._bone_yolo

            if not os.path.isfile(BONE_YOLO_WEIGHTS):
                self._bone_yolo_error = f"YOLOv8 checkpoint not found at {BONE_YOLO_WEIGHTS}"
                raise CheckpointUnavailableError(self._bone_yolo_error)
            if _is_lfs_pointer(BONE_YOLO_WEIGHTS):
                self._bone_yolo_error = f"YOLOv8 checkpoint {BONE_YOLO_WEIGHTS} is an unresolved Git LFS pointer."
                raise CheckpointUnavailableError(self._bone_yolo_error)

            from ultralytics import YOLO

            model = YOLO(BONE_YOLO_WEIGHTS)
            self._bone_yolo = model
            self._bone_yolo_error = None
            logger.info("Bone YOLOv8m loaded from %s (names=%s)", BONE_YOLO_WEIGHTS, model.names)
            return self._bone_yolo

    # ── Bone Faster R-CNN ResNet-50 ──────────────────────────────────────────
    def get_bone_resnet(self):
        if self._bone_resnet is not None:
            return self._bone_resnet

        with self._lock:
            if self._bone_resnet is not None:
                return self._bone_resnet

            if not os.path.isfile(BONE_RESNET_WEIGHTS):
                self._bone_resnet_error = f"Faster R-CNN checkpoint not found at {BONE_RESNET_WEIGHTS}"
                raise CheckpointUnavailableError(self._bone_resnet_error)
            if _is_lfs_pointer(BONE_RESNET_WEIGHTS):
                self._bone_resnet_error = f"Faster R-CNN checkpoint {BONE_RESNET_WEIGHTS} is an unresolved Git LFS pointer."
                raise CheckpointUnavailableError(self._bone_resnet_error)

            import torch
            import torchvision
            from torchvision.models.detection.faster_rcnn import FastRCNNPredictor

            model = torchvision.models.detection.fasterrcnn_resnet50_fpn(weights=None)
            in_features = model.roi_heads.box_predictor.cls_score.in_features
            # Resnet.pt was trained with num_classes=7 (see Kaggle_Fracture_Detection_Torch_Faster_RCNN.ipynb)
            model.roi_heads.box_predictor = FastRCNNPredictor(in_features, num_classes=7)
            state_dict = torch.load(BONE_RESNET_WEIGHTS, map_location="cpu", weights_only=False)
            model.load_state_dict(state_dict)
            model.eval()
            self._bone_resnet = model
            self._bone_resnet_error = None
            logger.info("Bone Faster R-CNN ResNet-50 loaded from %s", BONE_RESNET_WEIGHTS)
            return self._bone_resnet

    def predict_bone(
        self,
        file_bytes: bytes,
        model_name: str = "YoloV8",
        confidence_threshold: float = 0.25,
    ) -> Dict[str, Any]:
        t0 = time.perf_counter()
        img = validate_and_load_image(file_bytes)
        w, h = img.size

        # Clamp threshold into valid range; if UI sends 0.50 default or custom slider 0.00-1.00,
        # keep tiny non-zero floor (0.01) so YOLO/RCNN don't emit hundreds of 0.00-score anchors.
        requested_thresh = float(confidence_threshold)
        eff_thresh = max(0.01, min(0.99, requested_thresh))

        detections: List[Dict[str, Any]] = []
        class_max_scores: Dict[str, float] = {cls_name: 0.0 for cls_name in BONE_CLASSES}
        model_label = ""
        model_warning: Optional[str] = None

        normalized_choice = (model_name or "YoloV8").strip()
        if normalized_choice in ("YoloV8", "YOLOv8", "yolov8", "yolov8m"):
            yolo = self.get_bone_yolo()
            model_label = "YOLOv8m (Ultralytics)"
            # Ultralytics accepts RGB PIL directly, applies imgsz=640 letterbox & NMS, rescales boxes back to (w, h)
            results = yolo.predict(img, conf=eff_thresh, imgsz=640, augment=True, verbose=False)
            boxes = results[0].boxes
            if boxes is not None and len(boxes) > 0:
                for cls_t, conf_t, xyxy_t in zip(boxes.cls, boxes.conf, boxes.xyxy):
                    cls_idx = int(cls_t.item())
                    cls_name = yolo.names.get(cls_idx, BONE_CLASSES[cls_idx] if cls_idx < len(BONE_CLASSES) else str(cls_idx))
                    score = float(conf_t.item())
                    bx = [int(round(v)) for v in xyxy_t.tolist()]
                    xmin = max(0, min(w - 1, bx[0]))
                    ymin = max(0, min(h - 1, bx[1]))
                    xmax = max(xmin + 1, min(w, bx[2]))
                    ymax = max(ymin + 1, min(h, bx[3]))
                    if cls_name in class_max_scores:
                        class_max_scores[cls_name] = max(class_max_scores[cls_name], round(score * 100.0, 2))
                    detections.append({
                        "class_label": cls_name,
                        "confidence": round(score * 100.0, 2),
                        "score": round(score, 4),
                        "xmin": xmin,
                        "ymin": ymin,
                        "xmax": xmax,
                        "ymax": ymax,
                        "width": xmax - xmin,
                        "height": ymax - ymin,
                    })

        elif normalized_choice in ("FastRCNN with ResNet", "FasterRCNN", "ResNet", "Resnet"):
            import torch
            import torchvision

            resnet = self.get_bone_resnet()
            model_label = "Faster R-CNN ResNet-50 FPN"
            model_warning = (
                "Note: Existing Resnet.pt checkpoint was trained with num_classes=7 where class 0 "
                "('elbow positive') collides with Faster R-CNN background; YOLOv8m is recommended for full 7-class coverage."
            )
            # Match training preprocessing (IS=256 resize -> ToTensor), then scale boxes back to original (w, h)
            img_256 = img.resize((256, 256))
            tensor = torchvision.transforms.ToTensor()(img_256).unsqueeze(0)
            with torch.no_grad():
                out = resnet(tensor)[0]

            raw_boxes = out["boxes"]
            raw_scores = out["scores"]
            raw_labels = out["labels"]
            if len(raw_boxes) > 0:
                keep = torchvision.ops.nms(raw_boxes, raw_scores, iou_threshold=0.45)
                scale_x = w / 256.0
                scale_y = h / 256.0
                for idx in keep.tolist():
                    score = float(raw_scores[idx].item())
                    if score < eff_thresh:
                        continue
                    cls_idx = int(raw_labels[idx].item())
                    cls_name = BONE_CLASSES[cls_idx] if cls_idx < len(BONE_CLASSES) else f"class_{cls_idx}"
                    bx = raw_boxes[idx].tolist()
                    xmin = max(0, min(w - 1, int(round(bx[0] * scale_x))))
                    ymin = max(0, min(h - 1, int(round(bx[1] * scale_y))))
                    xmax = max(xmin + 1, min(w, int(round(bx[2] * scale_x))))
                    ymax = max(ymin + 1, min(h, int(round(bx[3] * scale_y))))
                    if cls_name in class_max_scores:
                        class_max_scores[cls_name] = max(class_max_scores[cls_name], round(score * 100.0, 2))
                    detections.append({
                        "class_label": cls_name,
                        "confidence": round(score * 100.0, 2),
                        "score": round(score, 4),
                        "xmin": xmin,
                        "ymin": ymin,
                        "xmax": xmax,
                        "ymax": ymax,
                        "width": xmax - xmin,
                        "height": ymax - ymin,
                    })

        elif normalized_choice in ("VGG16", "SSD", "SSD300"):
            if not os.path.isfile(BONE_VGG_WEIGHTS):
                raise CheckpointUnavailableError(
                    "SSD300 VGG-16 weights file (weights/model_vgg.pt) is not present in the repository. "
                    "Please train/export model_vgg.pt using the Colab SSD training guide or select YoloV8 / FastRCNN with ResNet."
                )
            raise CheckpointUnavailableError("SSD300 VGG-16 inference requires weights/model_vgg.pt validation.")
        else:
            raise ImageValidationError(
                f"Unsupported bone detection model '{model_name}'. Choose 'YoloV8' or 'FastRCNN with ResNet'."
            )

        detections.sort(key=lambda d: d["confidence"], reverse=True)

        # Annotate RGB -> BGR image for OpenCV drawing, encode JPEG base64
        bgr_img = cv2.cvtColor(np.array(img), cv2.COLOR_RGB2BGR)
        for idx, det in enumerate(detections):
            color = (0, 200, 83) if det["class_label"] == "humerus" else (0, 165, 255)
            thickness = 3 if idx == 0 else 2
            cv2.rectangle(bgr_img, (det["xmin"], det["ymin"]), (det["xmax"], det["ymax"]), color, thickness)
            label_text = f"{det['class_label'].upper()}: {det['confidence']:.1f}%"
            t_size = cv2.getTextSize(label_text, cv2.FONT_HERSHEY_SIMPLEX, 0.55, 2)[0]
            banner_y1 = max(0, det["ymin"] - 22)
            cv2.rectangle(bgr_img, (det["xmin"], banner_y1), (det["xmin"] + t_size[0] + 8, max(det["ymin"], 22)), color, -1)
            cv2.putText(
                bgr_img,
                label_text,
                (det["xmin"] + 4, max(det["ymin"] - 6, 16)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (0, 0, 0),
                2,
            )

        ok, buf = cv2.imencode(".jpg", bgr_img)
        if not ok:
            raise RuntimeError("Failed to encode annotated radiograph.")
        annotated_b64 = "data:image/jpeg;base64," + base64.b64encode(buf).decode("utf-8")

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        if not detections:
            return {
                "success": True,
                "module": "bone",
                "prediction": "No Fracture Detected",
                "diagnosis": f"No Fracture Detected Above Threshold ({requested_thresh:.2f})",
                "has_fracture": False,
                "status": "inconclusive_or_negative",
                "class_label": "no_detection",
                "confidence": 0.0,
                "confidence_score": 0.0,
                "model_used": model_label,
                "threshold": requested_thresh,
                "bounding_box": None,
                "bounding_boxes": [],
                "detected_image": annotated_b64,
                "predictions": class_max_scores,
                "clinical_details": BONE_CLINICAL_INFO["no_detection"],
                "warning": model_warning,
                "inference_time_ms": elapsed_ms,
                "disclaimer": DISCLAIMER,
            }

        top_det = detections[0]
        top_class = top_det["class_label"]
        is_fracture = top_class != "humerus"
        diagnosis_str = BONE_NAME_MAP.get(top_class, top_class.title())

        return {
            "success": True,
            "module": "bone",
            "prediction": diagnosis_str,
            "diagnosis": diagnosis_str,
            "has_fracture": is_fracture,
            "status": "fracture_detected" if is_fracture else "no_fracture_class",
            "class_label": top_class,
            "confidence": top_det["confidence"],
            "confidence_score": top_det["score"],
            "model_used": model_label,
            "threshold": requested_thresh,
            "bounding_box": {
                "xmin": top_det["xmin"],
                "ymin": top_det["ymin"],
                "xmax": top_det["xmax"],
                "ymax": top_det["ymax"],
                "width": top_det["width"],
                "height": top_det["height"],
            },
            "bounding_boxes": detections,
            "detected_image": annotated_b64,
            "predictions": class_max_scores,
            "clinical_details": BONE_CLINICAL_INFO.get(top_class, BONE_CLINICAL_INFO["no_detection"]),
            "warning": model_warning,
            "inference_time_ms": elapsed_ms,
            "disclaimer": DISCLAIMER,
        }

    def health_summary(self) -> Dict[str, Any]:
        brain_path = _first_existing(BRAIN_WEIGHTS_CANDIDATES)
        eye_path = _first_existing(EYE_MODEL_CANDIDATES)
        return {
            "brain": {
                "weights_present": bool(brain_path),
                "weights_path": os.path.relpath(brain_path, BASE_DIR) if brain_path else None,
                "loaded": self._brain_model is not None,
                "error": self._brain_error,
            },
            "eye": {
                "weights_present": bool(eye_path),
                "weights_path": os.path.relpath(eye_path, BASE_DIR) if eye_path else None,
                "loaded": self._eye_model is not None,
                "error": self._eye_error,
            },
            "bone": {
                "yolov8_present": _is_real_checkpoint(BONE_YOLO_WEIGHTS),
                "yolov8_loaded": self._bone_yolo is not None,
                "resnet_present": _is_real_checkpoint(BONE_RESNET_WEIGHTS),
                "resnet_loaded": self._bone_resnet is not None,
                "vgg16_present": _is_real_checkpoint(BONE_VGG_WEIGHTS),
            },
        }


registry = ModelRegistry()
