"""本地训练单类字框检测器。默认只接受按页划分的锁框数据。"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=ROOT/"data"/"yolo"/"data.yaml")
    ap.add_argument("--model", type=Path, default=ROOT/"yolov8n.pt")
    ap.add_argument("--epochs", type=int, default=80)
    ap.add_argument("--imgsz", type=int, default=512)
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--device", default="0")
    ap.add_argument("--project", type=Path, default=ROOT/"data"/"yolo_runs")
    ap.add_argument("--name", default="char_det")
    ap.add_argument("--experimental", action="store_true", help="允许单页试验或未确认的标签")
    args = ap.parse_args()
    if not args.data.is_file() or not args.model.is_file():
        ap.error("请检查数据集和本地预训练模型路径")
    meta = json.loads(args.data.with_name("meta.json").read_text(encoding="utf-8"))
    if not meta.get("verified") and not args.experimental:
        ap.error("仅接受已锁定的训练页，试验请加 --experimental")
    if not meta.get("train") or not meta.get("val"):
        ap.error("请使用新版 export_yolo.py 导出训练和验证切片")
    os.environ["YOLO_OFFLINE"] = "true"
    from ultralytics import YOLO

    model = YOLO(str(args.model.resolve()))
    model.train(data=str(args.data.resolve()), epochs=args.epochs, imgsz=args.imgsz,
                batch=args.batch, device=args.device, project=str(args.project.resolve()),
                name=args.name, patience=30, exist_ok=False, workers=0, amp=False,
                fliplr=0, mosaic=0.3, degrees=3, scale=0.25, translate=0.08,
                plots=False, seed=42, optimizer="AdamW", lr0=0.002, warmup_epochs=3)
    print("best:", model.trainer.best)


if __name__ == "__main__":
    main()
