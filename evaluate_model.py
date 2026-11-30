import os
import sys
import json
import argparse
import csv
import numpy as np
from PIL import Image
from collections import defaultdict

# Add backend directory to path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
from backend.app.ml.model import model_instance

def normalize_label(label: str) -> str:
    """Normalizes class names for robust matching."""
    return (
        label.lower()
        .replace("fitz_", "")
        .replace("ham_", "")
        .replace("-", "_")
        .replace(" ", "_")
        .strip()
    )

def build_label_mapping():
    """Builds normalized mapping from string names to class indices."""
    norm_to_idx = {}
    for idx, raw_name in model_instance.idx_to_class.items():
        norm = normalize_label(raw_name)
        norm_to_idx[norm] = idx
    return norm_to_idx

def predict_single_image(img: Image.Image):
    """Runs a single forward pass on the ONNX model and returns raw sorted indices."""
    input_tensor = model_instance._preprocess(img)
    input_name = model_instance.session.get_inputs()[0].name
    outputs = model_instance.session.run(None, {input_name: input_tensor})
    raw_logits = outputs[0][0]
    ranked_indices = np.argsort(raw_logits)[::-1]
    return ranked_indices

def compute_and_print_results(total, top1_correct, top3_correct, top5_correct, per_class_total, per_class_top1, output_file="evaluation_results.json"):
    if total == 0:
        print("\nNo valid images could be evaluated. Ensure labels match the 121 condition classes.")
        return None

    top1_acc = (top1_correct / total) * 100
    top3_acc = (top3_correct / total) * 100
    top5_acc = (top5_correct / total) * 100

    print("\n" + "=" * 60)
    print("DERM-AI HELD-OUT EVALUATION RESULTS")
    print("=" * 60)
    print(f"Total Evaluated Images: {total}")
    print(f"Top-1 Accuracy:         {top1_acc:.2f}% ({top1_correct}/{total})")
    print(f"Top-3 Accuracy:         {top3_acc:.2f}% ({top3_correct}/{total})")
    print(f"Top-5 Accuracy:         {top5_acc:.2f}% ({top5_correct}/{total})")
    print("=" * 60)

    results = {
        "total_images": total,
        "top1_accuracy": round(top1_acc, 2),
        "top3_accuracy": round(top3_acc, 2),
        "top5_accuracy": round(top5_acc, 2),
        "per_class": {
            model_instance.idx_to_class[idx]: {
                "total": count,
                "top1_correct": per_class_top1[idx],
                "top1_accuracy": round((per_class_top1[idx] / count) * 100, 2)
            }
            for idx, count in per_class_total.items()
        }
    }
    
    with open(output_file, "w") as f:
        json.dump(results, f, indent=2)
    print(f"Saved detailed metrics to {output_file}")
    return results

def evaluate_directory(data_dir: str, max_samples_per_class: int = None):
    norm_to_idx = build_label_mapping()
    total = 0
    top1_correct = 0
    top3_correct = 0
    top5_correct = 0
    per_class_total = defaultdict(int)
    per_class_top1 = defaultdict(int)
    unmatched_classes = set()
    
    classes = [d for d in os.listdir(data_dir) if os.path.isdir(os.path.join(data_dir, d))]
    print(f"Found {len(classes)} subdirectories in {data_dir}.")
    
    for c in sorted(classes):
        norm_c = normalize_label(c)
        if norm_c not in norm_to_idx:
            unmatched_classes.add(c)
            continue
            
        true_idx = norm_to_idx[norm_c]
        class_folder = os.path.join(data_dir, c)
        image_files = [
            f for f in os.listdir(class_folder)
            if f.lower().endswith(('.jpg', '.jpeg', '.png', '.webp', '.bmp'))
        ]
        
        if max_samples_per_class:
            image_files = image_files[:max_samples_per_class]
            
        for img_name in image_files:
            img_path = os.path.join(class_folder, img_name)
            try:
                img = Image.open(img_path).convert("RGB")
                ranked_indices = predict_single_image(img)
                total += 1
                per_class_total[true_idx] += 1
                
                if ranked_indices[0] == true_idx:
                    top1_correct += 1
                    per_class_top1[true_idx] += 1
                if true_idx in ranked_indices[:3]:
                    top3_correct += 1
                if true_idx in ranked_indices[:5]:
                    top5_correct += 1
            except Exception as e:
                print(f"Error evaluating {img_path}: {e}")
                
    if unmatched_classes:
        print(f"\nWarning: {len(unmatched_classes)} folders did not match any 121 model classes:")
        for u in sorted(unmatched_classes)[:10]:
            print(f"  - {u}")

    return compute_and_print_results(total, top1_correct, top3_correct, top5_correct, per_class_total, per_class_top1)

def evaluate_csv(csv_path: str, image_dir: str, image_col: str = "image_path", label_col: str = "label"):
    norm_to_idx = build_label_mapping()
    total = 0
    top1_correct = 0
    top3_correct = 0
    top5_correct = 0
    per_class_total = defaultdict(int)
    per_class_top1 = defaultdict(int)

    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            img_filename = row.get(image_col) or row.get("image") or row.get("filename") or row.get("file_name")
            raw_lbl = row.get(label_col) or row.get("condition") or row.get("diagnosis")
            
            if not img_filename or not raw_lbl:
                continue
                
            norm_lbl = normalize_label(raw_lbl)
            if norm_lbl not in norm_to_idx:
                continue
                
            true_idx = norm_to_idx[norm_lbl]
            img_path = os.path.join(image_dir, img_filename) if not os.path.isabs(img_filename) else img_filename
            
            if not os.path.exists(img_path):
                continue
                
            try:
                img = Image.open(img_path).convert("RGB")
                ranked_indices = predict_single_image(img)
                total += 1
                per_class_total[true_idx] += 1
                
                if ranked_indices[0] == true_idx:
                    top1_correct += 1
                    per_class_top1[true_idx] += 1
                if true_idx in ranked_indices[:3]:
                    top3_correct += 1
                if true_idx in ranked_indices[:5]:
                    top5_correct += 1
            except Exception as e:
                print(f"Error evaluating {img_path}: {e}")

    return compute_and_print_results(total, top1_correct, top3_correct, top5_correct, per_class_total, per_class_top1)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate Derm-AI ONNX model on a held-out test dataset.")
    parser.add_argument("--data_dir", type=str, default=None, help="Path to held-out test directory with class subfolders.")
    parser.add_argument("--csv_path", type=str, default=None, help="Path to CSV manifest (e.g. test.csv).")
    parser.add_argument("--image_dir", type=str, default=".", help="Base directory where CSV image paths reside.")
    parser.add_argument("--max_per_class", type=int, default=None, help="Optional max images per class to evaluate.")
    args = parser.parse_args()

    if args.csv_path:
        if not os.path.exists(args.csv_path):
            print(f"CSV file not found: {args.csv_path}")
            sys.exit(1)
        evaluate_csv(args.csv_path, args.image_dir)
    elif args.data_dir:
        if not os.path.exists(args.data_dir):
            print(f"Directory not found: {args.data_dir}")
            sys.exit(1)
        evaluate_directory(args.data_dir, args.max_per_class)
    else:
        print("Please provide either --data_dir <path> or --csv_path <path> --image_dir <path>")
        parser.print_help()
