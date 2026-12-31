"""制作成本台账：从各阶段日志里读出实际计费用量，按价目表算钱。只用标准库。

python3 cost_ledger.py                     # 汇总全部输出目录
python3 cost_ledger.py out_full out_pilot  # 只算指定目录（例如一本书）
python3 cost_ledger.py --csv cost.csv      # 另存逐项明细

Wan：读百炼任务返回的 usage（计费秒数 duration、分辨率 SR），这是百炼实际扣费的依据。
Gemini 视频：按生成的 mp4 实际时长计（Gemini 按秒计费），失败/被过滤的任务没有文件，不计。
价格见 prices.json，需按账号所在区域和最新官方价维护；以百炼、Google 控制台的账单为最终依据。
"""
import json, os, sys, glob, struct, csv, subprocess

HERE = os.environ.get("ANIM_WORK") or os.path.dirname(os.path.abspath(__file__))   # 服务器上由 ANIM_WORK 指定工作目录

def load_prices():
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "prices.json")
    return json.load(open(p, encoding="utf-8"))

def mp4_height(f):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=height",
                              "-of", "csv=p=0", f], capture_output=True, text=True).stdout.strip()
        return int(out.split()[0])
    except Exception: return 720


def mp4_seconds(path):
    """读 mp4 的 mvhd 盒子得到时长（秒）。"""
    try:
        with open(path, "rb") as f:
            data = f.read()
        i = data.find(b"mvhd")
        if i < 0: return 0.0
        ver = data[i + 4]
        if ver == 1:
            ts, dur = struct.unpack(">IQ", data[i + 24:i + 36])
        else:
            ts, dur = struct.unpack(">II", data[i + 16:i + 24])
        return dur / ts if ts else 0.0
    except Exception:
        return 0.0

def wan_usage(log_path):
    try:
        d = json.load(open(log_path, encoding="utf-8"))
    except Exception:
        return None
    u = None; reg = None
    for e in d:
        if isinstance(e, dict) and e.get("what") == "region":
            reg = (e.get("data") or {}).get("region")
        x = e.get("data") if isinstance(e, dict) else None
        if isinstance(x, dict) and isinstance(x.get("usage"), dict) and "duration" in x["usage"]:
            if (x.get("output") or {}).get("task_status", "SUCCEEDED") == "SUCCEEDED":
                u = dict(x["usage"])
    if u is not None and reg: u["_region"] = reg
    return u

def main():
    args = [a for a in sys.argv[1:]]
    csv_out = None
    if "--csv" in args:
        i = args.index("--csv"); csv_out = args[i + 1]; del args[i:i + 2]
    P = load_prices()
    region = P["wan"]["region"]; wan_price = P["wan"]["prices"][region]          # 元/秒，按分辨率
    rate = P.get("usd_to_cny", 7.2)
    dirs = args or sorted(d for d in os.listdir(HERE) if d.startswith("out") and os.path.isdir(os.path.join(HERE, d)))
    rows = []
    for d in dirs:
        full = os.path.join(HERE, d)
        # Wan：按百炼 usage
        for lp in sorted((glob.glob(os.path.join(full, "logs", "*_wan*.json")) + glob.glob(os.path.join(full, "logs", "*_hwan*.json")))):
            name = os.path.basename(lp)[:-5]
            if name.startswith("qc_"): continue
            u = wan_usage(lp)
            if not u: continue
            sec = float(u.get("duration", 0)); sr = str(u.get("SR", 720)) + "P"
            reg = u.get("_region") if u.get("_region") in P["wan"]["prices"] else region   # 日志记了区域就按日志
            price = P["wan"]["prices"][reg]
            cny = sec * price.get(sr, price["720P"])
            rows.append((d, name, "HappyWan 视频" if "_hwan" in name else "Wan 视频", f"{sec:g} 秒 {sr} {reg}", cny))
        # Gemini 视频：按生成文件时长
        for vp in sorted(glob.glob(os.path.join(full, "*_gemini*.mp4"))):
            if os.path.exists(vp[:-4] + "_raw.mp4"): continue     # 模式一：贴回文字后的成品与原始生成各一份，只按原始生成计一次
            sec = mp4_seconds(vp)
            hd = mp4_height(vp) >= 1000                      # 高清版按 1080p 计
            usd = sec * P["gemini_video"]["usd_per_second_1080p" if hd else "usd_per_second_720p"]
            rows.append((d, os.path.basename(vp)[:-4], "Gemini 视频", f"{sec:.1f} 秒 {'1080P' if hd else '720P'}", usd * rate))
        # 改图
        seen = {}   # 同一张图可能同时有 .png 和转出的 .jpg：按文件名主干只计一次
        for ip in glob.glob(os.path.join(full, "images", "*.*")):
            seen.setdefault(os.path.splitext(os.path.basename(ip))[0], ip)
        imgs = list(seen.values())
        n_cn = 0
        for ip in imgs:   # 国内改图：日志里记有千问模型名
            lp = os.path.join(full, "logs", "img_" + os.path.splitext(os.path.basename(ip))[0] + ".json")
            if os.path.exists(lp) and "qwen-image" in open(lp, encoding="utf-8").read(4000): n_cn += 1
        if imgs:
            n_f = len(imgs) - n_cn
            if n_f: rows.append((d, "images", "改图", f"{n_f} 张", n_f * P["image_edit"]["usd_per_image"] * rate))
            if n_cn: rows.append((d, "images_cn", "国内改图", f"{n_cn} 张", n_cn * P["image_edit_cn"]["usd_per_image"] * rate))
        # 旁白与配乐（out_audio*）
        for lp in sorted(glob.glob(os.path.join(full, "logs", "tts_*.json"))):
            try:
                d_ = json.load(open(lp, encoding="utf-8"))
                tok = 0
                for e in d_:
                    x = e.get("data") if isinstance(e, dict) else None
                    if isinstance(x, dict):
                        um = x.get("usageMetadata") or x.get("usage") or {}
                        tok = max(tok, int(um.get("candidatesTokenCount") or um.get("total_output_tokens") or 0))
                if "qwen-audio" in json.dumps(d_):   # 国内旁白：按百炼 usage 里的输出 token 计
                    otok = 0
                    for e in d_:
                        x = e.get("data") if isinstance(e, dict) else None
                        if isinstance(x, dict) and isinstance(x.get("usage"), dict):
                            otok = max(otok, int(x["usage"].get("output_tokens") or 0))
                    rows.append((d, os.path.basename(lp)[:-5], "国内旁白", f"{otok} 输出 token",
                                 otok / 1e6 * P["tts_cn"]["usd_per_million_output_tokens"] * rate))
                    continue
                rows.append((d, os.path.basename(lp)[:-5], "旁白", f"{tok} 音频 token",
                             tok / 1e6 * P["tts"]["usd_per_million_output_tokens"] * rate))
            except Exception:
                pass
        for mp in sorted(glob.glob(os.path.join(full, "music", "*.*"))):
            rows.append((d, os.path.basename(mp), "配乐", "1 段", P["music"]["usd_per_track"] * rate))
    # 汇总
    tot = {}
    for d, name, kind, qty, cny in rows:
        tot.setdefault(d, {}).setdefault(kind, 0.0); tot[d][kind] += cny
    print(f"价目：Wan 默认区域 {region}（日志记有区域的任务按日志），720P {wan_price['720P']} 元/秒；Gemini 视频 {P['gemini_video']['usd_per_second_720p']} 美元/秒；"
          f"汇率 {rate}（价格核对日期 {P.get('checked', '?')}）\n")
    grand = 0.0
    for d in dirs:
        if d not in tot: continue
        s = sum(tot[d].values()); grand += s
        parts = "，".join(f"{k} {v:.2f}" for k, v in sorted(tot[d].items()))
        print(f"{d:<16} 合计 {s:8.2f} 元（{parts}）")
    print(f"\n总计 {grand:.2f} 元 ≈ {grand / rate:.2f} 美元")
    if csv_out:
        with open(csv_out, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f); w.writerow(["目录", "任务", "类别", "用量", "金额(元)"])
            for r in rows: w.writerow(list(r[:4]) + [f"{r[4]:.4f}"])
        print("明细 →", csv_out)

if __name__ == "__main__":
    main()
