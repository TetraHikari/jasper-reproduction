"""Step 3 task 3: run the UNMODIFIED upstream dev/advisor.py with
  * a fixed seed (python `random` + numpy; PYTHONHASHSEED must be set by the caller, see scripts/run_advisor_step3.sh),
  * an optional shadow `estimator` package (gen_estimator_meta.py output) placed first on sys.path,
  * its own working directory (advisor writes Output/best_advisor_0717_6000.txt relative to cwd).
usage: run_advisor_seeded.py --seed 1 --shadow ~/Jasper-repro/shadow/ch50 --workdir DIR
"""
import argparse, os, random, runpy, sys, time, json

ap = argparse.ArgumentParser()
ap.add_argument("--seed", type=int, required=True)
ap.add_argument("--shadow", default="")
ap.add_argument("--workdir", required=True)
a = ap.parse_args()
DEV = os.path.expanduser("~/Jasper/dev")
wd = os.path.abspath(os.path.expanduser(a.workdir))
os.makedirs(os.path.join(wd, "Output"), exist_ok=True)
os.environ.setdefault("JASPER_LOG", os.path.join(wd, "Output", "jasper.log"))
sys.path[:0] = ([os.path.abspath(os.path.expanduser(a.shadow))] if a.shadow else []) + [DEV]
random.seed(a.seed)
try:
    import numpy as np
    np.random.seed(a.seed)
except ImportError:
    pass
os.chdir(wd)
import estimator  # noqa: E402  (check which package is used)
print("estimator package:", estimator.__file__, "PYTHONHASHSEED=", os.environ.get("PYTHONHASHSEED"), flush=True)
t0 = time.time(); c0 = time.process_time()
try:
    runpy.run_path(os.path.join(DEV, "advisor.py"), run_name="__main__")
except TypeError as e:   # S4: upstream logging.info(...) calls at the very end raise after the JSON is written
    print("ignored upstream TypeError at end of advisor.py:", e)
wall = time.time() - t0; cpu = time.process_time() - c0
load1 = os.getloadavg()[0]
json.dump({"seed": a.seed, "shadow": a.shadow, "wall_s": wall, "cpu_s": cpu, "loadavg1_at_end": load1}, open(os.path.join(wd, "run.json"), "w"))
print(f"WALL_S {wall:.1f} CPU_S {cpu:.1f} LOAD1 {load1:.1f}")
