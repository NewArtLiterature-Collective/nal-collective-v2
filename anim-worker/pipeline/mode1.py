"""模式一（让原作动起来）的前后处理。路径相对于工作目录 ANIM_WORK（默认当前目录）。

python3 mode1.py prep <书>        按 <书>_m1.json：把每页原样放进 16:9 画面（四周补底色）作为首帧，
                                  并生成"冻结遮罩"masks_<书>/<镜头>.png：印刷文字（OCR 自动找）+ 手写字（分镜的 keep_boxes）+ 页外底色区
python3 mode1.py composite <书>   把生成的视频里遮罩区域换回原图：文字一笔不变、页外底色不被模型画东西。
                                  原视频改名为 <镜头>_<模型>_raw.mp4，合成结果沿用原名，后面的选版本、合成成片照常进行。
"""
import json, os, subprocess, sys
import cv2, numpy as np

WORK = os.environ.get("ANIM_WORK") or os.getcwd()
W, H = 1920, 1080


def p(*a): return os.path.join(WORK, *a)


def letterbox(img):
    """整页等比缩放放进 1920x1080，四周用页面边缘的底色补齐。返回 (画面, 页面所在矩形)。"""
    h, w = img.shape[:2]; s = min(W / w, H / h)
    nw, nh = int(round(w * s)), int(round(h * s))
    edge = np.concatenate([img[:max(2, h // 50)].reshape(-1, 3), img[-max(2, h // 50):].reshape(-1, 3),
                           img[:, :max(2, w // 50)].reshape(-1, 3), img[:, -max(2, w // 50):].reshape(-1, 3)])
    bg = np.median(edge, 0).astype(np.uint8)
    canvas = np.empty((H, W, 3), np.uint8); canvas[:] = bg
    x, y = (W - nw) // 2, (H - nh) // 2
    canvas[y:y + nh, x:x + nw] = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA)
    return canvas, (x, y, nw, nh)


_ocr = None
def text_mask(img):
    """印刷文字：OCR 找到文字框，框内只取与底色差别大的笔画（不冻住整块背景）。与《齐天小圣》模式一试做同一做法。"""
    global _ocr
    if _ocr is None:
        from rapidocr_onnxruntime import RapidOCR
        _ocr = RapidOCR()
    res, _ = _ocr(img)
    L = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    m = np.zeros(L.shape, np.uint8)
    for b in (res or []):
        poly = np.array(b[0], np.float32); c = poly.mean(0)
        poly = c + (poly - c) * 1.08 + np.sign(poly - c) * 4
        box = np.zeros(L.shape, np.uint8); cv2.fillPoly(box, [poly.astype(np.int32)], 1)
        vals = L[box > 0]
        if vals.size == 0: continue
        m[(np.abs(L - np.median(vals)) > 45) & (box > 0)] = 255
    return cv2.dilate(m, np.ones((5, 5), np.uint8))


def prep(book):
    spec = json.load(open(p(f"{book}_m1.json"), encoding="utf-8"))
    md = p(f"masks_{book}"); os.makedirs(md, exist_ok=True)
    for sid, c in spec.items():
        page = cv2.imread(p(c["src"]))
        if page is None: sys.exit(f"读不到页面图 {c['src']}")
        frame, (x, y, nw, nh) = letterbox(page)
        os.makedirs(os.path.dirname(p(c["out"])), exist_ok=True)
        cv2.imwrite(p(c["out"]), frame, [cv2.IMWRITE_JPEG_QUALITY, 95])
        m = text_mask(frame)
        for x0, y0, x1, y1 in c.get("keep_boxes", []):
            m[int(y + y0 * nh):int(y + y1 * nh), int(x + x0 * nw):int(x + x1 * nw)] = 255
        outside = np.full((H, W), 255, np.uint8); outside[y + 3:y + nh - 3, x + 3:x + nw - 3] = 0
        m = np.maximum(m, outside)
        cv2.imwrite(os.path.join(md, f"{sid}.png"), cv2.GaussianBlur(m, (7, 7), 0))
        print(sid, f"页面 {nw}x{nh}，冻结区 {100 * (m > 0).mean():.1f}%")


def composite(book):
    plan = json.load(open(p(f"{book}_plan.json"), encoding="utf-8"))
    spec = json.load(open(p(f"{book}_m1.json"), encoding="utf-8"))
    out = p(plan["out_dir"]); n = 0
    for f in sorted(os.listdir(out)):
        if not f.endswith(".mp4") or f.endswith("_raw.mp4"): continue
        sid = f.split("_")[0]
        if sid not in spec: continue
        raw = os.path.join(out, f[:-4] + "_raw.mp4")
        if os.path.exists(raw): continue                      # 已合成过
        os.rename(os.path.join(out, f), raw)
        orig = cv2.imread(p(spec[sid]["out"])).astype(np.float32)
        a = (cv2.imread(p(f"masks_{book}", f"{sid}.png"), 0).astype(np.float32) / 255.0)[..., None]
        cap = cv2.VideoCapture(raw); fps = cap.get(cv2.CAP_PROP_FPS) or 24
        enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                                "-r", f"{fps}", "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                                "-pix_fmt", "yuv420p", os.path.join(out, f)], stdin=subprocess.PIPE)
        while True:
            ok, fr = cap.read()
            if not ok: break
            if fr.shape[:2] != (H, W): fr = cv2.resize(fr, (W, H), interpolation=cv2.INTER_LANCZOS4)
            mix = fr.astype(np.float32) * (1 - a) + orig * a
            enc.stdin.write(cv2.cvtColor(mix.astype(np.uint8), cv2.COLOR_BGR2RGB).tobytes())
        enc.stdin.close(); enc.wait(); cap.release(); n += 1
        print(f, "已贴回原图文字")
    print(f"合成 {n} 条")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("prep", "composite"): sys.exit(__doc__)
    (prep if sys.argv[1] == "prep" else composite)(sys.argv[2])
