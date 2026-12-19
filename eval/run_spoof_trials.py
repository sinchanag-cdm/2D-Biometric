"""eval/run_spoof_trials.py - results of the liveness and spoof trials (Member 4).

Reads data/liveness_log.txt (written by run_liveness.bat, one line per attempt) and makes:
    eval/results/liveness_trials.csv     every labelled attempt
    eval/results/liveness_summary.md     tables for the report
    eval/results/liveness_trials.png     bar chart for the report

Terms used (ISO/IEC 30107-3, the standard for presentation-attack detection):
    BPCER = real attempts wrongly rejected / all real attempts      (lower is better)
    APCER = attack attempts wrongly accepted / all attack attempts  (lower is better)

Run from the repo root:   python -m eval.run_spoof_trials
(or double-click run_spoof_report.bat)
"""
import csv
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG = ROOT / "data" / "liveness_log.txt"
OUT = ROOT / "eval" / "results"

LINE = re.compile(
    r"^(?P<time>\S+ \S+)\s+(?P<label>real|photo|video|other)\s+"
    r"(?:(?P<pass>PASS)|FAIL (?P<reason>\S+))\s+(?P<actions>\S+)\s*(?P<detail>.*)$"
)
ATTACKS = ("photo", "video", "other")
LABEL_NAMES = {"real": "Real person", "photo": "Printed / phone photo",
               "video": "Replayed video", "other": "Other attack"}


def parse(path=LOG):
    """Return the labelled attempts. Old lines from before labels existed are skipped."""
    rows = []
    if not path.exists():
        return rows
    for line in path.read_text(encoding="utf-8").splitlines():
        m = LINE.match(line.strip())
        if not m:
            continue
        rows.append({
            "time": m["time"],
            "label": m["label"],
            "passed": m["pass"] is not None,
            "reason": "" if m["pass"] else m["reason"],
            "actions": m["actions"],
            "detail": m["detail"].strip(),
        })
    return rows


def summarise(rows):
    by_label = defaultdict(list)
    for r in rows:
        by_label[r["label"]].append(r)

    real = by_label.get("real", [])
    attacks = [r for r in rows if r["label"] in ATTACKS]
    real_rejected = sum(not r["passed"] for r in real)
    attacks_accepted = sum(r["passed"] for r in attacks)

    def pct(a, b):
        return f"{100 * a / b:.1f}%" if b else "n/a"

    lines = ["## Liveness trial results", ""]
    lines += ["| Attempt type | Attempts | Accepted | Rejected |",
              "|---|---|---|---|"]
    for label in ("real",) + ATTACKS:
        group = by_label.get(label, [])
        if group:
            acc = sum(r["passed"] for r in group)
            lines.append(f"| {LABEL_NAMES[label]} | {len(group)} | {acc} | {len(group) - acc} |")
    lines += ["",
              f"- **BPCER** (real person wrongly rejected): {real_rejected}/{len(real)} = "
              f"{pct(real_rejected, len(real))}",
              f"- **APCER** (attack wrongly accepted): {attacks_accepted}/{len(attacks)} = "
              f"{pct(attacks_accepted, len(attacks))}",
              ""]

    reasons = Counter(r["reason"] for r in rows if not r["passed"])
    if reasons:
        lines += ["### Why attempts were rejected", "", "| Reason | Real | Attack |", "|---|---|---|"]
        for reason, _ in reasons.most_common():
            nr = sum(1 for r in real if r["reason"] == reason)
            na = sum(1 for r in attacks if r["reason"] == reason)
            lines.append(f"| {reason} | {nr} | {na} |")
        lines.append("")

    action_stats = defaultdict(lambda: [0, 0])  # action -> [asked in real attempts, real attempts passed]
    for r in real:
        for a in r["actions"].split(","):
            action_stats[a][0] += 1
            action_stats[a][1] += r["passed"]
    if action_stats:
        lines += ["### Actions in real attempts", "", "| Action | Asked | In a passed attempt |", "|---|---|---|"]
        for a, (asked, ok) in sorted(action_stats.items()):
            lines.append(f"| {a} | {asked} | {ok} |")
        lines.append("")
    return "\n".join(lines)


def save_csv(rows, path):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["time", "label", "passed", "reason", "actions", "detail"])
        w.writeheader()
        w.writerows(rows)


def save_chart(rows, path):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [lab for lab in ("real",) + ATTACKS if any(r["label"] == lab for r in rows)]
    accepted = [sum(r["passed"] for r in rows if r["label"] == lab) for lab in labels]
    rejected = [sum(not r["passed"] for r in rows if r["label"] == lab) for lab in labels]
    names = [LABEL_NAMES[lab] for lab in labels]

    fig, ax = plt.subplots(figsize=(7, 4), dpi=150)
    x = range(len(labels))
    ax.bar([i - 0.2 for i in x], accepted, width=0.4, label="Accepted", color="#2a78c6")
    ax.bar([i + 0.2 for i in x], rejected, width=0.4, label="Rejected", color="#c6512a")
    for i, (a, r) in enumerate(zip(accepted, rejected)):
        ax.text(i - 0.2, a, str(a), ha="center", va="bottom", fontsize=9)
        ax.text(i + 0.2, r, str(r), ha="center", va="bottom", fontsize=9)
    ax.set_xticks(list(x))
    ax.set_xticklabels(names)
    ax.set_ylabel("Attempts")
    ax.set_title("Random-challenge liveness: real vs attack attempts")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(frameon=False)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main(log=LOG, out=OUT):
    rows = parse(log)
    if not rows:
        print(f"No labelled attempts found in {log}. Run run_liveness.bat first.")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    text = summarise(rows)
    (out / "liveness_summary.md").write_text(text + "\n", encoding="utf-8")
    save_csv(rows, out / "liveness_trials.csv")
    save_chart(rows, out / "liveness_trials.png")
    print(text)
    print(f"\nSaved to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
