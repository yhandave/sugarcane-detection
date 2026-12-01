from __future__ import annotations

import argparse
import hashlib
import random
import shutil
from pathlib import Path

from ultralytics import YOLO


PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_DATASET_DIR = PROJECT_ROOT / "dataset"
CLEAN_DATASET_DIR = PROJECT_ROOT / "dataset-clean"
DATASET_DIR = CLEAN_DATASET_DIR if CLEAN_DATASET_DIR.is_dir() else DEFAULT_DATASET_DIR
DEFAULT_MODEL = PROJECT_ROOT / "yolo11n-cls.pt"
OUTPUT_DIR = PROJECT_ROOT / "runs" / "classify"
TRAINED_MODEL = OUTPUT_DIR / "sugarcane-classifier" / "weights" / "best.pt"
LEGACY_TRAINED_MODEL = (
    OUTPUT_DIR / "runs" / "sugarcane-classifier" / "weights" / "best.pt"
)
EXPECTED_CLASSES = {
    "Grassy Shoot",
    "Mosaic",
    "Red Rot",
    "Smut",
    "Yellow Leaf",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}


def clean_dataset() -> None:
    if not DEFAULT_DATASET_DIR.exists():
        raise FileNotFoundError(f"Dataset not found: {DEFAULT_DATASET_DIR}")

    CLEAN_DATASET_DIR.mkdir(parents=True, exist_ok=True)
    for split_name in ("train", "val", "test"):
        split_dir = CLEAN_DATASET_DIR / split_name
        if split_dir.is_dir():
            shutil.rmtree(split_dir)
        split_dir.mkdir(parents=True, exist_ok=True)

    for class_name in sorted(EXPECTED_CLASSES):
        unique_images: dict[str, Path] = {}
        for split in ("train", "val", "test"):
            source_class_dir = DEFAULT_DATASET_DIR / split / class_name
            if not source_class_dir.is_dir():
                raise FileNotFoundError(f"Missing class folder: {source_class_dir}")
            for image_path in sorted(source_class_dir.iterdir()):
                if not image_path.is_file() or image_path.suffix.lower() not in IMAGE_EXTENSIONS:
                    continue
                digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
                unique_images.setdefault(digest, image_path)

        if not unique_images:
            raise ValueError(f"No images found for class: {class_name}")

        shuffled = list(unique_images.items())
        random.Random(42).shuffle(shuffled)
        train_count = int(len(shuffled) * 0.70)
        val_count = int(len(shuffled) * 0.15)

        split_images = {
            "train": shuffled[:train_count],
            "val": shuffled[train_count:train_count + val_count],
            "test": shuffled[train_count + val_count:],
        }

        for split_name, entries in split_images.items():
            target_class_dir = CLEAN_DATASET_DIR / split_name / class_name
            target_class_dir.mkdir(parents=True, exist_ok=True)
            for digest, image_path in entries:
                shutil.copy2(image_path, target_class_dir / f"{digest[:12]}_{image_path.name}")

    for split_name in ("train", "val", "test"):
        split_dir = CLEAN_DATASET_DIR / split_name
        for target_class_dir in list(split_dir.iterdir()):
            if target_class_dir.is_dir() and target_class_dir.name not in EXPECTED_CLASSES:
                shutil.rmtree(target_class_dir)

    print(f"Leakage-cleaned dataset created at: {CLEAN_DATASET_DIR}")


def validate_dataset() -> None:
    missing_splits = [
        split for split in ("train", "val", "test") if not (DATASET_DIR / split).is_dir()
    ]
    if missing_splits:
        raise FileNotFoundError(
            f"Missing dataset split folder(s): {', '.join(missing_splits)}. "
            "Expected dataset\\train, dataset\\val, and dataset\\test."
        )

    for split in ("train", "val", "test"):
        split_dir = DATASET_DIR / split
        class_dirs = {path.name for path in split_dir.iterdir() if path.is_dir()}
        missing_classes = EXPECTED_CLASSES - class_dirs
        unexpected_classes = class_dirs - EXPECTED_CLASSES
        if missing_classes or unexpected_classes:
            details = []
            if missing_classes:
                details.append(f"missing: {', '.join(sorted(missing_classes))}")
            if unexpected_classes:
                details.append(f"unexpected: {', '.join(sorted(unexpected_classes))}")
            raise ValueError(f"Invalid classes in dataset\\{split}: {'; '.join(details)}")

        counts = {}
        for class_name in sorted(EXPECTED_CLASSES):
            count = sum(
                1
                for path in (split_dir / class_name).iterdir()
                if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
            )
            counts[class_name] = count
        empty_classes = [name for name, count in counts.items() if count == 0]
        if empty_classes:
            raise ValueError(
                f"Empty class folder(s) in dataset\\{split}: {', '.join(empty_classes)}"
            )
        print(f"{split}: {sum(counts.values())} images across {len(counts)} classes")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Train or evaluate the sugarcane classifier.")
    parser.add_argument(
        "--clean-dataset",
        action="store_true",
        help="Remove exact duplicate images across test, val, and train splits.",
    )
    parser.add_argument("--evaluate", action="store_true", help="Evaluate on the test split.")
    parser.add_argument("--model", help="Model path for evaluation.")
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--imgsz", type=int, default=224)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.clean_dataset:
        clean_dataset()
        return
    validate_dataset()

    if args.evaluate:
        model_path = (
            Path(args.model)
            if args.model
            else next(
                (
                    path
                    for path in (TRAINED_MODEL, LEGACY_TRAINED_MODEL)
                    if path.exists()
                ),
                DEFAULT_MODEL,
            )
        )
        if not model_path.exists():
            raise FileNotFoundError(f"Model does not exist: {model_path}")
        model = YOLO(str(model_path))
        result = model.val(
            data=str(DATASET_DIR),
            split="test",
            project=str(OUTPUT_DIR),
            name="test",
        )
        print(f"Top-1 accuracy: {result.top1:.4f}")
        print(f"Top-5 accuracy: {result.top5:.4f}")
        return

    model = YOLO(str(DEFAULT_MODEL) if DEFAULT_MODEL.exists() else "yolo11n-cls.pt")
    model.train(
        data=str(DATASET_DIR),
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        workers=0,
        project=str(OUTPUT_DIR),
        name="sugarcane-classifier",
        exist_ok=True,
        patience=25,
        auto_augment="randaugment",
        erasing=0.25,
        fliplr=0.5,
        flipud=0.1,
        degrees=10,
        translate=0.1,
        scale=0.2,
        dropout=0.2,
        cos_lr=True,
        seed=42,
        deterministic=True,
    )
    print(
        "Training complete. Model: "
        f"{OUTPUT_DIR / 'sugarcane-classifier' / 'weights' / 'best.pt'}"
    )


if __name__ == "__main__":
    main()
