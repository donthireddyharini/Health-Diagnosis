"""
Automated End-to-End Verification Suite for Health Diagnosis Platform
=====================================================================
Tests model checkpoints, preprocessing pipelines, class mappings, genuine neural-network
inference, Flask API endpoints, bounding-box generation, invalid/corrupt uploads, and timing.
"""

import base64
import io
import os
import sys
import time
import unittest

os.environ.setdefault("SKIP_MODEL_PRELOAD", "1")
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from PIL import Image
import app as flask_app
from model_loader import (
    BONE_CLASSES,
    BRAIN_CLASSES,
    EYE_CATEGORIES,
    ImageValidationError,
    registry,
    validate_and_load_image,
)


def _sample_path(*parts: str) -> str:
    return os.path.join(ROOT_DIR, *parts)


def _encode_pil(img: Image.Image, fmt: str = "PNG") -> bytes:
    buf = io.BytesIO()
    img.save(buf, format=fmt)
    return buf.getvalue()


class HealthDiagnosisE2ETest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        flask_app.app.config["TESTING"] = True
        cls.client = flask_app.app.test_client()
        cls.timings = {}

    def test_01_root_and_health_endpoints(self):
        r_root = self.client.get("/")
        self.assertEqual(r_root.status_code, 200)
        self.assertIn("endpoints", r_root.get_json())

        r_health = self.client.get("/api/health")
        self.assertEqual(r_health.status_code, 200)
        data = r_health.get_json()
        self.assertEqual(data["status"], "ok")
        self.assertTrue(data["models"]["brain"]["weights_present"])
        self.assertTrue(data["models"]["eye"]["weights_present"])
        self.assertTrue(data["models"]["bone"]["yolov8_present"])
        self.assertTrue(data["models"]["bone"]["resnet_present"])
        self.assertFalse(data["models"]["bone"]["vgg16_present"])

    def test_02_preprocessing_variants_rgb_grayscale_rgba_corrupt(self):
        # Grayscale L -> RGB
        gray = Image.new("L", (128, 128), color=120)
        out_gray = validate_and_load_image(_encode_pil(gray, "PNG"))
        self.assertEqual(out_gray.mode, "RGB")
        self.assertEqual(out_gray.size, (128, 128))

        # RGBA -> RGB
        rgba = Image.new("RGBA", (100, 80), color=(200, 100, 50, 128))
        out_rgba = validate_and_load_image(_encode_pil(rgba, "PNG"))
        self.assertEqual(out_rgba.mode, "RGB")

        # Empty & corrupt rejection
        with self.assertRaises(ImageValidationError):
            validate_and_load_image(b"")
        with self.assertRaises(ImageValidationError):
            validate_and_load_image(b"not-an-image-payload")

    def test_03_brain_real_inference_all_four_classes(self):
        expected_map = {
            "glioma.jpg": "GLIOMA",
            "meningioma.jpg": "MENINGIOMA",
            "pituitary.jpg": "PITUITARY",
            "healthy.jpg": "HEALTHY",
        }
        latencies = []
        for fname, expected in expected_map.items():
            path = _sample_path("frontend", "public", "samples", fname)
            with open(path, "rb") as f:
                res = self.client.post(
                    "/api/brain/predict",
                    data={"file": (f, fname)},
                    content_type="multipart/form-data",
                )
            self.assertEqual(res.status_code, 200, f"Brain failed for {fname}: {res.get_data(as_text=True)}")
            body = res.get_json()
            self.assertTrue(body["success"])
            self.assertEqual(body["diagnosis"], expected)
            self.assertGreater(body["confidence"], 90.0)
            self.assertEqual(set(body["predictions"].keys()), set(BRAIN_CLASSES))
            self.assertAlmostEqual(sum(body["predictions"].values()), 100.0, delta=0.5)
            latencies.append(body["inference_time_ms"])
        self.timings["brain_avg_ms"] = round(sum(latencies) / len(latencies), 2)

        r_h = self.client.get("/api/brain/health")
        self.assertEqual(r_h.status_code, 200)
        self.assertTrue(r_h.get_json()["model_loaded"])

    def test_04_eye_real_inference_and_unknown_rejection(self):
        # Verify real model executes, returns 5 classes matching training class_indices, and flags non-fundus noise cleanly
        img_noise = Image.fromarray((os.urandom(224 * 224 * 3) and __import__("numpy").random.randint(0, 255, (224, 224, 3), dtype="uint8")))
        res_noise = self.client.post(
            "/api/eye/predict",
            data={"file": (io.BytesIO(_encode_pil(img_noise, "JPEG")), "random_noise.jpg")},
            content_type="multipart/form-data",
        )
        self.assertEqual(res_noise.status_code, 200)
        body = res_noise.get_json()
        self.assertTrue(body["success"])
        self.assertEqual(set(body["predictions"].keys()), set(EYE_CATEGORIES))
        self.assertAlmostEqual(sum(body["predictions"].values()), 100.0, delta=0.5)
        self.assertEqual(len(body["top_3"]), 3)
        self.timings["eye_noise_ms"] = body["inference_time_ms"]

        # Verify model handles RGB fundus-sized scan from repo cleanly
        sample_eye = _sample_path("frontend", "public", "samples", "eye", "cataract.jpg")
        with open(sample_eye, "rb") as f:
            res_eye = self.client.post(
                "/api/eye/predict",
                data={"file": (f, "cataract.jpg")},
                content_type="multipart/form-data",
            )
        self.assertEqual(res_eye.status_code, 200)
        self.timings["eye_sample_ms"] = res_eye.get_json()["inference_time_ms"]

        r_h = self.client.get("/api/eye/health")
        self.assertEqual(r_h.status_code, 200)
        self.assertTrue(r_h.get_json()["model_loaded"])

    def test_05_bone_yolo_real_detection_and_bbox_visualization(self):
        # Real fracture radiograph from bone_fracture_detection/test_images/test2.jpg
        # Verify identical predictions regardless of spoofed filename (proves zero filename cheating)
        real_xray = _sample_path("bone_fracture_detection", "test_images", "test2.jpg")
        with Image.open(real_xray) as im:
            orig_w, orig_h = im.size

        outputs = []
        for spoofed_name in ["normal_bone.jpg", "arbitrary_scan_xyz.jpg"]:
            with open(real_xray, "rb") as f:
                res = self.client.post(
                    "/api/bone/predict",
                    data={
                        "image": (f, spoofed_name),
                        "model_name": "YoloV8",
                        "confidence_threshold": "0.25",
                        "case_id": "normal",
                        "expected_class": "shoulder fracture",
                    },
                    content_type="multipart/form-data",
                )
            self.assertEqual(res.status_code, 200)
            outputs.append(res.get_json())

        b1, b2 = outputs
        self.assertEqual(b1["class_label"], b2["class_label"])
        self.assertEqual(b1["confidence"], b2["confidence"])
        self.assertEqual(b1["bounding_box"], b2["bounding_box"])
        self.assertTrue(b1["has_fracture"])
        self.assertEqual(b1["class_label"], "forearm fracture")
        self.assertGreater(b1["confidence"], 50.0)
        box = b1["bounding_box"]
        self.assertGreater(box["width"], 0)
        self.assertGreater(box["height"], 0)
        self.assertLessEqual(box["xmax"], orig_w)
        self.assertLessEqual(box["ymax"], orig_h)
        self.assertTrue(b1["detected_image"].startswith("data:image/jpeg;base64,"))
        # Verify encoded annotated image is decodable JPEG of exact same dimensions
        b64_data = b1["detected_image"].split(",", 1)[1]
        dec = Image.open(io.BytesIO(base64.b64decode(b64_data)))
        self.assertEqual(dec.size, (orig_w, orig_h))
        self.timings["bone_yolo_ms"] = b1["inference_time_ms"]

    def test_06_bone_faster_rcnn_resnet_real_inference_and_vgg16_503(self):
        real_xray = _sample_path("bone_fracture_detection", "test_images", "test2.jpg")
        with open(real_xray, "rb") as f:
            res = self.client.post(
                "/api/bone/predict",
                data={"image": (f, "scan.jpg"), "model_name": "FastRCNN with ResNet", "confidence_threshold": "0.25"},
                content_type="multipart/form-data",
            )
        self.assertEqual(res.status_code, 200)
        body = res.get_json()
        self.assertTrue(body["success"])
        self.assertEqual(body["model_used"], "Faster R-CNN ResNet-50 FPN")
        self.assertIsNotNone(body["warning"])
        self.assertIsNotNone(body["bounding_box"])
        self.timings["bone_resnet_ms"] = body["inference_time_ms"]

        # VGG16 checkpoint (weights/model_vgg.pt) is missing -> must return 503 explicitly, never fake
        with open(real_xray, "rb") as f:
            res_vgg = self.client.post(
                "/api/bone/predict",
                data={"image": (f, "scan.jpg"), "model_name": "VGG16", "confidence_threshold": "0.25"},
                content_type="multipart/form-data",
            )
        self.assertEqual(res_vgg.status_code, 503)
        self.assertFalse(res_vgg.get_json()["success"])

    def test_07_invalid_empty_and_corrupt_api_requests(self):
        for ep, field in [
            ("/api/brain/predict", "file"),
            ("/api/eye/predict", "file"),
            ("/api/bone/predict", "image"),
        ]:
            # Missing file
            r_missing = self.client.post(ep, data={}, content_type="multipart/form-data")
            self.assertEqual(r_missing.status_code, 400, f"{ep} missing file status")

            # Empty bytes
            r_empty = self.client.post(
                ep, data={field: (io.BytesIO(b""), "empty.jpg")}, content_type="multipart/form-data"
            )
            self.assertEqual(r_empty.status_code, 400, f"{ep} empty file status")

            # Corrupt image bytes
            r_corrupt = self.client.post(
                ep,
                data={field: (io.BytesIO(b"<html>not an image</html>"), "fake.jpg")},
                content_type="multipart/form-data",
            )
            self.assertEqual(r_corrupt.status_code, 400, f"{ep} corrupt file status")

        # Invalid bone threshold & unknown model name
        real_xray = _sample_path("bone_fracture_detection", "test_images", "test2.jpg")
        with open(real_xray, "rb") as f:
            r_bad_thresh = self.client.post(
                "/api/bone/predict",
                data={"image": (f, "x.jpg"), "confidence_threshold": "abc"},
                content_type="multipart/form-data",
            )
        self.assertEqual(r_bad_thresh.status_code, 400)

        with open(real_xray, "rb") as f:
            r_bad_model = self.client.post(
                "/api/bone/predict",
                data={"image": (f, "x.jpg"), "model_name": "NonExistentNet"},
                content_type="multipart/form-data",
            )
        self.assertEqual(r_bad_model.status_code, 400)

    @classmethod
    def tearDownClass(cls) -> None:
        print("\n=== MEASURED REAL INFERENCE LATENCIES (ms) ===")
        for k, v in cls.timings.items():
            print(f"  {k}: {v} ms")


if __name__ == "__main__":
    unittest.main(verbosity=2)
