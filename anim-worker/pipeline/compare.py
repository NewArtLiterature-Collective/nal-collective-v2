"""引擎对比（内部测试用，不进订单）：同一镜头不同引擎的版本并排拼成一段视频，并量运动量。

  python3 compare.py <书> --shots V02,V09 --dirs /work/an…,/work/cmp_… [--out 对比.mp4]

--dirs 给一个或几个工作目录，各自的 out_<书>/ 下 <镜头>_<引擎>.mp4 都会收进来（rejected/ 里的不算）。
每个镜头一行，各版本左右并排，标注引擎名和运动量；版本不一样长的，短的停在最后一帧。
"""
import argparse, glob, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cv2, numpy as np
import qc

NAMES = {"gemini": "Gemini", "hwan": "HappyWan", "wan": "Wan 3.0", "still": "still"}
TW, TH, FPS = 640, 360, 24


def frames_of(path):
    cap = cv2.VideoCapture(path); out = []
    while True:
        ok, f = cap.read()
        if not ok: break
        out.append(cv2.resize(f, (TW, TH), interpolation=cv2.INTER_AREA))
    cap.release(); return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("book")
    ap.add_argument("--shots", required=True); ap.add_argument("--dirs", required=True); ap.add_argument("--out", default="")
    a = ap.parse_args()
    shots = [s for s in a.shots.split(",") if s]; dirs = [d for d in a.dirs.split(",") if d]
    rows, table = [], []
    for sid in shots:
        vers = []
        for d in dirs:
            for f in sorted(glob.glob(os.path.join(d, f"out_{a.book}", f"{sid}_*.mp4"))):
                eng = os.path.basename(f)[len(sid) + 1:-4]
                if eng.endswith("_t2"): eng = eng[:-3] + "②"
                vers.append((eng, f))
        if not vers: print(f"{sid}：没有找到视频"); continue
        tiles = []
        for eng, f in vers:
            mv = qc.motion(f); fr = frames_of(f)
            table.append((sid, NAMES.get(eng, eng), mv, len(fr) / FPS))
            tiles.append((f"{sid}  {NAMES.get(eng, eng)}  motion {mv:.2f}", fr))
        rows.append(tiles)
        print(f"{sid}：" + "  ".join(f"{t[0].split('  ', 1)[1]}" for t in tiles))
    if not rows: sys.exit("没有可对比的视频")
    cols = max(len(r) for r in rows)
    out = a.out or os.path.join(os.getcwd(), f"compare_{a.book}.mp4")
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{TW * cols}x{TH}", "-r", str(FPS),
                          "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", out], stdin=subprocess.PIPE)
    for tiles in rows:                         # 一个镜头一段，各版本并排
        n = max(len(fr) for _, fr in tiles)
        for i in range(n):
            canvas = np.zeros((TH, TW * cols, 3), np.uint8)
            for c, (label, fr) in enumerate(tiles):
                if not fr: continue
                img = fr[min(i, len(fr) - 1)].copy()
                cv2.rectangle(img, (0, 0), (TW, 30), (0, 0, 0), -1)
                cv2.putText(img, label, (8, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (80, 230, 255), 1, cv2.LINE_AA)
                canvas[:, c * TW:(c + 1) * TW] = img
            p.stdin.write(canvas.tobytes())
        for _ in range(FPS // 2): p.stdin.write(np.zeros((TH, TW * cols, 3), np.uint8).tobytes())   # 镜头之间半秒黑场
    p.stdin.close(); p.wait()
    print("\n镜头   引擎        运动量   时长")
    for sid, eng, mv, dur in table: print(f"{sid:6s} {eng:10s} {mv:6.2f}  {dur:5.1f}s")
    print(f"\n对比视频：{out}")


if __name__ == "__main__":
    main()
