"""Tiny local server for hand-labeling 30 D4 dev answers.

Samples 30 items with a fixed seed across answered and abstained items, serves
scripts/label_page.html, and saves labels to data/results/human_labels.jsonl.

Usage:
  uv run python scripts/label_server.py
  uv run python scripts/label_server.py --report   # compute agreement % & kappa
"""
import argparse
import json
import random
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from secrag import grader  # noqa: E402

RUN_DIR = ROOT / "data" / "results" / "runs" / "D4" / "dev"
LABELS_PATH = ROOT / "data" / "results" / "human_labels.jsonl"
SAMPLE_PATH = ROOT / "data" / "results" / "human_sample_30.json"
HTML_PATH = Path(__file__).resolve().parent / "label_page.html"


def build_sample(n: int = 30, seed: int = 42) -> list[dict]:
    """Stratified sample of n items across answered and abstained outcomes."""
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(RUN_DIR.glob("*.json"))]
    rng = random.Random(seed)
    answered = [r for r in records if r.get("outcome") == "answered"]
    abstained = [r for r in records if r.get("outcome") != "answered"]
    n_ans = min(len(answered), round(n * len(answered) / len(records))) if records else 0
    n_abs = min(len(abstained), n - n_ans)
    picked = rng.sample(answered, n_ans) + rng.sample(abstained, n_abs)
    rng.shuffle(picked)
    items = [
        {
            "id": r["id"],
            "outcome": r.get("outcome", "abstained"),
            "question": r["question"],
            "gold_answer": r["gold_answer"],
            "answer": r.get("answer") or "",
        }
        for r in picked
    ]
    SAMPLE_PATH.parent.mkdir(parents=True, exist_ok=True)
    SAMPLE_PATH.write_text(json.dumps(items, indent=2), encoding="utf-8")
    return items


def load_labels() -> dict[str, str]:
    if not LABELS_PATH.exists():
        return {}
    out = {}
    for line in LABELS_PATH.read_text(encoding="utf-8").splitlines():
        if line.strip():
            obj = json.loads(line)
            out[obj["id"]] = obj["label"]
    return out


def save_label(qid: str, label: str) -> None:
    labels = load_labels()
    labels[qid] = label
    LABELS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with LABELS_PATH.open("w", encoding="utf-8") as f:
        for k, v in labels.items():
            f.write(json.dumps({"id": k, "label": v}) + "\n")


def report_agreement() -> None:
    labels = load_labels()
    if not labels:
        print("No human labels found yet.")
        return
    records = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in RUN_DIR.glob("*.json")}
    ids = [qid for qid in labels if qid in records]
    human = [labels[qid] for qid in ids]
    print(f"Human labels: {len(ids)}")
    for gk in grader.GRADER_MODELS:
        judge_raw = [records[qid].get("grades", {}).get(gk, {}).get("verdict") for qid in ids]
        if any(v is None for v in judge_raw):
            print(f"  {gk}: missing grades for some labeled items")
            continue
        # Map abstained -> incorrect for binary agreement against human correct/incorrect
        judge_bin = ["correct" if v == "correct" else "incorrect" for v in judge_raw]
        m = grader.agreement(human, judge_bin)
        print(f"  {gk}: agreement={m['agreement_pct']:.1f}% ({m['agree']}/{m['n']}) | kappa={m['kappa']:.3f}")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            body = HTML_PATH.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/items":
            items = json.loads(SAMPLE_PATH.read_text(encoding="utf-8")) if SAMPLE_PATH.exists() else build_sample()
            payload = json.dumps({"items": items, "labels": load_labels()}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(payload)
        else:
            self.send_error(404)

    def do_POST(self):
        if self.path == "/api/label":
            length = int(self.headers.get("Content-Length", "0"))
            data = json.loads(self.rfile.read(length))
            save_label(data["id"], data["label"])
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
        else:
            self.send_error(404)

    def log_message(self, format, *args):
        pass


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--sample-only", action="store_true")
    ap.add_argument("--report", action="store_true")
    args = ap.parse_args()

    if args.report:
        report_agreement()
        return
    items = build_sample()
    print(f"Sampled {len(items)} items -> {SAMPLE_PATH}")
    if args.sample_only:
        return
    srv = HTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Open http://127.0.0.1:{args.port}/ in your browser to label 30 answers (Ctrl+C to stop).")
    srv.serve_forever()


if __name__ == "__main__":
    main()
