"""Checks the queue refresh in kit_autopost.py against a pretend Facebook. Run: python scripts/test_refresh.py"""
import contextlib, datetime as dt, io, json, os, pathlib, shutil, sys, tempfile
HERE = pathlib.Path(__file__).resolve().parent; sys.path.insert(0, str(HERE))
import kit_autopost as k
k.check_in = lambda c: None                                  # never tell the real sheet about test branches

KITS = pathlib.Path(tempfile.mkdtemp()) / "kits"            # a copy, so central.json and captions can be changed
shutil.copytree(HERE.parent / "kits" / "Kit_1", KITS / "Kit_1"); shutil.copytree(HERE.parent / "kits" / "Images", KITS / "Images")
IMP = "Promoted by Test Branch of 1 Test Street"
OLD = "2020-01-01T00:00:00+00:00"


class FB:
    def __init__(s): s.posts, s.n, s.fail_upload, s.stuck, s.no_read = {}, 1000, 0, (lambda i: False), False
    def graph(s, path, token, fields=None, files=None, method=None):
        if path == "me" or path == "1": return {"id": "1", "name": "Test"}
        if path.endswith("/scheduled_posts"):
            if s.no_read: raise RuntimeError("no permission (code 200)")
            items = sorted(s.posts.items()); i = int((fields or {}).get("after", 0)); page = items[i:i + 5]
            r = {"data": [{"id": f"1_{a}", "message": m, "scheduled_publish_time": t} for a, (t, m) in page], "paging": {"cursors": {"after": str(i + 5)}}}
            if i + 5 < len(items): r["paging"]["next"] = "x"
            return r
        if method == "DELETE":
            if not s.stuck(path): s.posts.pop(path)
            return {"success": True}
        if path in s.posts: return {"id": path}
        raise RuntimeError("Object does not exist (code 100)")
    def upload(s, page, token, img, text, when=None):
        if s.fail_upload == 1: s.fail_upload = 0; raise RuntimeError("limit (code 4)")
        if s.fail_upload: s.fail_upload -= 1
        assert [t for t, _ in s.posts.values()].count(int(when.timestamp())) < 2, "three posts in one slot"
        s.n += 1; s.posts[str(s.n)] = (int(when.timestamp()), text); return {"id": str(s.n)}


def world(refresh=True, legacy=True, **extra):
    d = pathlib.Path(tempfile.mkdtemp()); fb = FB(); k.graph, k.upload, k.time.sleep = fb.graph, fb.upload, lambda _: None
    os.environ.update(FB_PAGE_ID="1", FB_PAGE_TOKEN="t")
    c = {"enabled": True, "kit": 1, "hashtag": "Test", "imprint": IMP, "midday_time": "12:15", "evening_time": "17:45", "branch_name": "Restore Britain Testford", **extra}
    (d / "config.json").write_text(json.dumps(c)); run(d); first = json.loads((d / "state.json").read_text())
    for v in first.values():
        v["at"] = OLD
        if legacy: v.pop("caption"); v.pop("image")
    (d / "state.json").write_text(json.dumps(first))
    if refresh: (d / "config.json").write_text(json.dumps({**c, "refresh_queued_before": "2026-12-30 16:00"}))
    return d, fb, first


def run(d, *extra):
    sys.argv = ["x", "--kits", str(KITS), "--config", str(d / "config.json"), "--state", str(d / "state.json"), *extra]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try: k.main(); code = 0
        except SystemExit as e: code = e.code
    return code, out.getvalue(), json.loads((d / "state.json").read_text()) if (d / "state.json").exists() else {}


def far(first, d):
    c = {"midday": "12:15", "evening": "17:45"}; lim = dt.datetime.now(k.LONDON) + dt.timedelta(minutes=30)
    return [x for x in sorted(first) if dt.datetime.fromisoformat(f"{x[:10]} {c[x[11:]]}").replace(tzinfo=k.LONDON) > lim]


def times(fb): return sorted(t for t, _ in fb.posts.values())


d, fb, a = world(refresh=False); before = dict(fb.posts); run(d); assert fb.posts == before; print("ok  off by default: nothing touched")
d, fb, a = world(); before = dict(fb.posts); _, o, s = run(d, "--dry-run"); assert fb.posts == before and s == a and "would refresh" in o; print("ok  preview changes nothing")
d, fb, a = world(); t = times(fb); f = far(a, d); _, o, s = run(d)
assert times(fb) == t and set(s) == set(a) and all((s[x]["fb_id"] != a[x]["fb_id"]) == (x in f) for x in a) and len(f) > 10
print(f"ok  swapped {len(f)}, kept {len(a) - len(f)} due within 30 minutes, same times, no doubles")
now = dict(fb.posts); run(d); assert fb.posts == now; print("ok  second run does nothing more")
d, fb, a = world(); f = far(a, d); gone, moved, edited = f[0], f[1], f[2]
del fb.posts[a[gone]["fb_id"]]; i = a[moved]["fb_id"]; fb.posts[i] = (fb.posts[i][0] + 3600, fb.posts[i][1]); j = a[edited]["fb_id"]; fb.posts[j] = (fb.posts[j][0], "My own words")
_, o, s = run(d); assert all(s[x]["fb_id"] == a[x]["fb_id"] for x in (gone, moved, edited)) and fb.posts[j][1] == "My own words" and a[gone]["fb_id"] not in fb.posts and i in fb.posts
assert s[f[3]]["fb_id"] != a[f[3]]["fb_id"]; print("ok  deleted, moved and reworded posts left alone")
d, fb, a = world(); t = times(fb); fb.fail_upload = 4; _, o, s = run(d); assert times(fb) == t and set(s) == set(a) and sum(s[x] != a[x] for x in a) == 3; run(d); assert times(fb) == t; print("ok  Facebook limit part-way: no gap, no doubles, next run finishes")
d, fb, a = world(); before = dict(fb.posts); fb.stuck = lambda i: i in before; code, o, s = run(d); assert code and s == a and fb.posts == before; print("ok  old post can't be deleted: put back exactly as it was")
d, fb, a = world(); t = times(fb); fb.stuck = lambda i: True; code, o, s = run(d); assert "BOTH" in str(code) and len(fb.posts) == len(t) + 1; fb.stuck = lambda i: False; run(d); assert times(fb) == t; print("ok  nothing can be deleted: warns, and the next run clears the double")
d, fb, a = world(); fb.no_read = True; _, o, s = run(d); assert s == a and "Refresh skipped" in o; print("ok  can't read the queue: nothing touched")


# ---- central.json
def central(text):
    (KITS.parent / "central.json").write_text(text if isinstance(text, str) else json.dumps({"refreshes": text}))
def swapped(a, s): return [x for x in sorted(a) if s[x]["fb_id"] != a[x]["fb_id"]]
E = {"why": "test", "queued_before": "2026-12-30 16:00"}
central([{**E, "branches": ["testford"]}]); d, fb, a = world(False); t = times(fb); _, o, s = run(d); assert swapped(a, s) == far(a, d) and times(fb) == t; print("ok  central: named branch swapped")
now = dict(fb.posts); run(d); assert fb.posts == now; print("ok  central: only once")
central([{**E, "branches": ["Elsewhere"]}]); d, fb, a = world(False); _, o, s = run(d); assert s == a; print("ok  central: other branches untouched")
central([{**E, "branches": "all"}]); d, fb, a = world(False); _, o, s = run(d); assert swapped(a, s) == far(a, d); print("ok  central: all branches")
d, fb, a = world(False, central_refresh=False); _, o, s = run(d); assert s == a; print("ok  central: branch can opt out")
one = a[far(a, d)[0]]["post_id"]; central([{**E, "branches": "all", "posts": [one]}]); d, fb, a = world(False); _, o, s = run(d); assert swapped(a, s) and all(a[x]["post_id"] == one for x in swapped(a, s)); print("ok  central: chosen posts only")
central([{**E, "branches": "all"}]); d, fb, a = world(False); (d / "images").mkdir(); mine = far(a, d)[0]; shutil.copy(KITS / "Images" / f"{a[mine]['post_id']}.png", d / "images"); _, o, s = run(d); assert mine not in swapped(a, s) and len(swapped(a, s)) > 5; print("ok  central: a branch's own cards left alone")
for bad in ("{oops", "[]", [{"why": "x"}, 5, {**E, "branches": "all", "queued_before": "soon"}, {**E, "branches": "testford"}, {**E, "branches": [""]}]):
    central(bad); d, fb, a = world(False); code, o, s = run(d); assert code == 0 and s == a, o
print("ok  central: mistakes in the file never stop posting")
central([{**E, "branches": "all"}]); d, fb, a = world(False, legacy=False); _, o, s = run(d); assert s == a and "already up to date" in o; print("ok  unchanged cards aren't swapped for nothing")
d, fb, a = world(False, legacy=False); f = far(a, d); pid = a[f[0]]["post_id"]; cap = KITS / "Kit_1" / "captions" / f"{pid}.txt"; old = cap.read_bytes()
cap.write_text("Corrected figure.\n\n#YOURTOWN #X\n\n[Promoted by YOU]", encoding="utf-8"); j = a[f[1]]["fb_id"]; fb.posts[j] = (fb.posts[j][0], "My own words"); _, o, s = run(d); cap.write_bytes(old)
assert f[0] in swapped(a, s) and any("Corrected figure" in m for _, m in fb.posts.values()) and fb.posts[j][1] == "My own words"; print("ok  corrected captions go out, hand-edited ones are kept")
d, fb, a = world(False); f = far(a, d); pid = a[f[0]]["post_id"]; cap = KITS / "Kit_1" / "captions" / f"{pid}.txt"; old = cap.read_bytes()
(KITS.parent / "old_captions.json").write_text(json.dumps({pid: [old.decode("utf-8")]}), encoding="utf-8"); j = a[f[1]]["fb_id"]; fb.posts[j] = (fb.posts[j][0], "My own words")
cap.write_text("Corrected figure.\n\n#YOURTOWN #X\n\n[Promoted by YOU]", encoding="utf-8"); _, o, s = run(d); cap.write_bytes(old)
assert f[0] in swapped(a, s) and any("Corrected figure" in m for _, m in fb.posts.values()) and fb.posts[j][1] == "My own words"; print("ok  older posts: a caption corrected centrally isn't mistaken for a branch's edit")
