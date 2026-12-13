"""Refresh this repo's kits/ from the build (Restore_Britain/output/kits). Run after tools/build_kits.py."""
import csv, shutil, pathlib
HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE.parents[1] / "output" / "kits"
dst = HERE / "kits"
if dst.exists(): shutil.rmtree(dst)
shutil.copytree(SRC / "Images", dst / "Images")
for kd in sorted(SRC.glob("Kit_*")):
    out = dst / kd.name; (out / "captions").mkdir(parents=True)
    rows = list(csv.DictReader(open(kd / "calendar.csv", encoding="utf-8")))
    for r in rows:
        shutil.copy(kd / r["caption"], out / "captions" / f"{r['post_id']}.txt")
    with open(out / "calendar.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n"); w.writerow(["date", "day", "slot", "post_id", "weight", "repeat", "notes"])
        for r in rows: w.writerow([r["date"], r["day"], r["slot"], r["post_id"], r["weight"], r["repeat"], r["notes"]])
    print(kd.name, len(rows), "rows")
