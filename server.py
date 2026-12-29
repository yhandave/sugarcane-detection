from __future__ import annotations

import base64
import hashlib
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import torch
from PIL import Image
from ultralytics import YOLO

from predict import validate_model_classes


ROOT = Path(__file__).resolve().parent
MODEL_CANDIDATES = (
    ROOT / "runs" / "classify" / "sugarcane-classifier" / "weights" / "best.pt",
    ROOT / "sugarcane_best.pt",
)
MODEL_PATH = next((path for path in MODEL_CANDIDATES if path.is_file()), None)
if MODEL_PATH is None:
    raise FileNotFoundError("Train the model before starting the prediction server.")

MODEL = YOLO(str(MODEL_PATH))
validate_model_classes(MODEL)
torch.set_num_threads(max(1, min(4, torch.get_num_threads())))
MODEL.model.eval()
MODEL_PREDICT_LOCK = threading.Lock()
PREDICTION_CACHE: dict[str, dict[str, object]] = {}
MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_IMAGE_DIMENSION = 1024


def decode_image(payload: dict[str, object]) -> tuple[Image.Image, str]:
    image_text = payload.get("image")
    if not isinstance(image_text, str):
        raise KeyError("Missing image data.")

    encoded_size = len(image_text)
    if encoded_size > (MAX_IMAGE_BYTES * 4 // 3) + 4:
        raise ValueError("Image is too large.")

    image_data = base64.b64decode(image_text, validate=True)
    if len(image_data) > MAX_IMAGE_BYTES:
        raise ValueError("Image is too large.")

    extension = str(payload.get("extension", ".jpg")).lower()
    if extension not in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
        extension = ".jpg"

    with Image.open(io.BytesIO(image_data)) as source:
        image = source.convert("RGB")
        image.thumbnail(
            (MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION),
            Image.Resampling.LANCZOS,
        )
        image.load()
    return image, extension


def predict_image(image: Image.Image) -> dict[str, object]:
    with torch.inference_mode():
        result = MODEL.predict(
            source=image,
            imgsz=224,
            verbose=False,
            augment=False,
        )[0]

    if result.probs is None:
        raise RuntimeError("The model did not return a classification.")

    class_name = result.names[result.probs.top1]
    confidence = float(result.probs.top1conf)

    possible_class_name = None
    possible_confidence = None
    if len(result.probs.top5) > 1:
        possible_class_name = result.names[result.probs.top5[1]]
        possible_confidence = float(result.probs.top5conf[1])

    return {
        "className": class_name,
        "confidence": confidence,
        "possibleClassName": possible_class_name,
        "possibleConfidence": possible_confidence,
    }


class PredictionHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path in {"/", "/health"}:
            self._send_json({"status": "ok", "service": "sugarcane prediction server"})
            return
        self._send_json({"error": "Endpoint not found."}, 404)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_POST(self) -> None:
        if self.path != "/predict":
            self._send_json({"error": "Endpoint not found."}, 404)
            return

        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0:
                raise ValueError("Missing prediction payload.")
            if size > (MAX_IMAGE_BYTES * 4 // 3) + 4096:
                raise ValueError("Image is too large.")
            payload = json.loads(self.rfile.read(size))
            image, _ = decode_image(payload)

            cache_image = io.BytesIO()
            image.save(cache_image, format="JPEG", quality=82)
            cache_key = hashlib.sha256(cache_image.getvalue()).hexdigest()
            with MODEL_PREDICT_LOCK:
                prediction = PREDICTION_CACHE.get(cache_key)
                if prediction is None:
                    prediction = predict_image(image)
                    if len(PREDICTION_CACHE) >= 128:
                        PREDICTION_CACHE.pop(next(iter(PREDICTION_CACHE)))
                    PREDICTION_CACHE[cache_key] = prediction

            self._send_json(prediction)
        except (KeyError, ValueError, json.JSONDecodeError, OSError, RuntimeError) as error:
            self._send_json({"error": str(error)}, 400)

    def log_message(self, format: str, *args: object) -> None:
        return

    def _send_json(self, payload: dict[str, object], status: int = 200) -> None:
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")


handler = PredictionHandler


if __name__ == "__main__":
    print("Prediction server listening on all network interfaces at port 8000")
    ThreadingHTTPServer(("0.0.0.0", 8000), PredictionHandler).serve_forever()
