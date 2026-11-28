"""Download NLLB-200-distilled-600M with 4 parallel Range streams per file.

Adapted from the proven ready-models/download_parallel.py (same egress
proxy stall workaround: direct urllib Range requests, ~2 MB/s).
Resumable: chunk files / .part files are kept until a file verifies.
Run:  python download_model.py   (from features/; ~2.5 GB total)
"""
import os
import threading
import time
import urllib.request

BASE = "https://huggingface.co/{repo}/resolve/main/{name}"
NSTREAMS = 4
REPO = "facebook/nllb-200-distilled-600M"
DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                   "models", "nllb-200-distilled-600M")
FILES = ["config.json", "generation_config.json", "pytorch_model.bin",
         "sentencepiece.bpe.model", "special_tokens_map.json",
         "tokenizer.json", "tokenizer_config.json", "README.md"]


def content_length(url):
    req = urllib.request.Request(url, method="HEAD")
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers.get("Content-Length", "0"))


def fetch_range(url, start, end, path):
    want = end - start + 1
    have = os.path.getsize(path) if os.path.exists(path) else 0
    if have >= want:
        return True
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(
                url, headers={"Range": f"bytes={start + have}-{end}"})
            with urllib.request.urlopen(req, timeout=120) as r:
                with open(path, "ab" if have else "wb") as f:
                    while True:
                        buf = r.read(1024 * 1024)
                        if not buf:
                            break
                        f.write(buf)
                        have += len(buf)
            if have == want:
                return True
            print(f"  chunk {os.path.basename(path)} size {have} != {want}, retry",
                  flush=True)
        except Exception as e:
            print(f"  chunk {os.path.basename(path)} attempt {attempt} failed: "
                  f"{type(e).__name__} {e}", flush=True)
            time.sleep(5)
    return False


def download_file(url, dest, total):
    if os.path.exists(dest) and os.path.getsize(dest) == total:
        print(f"skip (exists, {total} bytes): {dest}", flush=True)
        return True
    if total < 32 * 1024 * 1024:
        if not fetch_range(url, 0, total - 1, dest + ".part"):
            return False
        os.replace(dest + ".part", dest)
        return _finish(dest, total)
    step = total // NSTREAMS
    ranges = []
    for i in range(NSTREAMS):
        s = i * step
        e = total - 1 if i == NSTREAMS - 1 else (i + 1) * step - 1
        ranges.append((s, e))
    threads = []
    results = [None] * NSTREAMS
    for i, (s, e) in enumerate(ranges):
        chunk = f"{dest}.chunk{i}"
        t = threading.Thread(target=lambda i=i, s=s, e=e, c=chunk: results.__setitem__(
            i, fetch_range(url, s, e, c)))
        t.start()
        threads.append(t)
    for t in threads:
        t.join()
    if not all(results):
        print(f"  FAILED chunks for {dest}: {results}", flush=True)
        return False
    with open(dest, "wb") as out:
        for i in range(NSTREAMS):
            chunk = f"{dest}.chunk{i}"
            with open(chunk, "rb") as f:
                out.write(f.read())
            os.remove(chunk)
    return _finish(dest, total)


def _finish(dest, total):
    got = os.path.getsize(dest)
    if got != total:
        print(f"  size mismatch {dest}: {got} != {total}", flush=True)
        return False
    print(f"  OK {dest} ({got} bytes)", flush=True)
    return True


def main():
    t0 = time.time()
    os.makedirs(DIR, exist_ok=True)
    ok = True
    for name in FILES:
        dest = os.path.join(DIR, name)
        url = BASE.format(repo=REPO, name=name)
        total = content_length(url)
        print(f"downloading {REPO}/{name} ({total} bytes)", flush=True)
        if not download_file(url, dest, total):
            print(f"FAILED: {REPO}/{name}", flush=True)
            ok = False
    print(f"{'DONE' if ok else 'FAILED'} in {time.time()-t0:.0f}s", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
