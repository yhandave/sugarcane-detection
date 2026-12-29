import base64
import io
import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image


ROOT = Path(__file__).resolve().parent
MODEL_PATH = ROOT / "model.onnx"
CLASS_NAMES = ("Grassy Shoot", "Mosaic", "Red Rot", "Smut", "Yellow Leaf")
MAX_IMAGE_BYTES = 12 * 1024 * 1024

SESSION = ort.InferenceSession(
    str(MODEL_PATH),
    providers=["CPUExecutionProvider"],
)
INPUT_NAME = SESSION.get_inputs()[0].name


def softmax(values):
    values = values.astype(np.float64)
    values -= np.max(values)
    exponentials = np.exp(values)
    return exponentials / np.sum(exponentials)


def preprocess(encoded):
    image_data = base64.b64decode(encoded, validate=True)
    if len(image_data) > MAX_IMAGE_BYTES:
        raise ValueError("Image is too large.")

    with Image.open(io.BytesIO(image_data)) as source:
        image = source.convert("RGB")
        image.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        image = image.resize((224, 224), Image.Resampling.LANCZOS)
        pixels = np.asarray(image, dtype=np.float32) / 255.0

    mean = np.asarray([0.0, 0.0, 0.0], dtype=np.float32)
    pixels = (pixels - mean).transpose(2, 0, 1)[None, ...]
    return np.ascontiguousarray(pixels)


class handler(BaseHTTPRequestHandler):
    def do_OPTIONS(self):
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0:
                raise ValueError("Missing prediction payload.")
            if size > (MAX_IMAGE_BYTES * 4 // 3) + 4096:
                raise ValueError("Image is too large.")

            body = json.loads(self.rfile.read(size))
            encoded = body.get("image")
            if not isinstance(encoded, str):
                raise ValueError("Missing image data.")
            if len(encoded) > (MAX_IMAGE_BYTES * 4 // 3) + 4:
                raise ValueError("Image is too large.")

            tensor = preprocess(encoded)
            raw_scores = SESSION.run(None, {INPUT_NAME: tensor})[0][0]
            probabilities = softmax(np.asarray(raw_scores).reshape(-1))
            ranked = np.argsort(probabilities)[::-1]

            top_index = int(ranked[0])
            possible_index = int(ranked[1]) if len(ranked) > 1 else None
            self._send_json({
                "className": CLASS_NAMES[top_index],
                "confidence": float(probabilities[top_index]),
                "possibleClassName": CLASS_NAMES[possible_index] if possible_index is not None else None,
                "possibleConfidence": float(probabilities[possible_index]) if possible_index is not None else None,
            })
        except (KeyError, ValueError, json.JSONDecodeError, OSError) as error:
            self._send_json({"error": str(error)}, 400)

    def do_GET(self):
        self._send_json({"status": "ok", "service": "sugarcane prediction API"})

    def log_message(self, format, *args):
        return

    def _send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def _send_json(self, payload, status=200):
        encoded = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)
