"""Genera 6 clips de Ara (motion 9:16) vía Veo 3.1 en Google Flow.
Cada clip se corre como UN batch independiente (proyecto fresco por clip),
que es el único modo confiable probado: en un proyecto multi-clip, tras la
primera generación la UI de Flow no reaparece el panel de ajustes y los clips
siguientes fallan. Un batch con un solo job SIEMPRE sale limpio.
"""
import json, subprocess, sys, os, time

GUION = "/home/matias/saladillo-vivo-pro/guion_ara_1055.json"
FLOWPY = "/home/matias/google-flow-skill/flow.py"
PY = "/home/matias/google-flow-skill/.venv/bin/python"
OUT = "/home/matias/google-flow-skill/outputs"
FINAL = "/home/matias/videos/ara_clips_1055"

with open(GUION, encoding="utf8") as f:
    guion = json.load(f)

jobs = guion["jobs"]
os.makedirs(FINAL, exist_ok=True)
failures = []
for i, job in enumerate(jobs, 1):
    name = job["name"]
    single = {
        "project": f"ara_1055_{name}",
        "defaults": guion["defaults"],
        "jobs": [job],
    }
    path = f"/home/matias/saladillo-vivo-pro/_single_{name}.json"
    with open(path, "w", encoding="utf8") as f:
        json.dump(single, f, ensure_ascii=False, indent=2)

    print(f"\n=== [{i}/{len(jobs)}] {name} ===", flush=True)
    rc = subprocess.call([PY, FLOWPY, "batch", path])
    # buscar el mp4 producido
    clip_dir = os.path.join(OUT, single["project"])
    found = None
    if os.path.isdir(clip_dir):
        for root, _, files in os.walk(clip_dir):
            for fn in files:
                if fn.endswith(".mp4"):
                    found = os.path.join(root, fn)
                    break
            if found:
                break
    if found and os.path.getsize(found) > 50_000:
        dest = os.path.join(FINAL, f"{name}.mp4")
        os.replace(found, dest)
        print(f"  OK -> {dest} ({os.path.getsize(dest)//1024} KB)", flush=True)
    else:
        failures.append(name)
        print(f"  FALLO {name}: rc={rc} found={found}", flush=True)

print("\n===== RESUMEN =====", flush=True)
print("Clips generados:", sorted(os.listdir(FINAL)), flush=True)
print("Fallos:", failures or "ninguno", flush=True)