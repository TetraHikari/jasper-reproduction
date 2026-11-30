import json, os
os.chdir(os.path.expanduser("~/Jasper-repro/results/step3"))
a = json.load(open("query_check_ch50_np.json")); b = json.load(open("query_check_ch50_test.json"))
pre, np_ = [a[k] for k in a]; post, t = [b[k] for k in b]
same_np = sum(p["md5"] == x["md5"] for p, x in zip(pre, np_))
same_t = sum(p["md5"] == x["md5"] for p, x in zip(pre, t))
chg = ["Q%d" % p["q"] for p, x in zip(pre, post) if p["md5"] != x["md5"]]
out = ("ref = ch50 before any benchmark (query_check_ch50_np.json); ch50_after = ch50 after the aborted OOM warm-up\n"
       f"ch50_test_np == ref: {same_np}/22; ch50_test == ref: {same_t}/22; ch50_after differs from ref for: {chg}\n")
open("query_md5_summary_ch50.txt", "w").write(out); print(out)
