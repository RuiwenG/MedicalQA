#!/usr/bin/env python3
"""Transcribe the fine-tuning videos (train.csv) with several GPU jobs sharing one queue.

Same transcription as the evaluation set: openai-whisper large-v3 through
preprocess.transcribe(), raw output in Train/<n>/Transcript-openai-whisper/, then
clean_transcripts.py's repetition-loop rule into Train/<n>/Transcript/.

Any number of workers (Slurm jobs, any node) can run this at once on the same --root:

* Claims. A worker takes a video by creating .claims/<n>/ (mkdir is atomic), so no
  two workers ever do the same video. Longest videos go first.
* No half videos. Audio downloads into a private .work-* folder and is moved into
  Train/<n>/Audio/ only when complete; transcripts are written to temp files and
  renamed into place only after Whisper has finished the whole video. A video is
  done when both Transcript-openai-whisper/ and Transcript/ hold their JSON.
* Resumable. A claim whose Slurm job is no longer running (preempted, timed out,
  crashed) is stale: the next worker to reach it deletes the leftovers and redoes
  the video from the start (keeping a fully downloaded audio file). A requeued job
  takes back its own claims at start-up. On SIGTERM a worker releases its claim.
* Failures. A video that fails --max-failures times (e.g. a blocked download) is
  left for a human and listed in .failed/; the others continue.

    python transcribe_train.py --root /path/to/workdir             # run a worker
    python transcribe_train.py --root ... --status                 # progress only
    python transcribe_train.py --root ... --only 47 --out Timing-l40s   # timing test
"""
import argparse
import csv
import json
import os
import random
import shutil
import signal
import socket
import subprocess
import sys
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

RAW = "Transcript-openai-whisper"
CLEAN = "Transcript"
LANG = {"english": "en", "spanish": "es"}
JOB = os.environ.get("SLURM_JOB_ID", "")
# One job may run several workers (one per GPU); each has its own slot. A claim's key
# (job, slot) survives a requeue, while ME (host, pid) does not.
SLOT = os.environ.get("WORKER_SLOT", "0")
KEY = f"{JOB}:{SLOT}"
ME = f"{JOB or 'local'}.{SLOT}@{socket.gethostname()}:{os.getpid()}"


class Stop(Exception):
    """SIGTERM/SIGINT: Slurm is stopping this job."""


def on_signal(signum, frame):
    raise Stop(f"signal {signum}")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log(msg):
    print(f"[{datetime.now():%m-%d %H:%M:%S} {ME}] {msg}", flush=True)


def write_json_atomic(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def job_alive(job_id):
    """True if the Slurm job is pending/running (or we cannot tell)."""
    if not job_id:
        return False  # a local run that left a claim behind is gone once it is not us
    try:
        out = subprocess.run(["squeue", "-h", "-j", job_id, "-o", "%T"], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return True  # unsure: leave it alone, a later pass will look again
    if out.returncode != 0:
        return "Invalid job id" not in out.stderr  # finished jobs are unknown to squeue
    return out.stdout.strip() in {"RUNNING", "PENDING", "CONFIGURING", "COMPLETING", "SUSPENDED"}


class Queue:
    def __init__(self, root, out, csv_path, only, skip, max_failures):
        self.root, self.out = root, root / out
        self.claims, self.failed = root / ".claims" / out, root / ".failed" / out
        for d in (self.out, self.claims, self.failed):
            d.mkdir(parents=True, exist_ok=True)
        with open(csv_path, newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        if only:
            rows = [r for r in rows if int(r["index"]) in only]
        rows = [r for r in rows if int(r["index"]) not in skip]
        rows.sort(key=lambda r: -float(r["minutes"] or 0))  # longest first
        self.rows = rows
        self.max_failures = max_failures

    def paths(self, idx, lang):
        d = self.out / str(idx)
        return d, d / RAW / f"transcript-{lang}.json", d / CLEAN / f"transcript-{lang}.json"

    def done(self, idx, lang):
        _, raw, clean = self.paths(idx, lang)
        return raw.exists() and clean.exists()

    def failures(self, idx):
        f = self.failed / f"{idx}.json"
        return json.loads(f.read_text())["failures"] if f.exists() else []

    # --- claims -------------------------------------------------------------
    def owner(self, claim):
        try:
            return json.loads((claim / "owner.json").read_text())
        except (OSError, ValueError):
            return None

    def try_claim(self, idx):
        claim = self.claims / str(idx)
        try:
            claim.mkdir()
        except FileExistsError:
            info = self.owner(claim)
            if info is None:
                # mkdir done but owner.json not written yet: the owner is starting, or died
                # in that instant. Treat as stale only if it is old.
                if time.time() - claim.stat().st_mtime < 600:
                    return False
            elif JOB and info.get("key") == KEY and info.get("me") != ME:
                pass  # this worker before a requeue: take it back
            elif job_alive(info.get("job", "")):
                return False
            # stale: exactly one worker wins the rename
            grave = claim.with_name(f"{claim.name}.stale-{os.getpid()}-{random.randrange(1 << 30)}")
            try:
                os.rename(claim, grave)
            except OSError:
                return False
            shutil.rmtree(grave, ignore_errors=True)
            log(f"video {idx}: stale claim from {info and info.get('me')} removed, restarting it")
            try:
                claim.mkdir()
            except FileExistsError:
                return False
        write_json_atomic(claim / "owner.json", {"job": JOB, "key": KEY, "me": ME, "since": now()})
        return True

    def release(self, idx):
        shutil.rmtree(self.claims / str(idx), ignore_errors=True)

    # --- one video ------------------------------------------------------------
    def do_video(self, row, args):
        idx, lang = int(row["index"]), LANG.get(row["language"].strip().lower(), "en")
        vdir, raw, clean = self.paths(idx, lang)
        # leftovers of an earlier attempt by anyone: start clean (complete audio is kept)
        for old in vdir.glob(".work-*"):
            shutil.rmtree(old, ignore_errors=True)
        work = vdir / f".work-{JOB or 'local'}.{SLOT}-{os.getpid()}"
        work.mkdir(parents=True)
        try:
            audio = self.audio(row, vdir, work, args)
            if not raw.exists():
                t0 = time.time()
                import preprocess
                preprocess.transcribe(audio, work, row["language"] or "English", engine="openai")
                secs = time.time() - t0
                (vdir / RAW).mkdir(parents=True, exist_ok=True)
                srt = work / f"transcript_{lang}.srt"
                if srt.exists():
                    os.replace(srt, vdir / RAW / srt.name)
                os.replace(work / f"transcript-{lang}.json", raw)  # the JSON last: it marks done
                minutes = float(row["minutes"] or 0)
                log(f"video {idx}: transcribed {minutes:.1f} min in {secs / 60:.1f} min "
                    f"({minutes * 60 / secs:.1f}x real time)")
                write_json_atomic(vdir / RAW / "timing.json", {
                    "seconds": round(secs, 1), "video_minutes": minutes, "node": socket.gethostname(),
                    "gpu": gpu_name(), "job": JOB, "finished": now()})
            self.clean(raw, clean)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    def audio(self, row, vdir, work, args):
        adir = vdir / "Audio"
        have = sorted(adir.glob("audio.*")) if adir.exists() else []
        if have:
            return have[0]
        cmd = ["yt-dlp", "--no-update", "--no-playlist", "-f", "bestaudio", "--no-progress",
               "--retries", "10", "--fragment-retries", "10",
               "-o", str(work / "audio.%(ext)s"), "--print", "after_move:filepath", row["url"]]
        if args.cookies:
            cmd[1:1] = ["--cookies", args.cookies]
        t0 = time.time()
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=3600)
        if out.returncode != 0:
            raise RuntimeError(f"yt-dlp failed: {out.stderr.strip()[-600:]}")
        got = Path(out.stdout.strip().splitlines()[-1])
        adir.mkdir(exist_ok=True)
        final = adir / f"audio{got.suffix}"
        os.replace(got, final)
        log(f"video {row['index']}: audio downloaded in {time.time() - t0:.0f} s ({final.stat().st_size >> 20} MB)")
        return final

    @staticmethod
    def clean(raw, clean):
        if clean.exists():
            return
        from clean_transcripts import collapse
        kept, runs = collapse(json.loads(raw.read_text(encoding="utf-8")))
        write_json_atomic(clean, kept)
        if runs:
            write_json_atomic(clean.parent / "cleanup_runs.json", runs)

    # --- the loop -------------------------------------------------------------
    def status(self):
        counts = {"done": 0, "claimed": 0, "failed": 0, "todo": 0}
        for r in self.rows:
            idx, lang = int(r["index"]), LANG.get(r["language"].strip().lower(), "en")
            if self.done(idx, lang):
                counts["done"] += 1
            elif len(self.failures(idx)) >= self.max_failures:
                counts["failed"] += 1
            elif (self.claims / str(idx)).exists():
                counts["claimed"] += 1
            else:
                counts["todo"] += 1
        return counts

    def run(self, args):
        while True:
            worked = False
            for row in self.rows:
                idx, lang = int(row["index"]), LANG.get(row["language"].strip().lower(), "en")
                fails = self.failures(idx)
                if self.done(idx, lang) or len(fails) >= self.max_failures:
                    continue
                if fails and time.time() - datetime.fromisoformat(fails[-1]["when"]).timestamp() < args.retry_after:
                    continue  # failed recently (e.g. YouTube refused): give it time before retrying
                if not self.try_claim(idx):
                    continue
                worked = True
                try:
                    if self.done(idx, lang):  # finished by someone between our check and claim
                        continue
                    log(f"video {idx}: start ({row['minutes']} min) {row['title'][:70]}")
                    self.do_video(row, args)
                    log(f"video {idx}: done")
                except Stop:
                    log(f"video {idx}: stopped by Slurm; released, it restarts from scratch")
                    self.release(idx)
                    raise
                except Exception as e:  # noqa: BLE001 - record and move on
                    fails = self.failures(idx) + [{"when": now(), "me": ME, "error": repr(e)[-1500:],
                                                   "trace": traceback.format_exc()[-3000:]}]
                    write_json_atomic(self.failed / f"{idx}.json", {"index": idx, "failures": fails})
                    log(f"video {idx}: FAILED ({len(fails)}/{self.max_failures}): {e!r}"[:600])
                finally:
                    self.release(idx)
            c = self.status()
            log(f"pass over: {c}")
            if c["todo"] == 0 and c["claimed"] == 0:
                return c
            if not worked:
                # everything left is claimed by live workers; look again later in case one dies
                time.sleep(args.poll)


def gpu_name():
    try:
        import torch
        return torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu"
    except Exception:  # noqa: BLE001
        return "?"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, required=True, help="work dir holding train.csv and the output")
    ap.add_argument("--csv", type=Path, default=None, help="default: <root>/train.csv")
    ap.add_argument("--out", default="Train", help="output folder under --root (default Train)")
    ap.add_argument("--only", nargs="+", type=int, default=[])
    ap.add_argument("--skip", nargs="+", type=int, default=[])
    ap.add_argument("--max-failures", type=int, default=3)
    ap.add_argument("--poll", type=int, default=300, help="seconds between rescans at the tail")
    ap.add_argument("--retry-after", type=int, default=900,
                    help="seconds to wait before retrying a video that failed (default 900)")
    ap.add_argument("--cookies", default=None)
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args(argv)
    q = Queue(args.root, args.out, args.csv or args.root / "train.csv", set(args.only), set(args.skip),
              args.max_failures)
    if args.status:
        print(json.dumps(q.status()))
        for f in sorted(q.failed.glob("*.json")):
            d = json.loads(f.read_text())
            print(f"failed {d['index']} x{len(d['failures'])}: {d['failures'][-1]['error'][:200]}")
        return
    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    log(f"worker start: {len(q.rows)} videos in queue, {q.status()}")
    try:
        log(f"worker finished: {q.run(args)}")
    except Stop as e:
        log(f"worker stopped: {e}")
        sys.exit(143)


if __name__ == "__main__":
    main()
