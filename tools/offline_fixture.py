"""交互回归用固定转写结果，避免把测试图发送到 OCR 服务。"""


def use_offline_ocr():
    from foxy import config, det, ocr
    config.azure_cfg = lambda: None
    det.line_boxes = lambda path: None
    ocr.transcribe = lambda path: [
        "今天下午一同去图书馆看了一本新书",
        "窗边的花开了院子里有鸟儿在唱歌",
        "朋友们沿着小路慢慢走回学校",
        "回家之后整理笔记准备明天的功课",
        "第二天阳光明媚我们出发去爬山",
    ]

def make_images(folder):
    """按需生成两张合成测试页，测试过程不读取私人扫描件。"""
    from PIL import Image, ImageDraw
    folder.mkdir(parents=True, exist_ok=True)
    for page in (1, 2):
        image = Image.new("RGB", (1200, 1700), "white")
        draw = ImageDraw.Draw(image)
        for y in range(100, 1450, 100):
            for x in range(60, 1090, 65):
                draw.rectangle((x,y,x+40,y+55), outline="black", width=3)
                draw.line((x,y+10*page,x+40,y+35), fill="black", width=4)
        image.save(folder/f"page{page}.png")
