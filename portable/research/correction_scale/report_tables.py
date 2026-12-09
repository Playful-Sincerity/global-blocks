"""Render the published results tables or verify them against the receipts."""
import argparse
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
PERCENTILES = ("p50", "p95", "p99")


def milliseconds(distribution):
    return " / ".join(f"{distribution[p] / 1_000_000:.3f}" for p in PERCENTILES)


def table(header, rows):
    alignment = (":---",) + ("---:",) * (len(header) - 1)
    return "\n".join("| " + " | ".join(row) + " |" for row in (header, alignment, *rows))


def render_tables(receipts):
    routing = json.loads((receipts / "summary.json").read_text())["distributions"]
    api = json.loads((receipts / "api-summary.json").read_text())["scales"]
    scales = sorted(api, key=int)
    sql_header = ("Sources and subscriptions", "Single edit, scan discovery",
                  "Single edit, indexed discovery", "Burst, scan discovery",
                  "Burst, indexed discovery")
    sql_rows = []
    for scale in scales:
        timings = [routing[f"{scale}/{arm}/{case}"]["discovery_ns"]
                   for case in ("single", "burst") for arm in ("full_scan", "source_index")]
        sql_rows.append((f"{int(scale):,}", *(milliseconds(timing) for timing in timings)))
    api_header = ("Fixture subscriptions", "Idle sessions (n)", "Hot recipients (n)",
                  "Idle poll", "Hot-source offer", "Hot-source acknowledgement")
    api_rows = []
    for scale in scales:
        idle = api[scale]["idle/quiet"]
        hot = api[scale]["hot/stale"]
        api_rows.append((f"{int(scale):,}", f"{idle['sessions']:,}", f"{hot['sessions']:,}",
                         milliseconds(idle["quantiles"]["pending_ns"]),
                         milliseconds(hot["quantiles"]["pending_ns"]),
                         milliseconds(hot["quantiles"]["ack_ns"])))
    stress = json.loads((receipts / "stress-summary.json").read_text())["distributions"]
    single_header = ("Live observations", "Quiet poll", "One changed source, offer",
                     "Acknowledgement")
    single_rows = []
    for scale in (1_000, 10_000, 100_000):
        metrics = [stress[f"single/{scale}/{field}"] for field in
                   ("idle_pending_ns", "offer_pending_ns", "ack_ns")]
        single_rows.append((f"{scale:,}", *(milliseconds(metric) for metric in metrics)))
    concurrent_metrics = (
        ("Publisher lock wait, isolated", "isolated/writer_lock_ns"),
        ("Publisher lock wait, eight pollers", "concurrent/writer_lock_ns"),
        ("Quiet poll, eight pollers", "concurrent/quiet_pending_ns"),
        ("Offer poll, eight pollers", "concurrent/offer_pending_ns"),
        ("Acknowledgement, eight pollers", "concurrent/ack_ns"),
    )
    concurrent_rows = [(label, f"{stress[key]['n']:,}", milliseconds(stress[key]))
                       for label, key in concurrent_metrics]
    return {"sqlite-routing": table(sql_header, sql_rows),
            "standalone-api": table(api_header, api_rows),
            "single-session": table(single_header, single_rows),
            "concurrent-api": table(("Measurement", "Observations (n)", "p50 / p95 / p99 (ms)"),
                                    concurrent_rows)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    readme = (HERE / "README.md").read_text()
    for name, expected in render_tables(HERE / "receipts").items():
        start = f"<!-- {name}:start -->"
        end = f"<!-- {name}:end -->"
        if args.check:
            found = re.findall(re.escape(start) + r"\n(.*?)\n" + re.escape(end), readme, re.S)
            if found != [expected]:
                parser.exit(1, f"README table {name} differs from the receipt summary\n")
        else:
            print(f"{start}\n{expected}\n{end}\n")
    if args.check:
        print("All README results tables match the receipt summaries.")


if __name__ == "__main__":
    main()
