"""Supabase（PostgREST）最小客户端：制作端只用 service role，不引入 supabase-py。
环境变量：SUPABASE_URL、SUPABASE_SERVICE_ROLE_KEY（写在 /srv/anim/.env）。"""
import json, os, time, urllib.error, urllib.parse, urllib.request


def _env(n):
    v = "".join((os.environ.get(n) or "").split()).strip("'\"")
    if not v: raise RuntimeError(f"没有配置 {n}")
    return v


def _req(method, path, body=None, params=None, prefer=None):
    url = _env("SUPABASE_URL").rstrip("/") + "/rest/v1/" + path
    if params: url += "?" + urllib.parse.urlencode(params)
    try: key = _env("SUPABASE_SERVICE_ROLE_KEY")
    except RuntimeError: key = _env("SUPABASE_SERVICE_KEY")      # Render 上 nal-api 用的可能是这个名字
    h = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    if prefer: h["Prefer"] = prefer
    data = json.dumps(body).encode() if body is not None else None
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h, method=method), timeout=60) as r:
                txt = r.read().decode()
                return json.loads(txt) if txt else None
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:300]
            if e.code >= 500 and k < 3: time.sleep(5 * (k + 1)); continue
            raise RuntimeError(f"Supabase {method} {path} HTTP {e.code}: {msg}")
        except urllib.error.URLError:
            if k < 3: time.sleep(5 * (k + 1)); continue
            raise


def claim(worker):
    r = _req("POST", "rpc/anim_claim_job", {"worker": worker})
    return r[0] if r else None


def order(order_id):
    r = _req("GET", "anim_orders", params={"id": f"eq.{order_id}", "select": "*"})
    return r[0] if r else None


def update_order(order_id, **fields):
    _req("PATCH", "anim_orders", fields, params={"id": f"eq.{order_id}"}, prefer="return=minimal")


def finish_job(job_id, status, error=None):
    _req("PATCH", "anim_jobs", {"status": status, "error": error,
                                "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
         params={"id": f"eq.{job_id}"}, prefer="return=minimal")


def add_job(order_id, kind, payload=None):
    _req("POST", "anim_jobs", {"order_id": order_id, "kind": kind, "payload": payload or {}}, prefer="return=minimal")


def orders_where(**filters):
    params = {"select": "*"}; params.update({k: v for k, v in filters.items()})
    return _req("GET", "anim_orders", params=params) or []


def open_jobs(order_id):
    return _req("GET", "anim_jobs", params={"order_id": f"eq.{order_id}", "status": "in.(queued,running)", "select": "id"}) or []
