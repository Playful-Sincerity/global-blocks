"""Generate the mounted latency figure from the two retained raw JSON runs."""
import json
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).parent
EXPERIMENTS = (
    ("mounted-linux.json", "ordinary", "Ordinary files", "#42675a", "o"),
    ("mounted-linux.json", "blocks", "Blocks · original reader", "#964849", "s"),
    ("reused-linux.json", "blocks", "Blocks · experimental reader", "#315b86", "^"),
)


def main():
    fig, axes = plt.subplots(1, 3, figsize=(10.5, 4.25), sharey=True)
    for ax, size in zip(axes, [32, 256, 1024]):
        for file, arm, label, color, marker in EXPERIMENTS:
            rows = json.loads((ROOT / file).read_text())["rows"]
            series = []
            for index, n in enumerate((1, 16, size)):
                ms = [(r["publish_ns"] + r["open_read_ns"])/1e6 for r in rows
                      if (r["arm"], r["files"], r["opened"]) == (arm, size, n)]
                ax.vlines(index, min(ms), max(ms), color=color, alpha=0.55)
                series.append(median(ms))
            ax.plot(range(3), series, color=color, marker=marker, label=label, linewidth=2)
        ax.set_yscale("log")
        ax.set_xticks(range(3), ["1", "16", f"All {size}"])
        ax.set_title(f"{size:,} documents", loc="left", fontsize=11)
        ax.grid(axis="y", which="major", alpha=0.2)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("Publish + read time (ms, log scale)")
    fig.suptitle("How many documents get reopened after a source changes?",
                 x=0.085, ha="left", fontsize=16)
    fig.supxlabel("Documents opened after each revision", y=0.11, fontsize=10)
    fig.legend(*axes[0].get_legend_handles_labels(), loc="lower center", ncol=3, frameon=False)
    fig.subplots_adjust(left=0.085, right=0.98, top=0.82, bottom=0.24, wspace=0.16)
    fig.savefig(ROOT / "mounted-latency.png", dpi=170)


if __name__ == "__main__":
    main()
