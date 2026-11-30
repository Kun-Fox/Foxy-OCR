"""训练字框检测模型（单类 char）。

用法：
    D:\\yolo_env\\Scripts\\python.exe tools\\train_chars.py --data data/yolo/data.yaml
    ... --epochs 60 --imgsz 1024 --model yolov8n.pt
训练完把 best.pt 路径填进程序的「页面 → 用字框模型重排」设置里（settings.char_model）。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "data" / "yolo" / "data.yaml"))
    ap.add_argument("--model", default="yolov8n.pt")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--imgsz", type=int, default=1024)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--device", default="0")
    ap.add_argument("--name", default="char_det")
    args = ap.parse_args()

    from ultralytics import YOLO

    model = YOLO(args.model)
    model.train(data=args.data, epochs=args.epochs, imgsz=args.imgsz, batch=args.batch,
                device=args.device, project=str(ROOT / "data" / "yolo_runs"), name=args.name,
                patience=25, exist_ok=True)
    best = ROOT / "data" / "yolo_runs" / args.name / "weights" / "best.pt"
    print("best:", best)
    print("把这个路径填进设置 settings.char_model，或在「页面 → 用字框模型重排」里选它")


if __name__ == "__main__":
    sys.exit(main())
