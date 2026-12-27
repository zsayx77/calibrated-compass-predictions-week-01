"""Sandbox entrypoint: copy the bind file to /output byte-identical."""
import os
import shutil


def main():
    src = None
    for cand in ("/bot/PREDICTED.json", "PREDICTED.json",
                 os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREDICTED.json")):
        if os.path.exists(cand):
            src = cand
            break
    if src is None:
        raise SystemExit("PREDICTED.json not found")
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(src, "/output/PREDICTED.json")


if __name__ == "__main__":
    main()
