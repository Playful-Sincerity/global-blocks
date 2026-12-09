"""Plot matched Luna ticket measurements from the two unpacked receipt directories."""
import argparse
from itertools import accumulate
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipts", type=Path, help="Directory containing baseline/ and corrections/")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    groups = (("baseline", "Ordinary rereads", "#3b535f"),
              ("corrections", "Rereads + corrections", "#b6552c"))
    turns = {}
    for arm, _, _ in groups:
        with (args.receipts / arm / "turns.jsonl").open() as stream:
            turns[arm] = [json.loads(line) for line in stream]
    matched = min(map(len, turns.values()))
    if not matched:
        raise ValueError("At least one comparable completed ticket is required")
    numbers = list(range(1, matched + 1))
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.55))
    for arm, label, color in groups:
        rows = turns[arm][:matched]
        if [row["ticket"] for row in rows] != numbers:
            raise ValueError(f"Incomplete or out-of-order matched prefix in {arm}")
        exact = list(accumulate(row["score"]["exact"] for row in rows))
        uncached = list(accumulate(
            (row["usage"]["inputTokens"] - row["usage"]["cachedInputTokens"]) / 1000
            for row in rows
        ))
        for ax, series in zip(axes, (exact, uncached)):
            ax.plot(numbers, series, label=label, color=color, lw=2)
            ax.plot(matched, series[-1], marker="o", color=color, ms=4)
    for ax, title in zip(axes, ("Exact on-disk tickets", "Uncached input tokens (thousands)")):
        ax.set_title(title, loc="left", fontsize=12)
        ax.set_xlabel("Matched ticket number")
        ax.set_ylim(bottom=0)
        ax.grid(axis="y", alpha=0.2)
        ax.spines[["top","right"]].set_visible(False)
    fig.suptitle("Two Luna agents worked through the same dispatch queue",
                 x=0.08, ha="left", fontsize=16)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center",
               ncol=2, bbox_to_anchor=(0.5, 0.10), frameon=False)
    fig.text(0.08, 0.055, "One session per condition. Both could reread the current source. "
             "Totals shown for their shared prefix.", fontsize=9, color="#42484A")
    fig.subplots_adjust(left=0.08, right=0.975, top=0.80, bottom=0.30, wspace=0.23)
    fig.savefig(args.output, dpi=170)


if __name__ == "__main__":
    main()
