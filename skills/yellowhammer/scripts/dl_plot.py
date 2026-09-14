#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = ["matplotlib>=3.8", "numpy>=1.26"]
# ///
"""dl_plot -- plot columnar instrument data that dl.py downloaded.

Runs in its own uv environment on purpose. `datalab-api` pins numpy<2 (via
bokeh~=2.4, only to deserialize plot JSON), which would drag any analysis
environment backwards. Keeping fetch and analysis in separate environments that
communicate through files on disk sidesteps that entirely.

Takes LOCAL FILE PATHS only and never touches the network, so it is safe to
allowlist in an agent harness.

  dl_plot.py FILE... -o out.png [--label L ...] [--offset auto] [--normalise]

Writes a companion JSON manifest next to the PNG describing what was plotted,
so a test can assert on the result without comparing pixels.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")  # never try to open a window
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402


def read_columns(path: Path, x_col: int, y_col: int) -> tuple[np.ndarray, np.ndarray]:
    """Read a whitespace/comma-delimited text file, tolerating headers.

    Instrument exports vary wildly in preamble, so rather than guessing a
    format we skip any line that does not parse as numbers.
    """
    xs, ys, skipped = [], [], 0
    with path.open("r", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line[0] in "#!;%'\"":
                continue
            parts = line.replace(",", " ").split()
            need = max(x_col, y_col) + 1
            if len(parts) < need:
                skipped += 1
                continue
            try:
                xs.append(float(parts[x_col]))
                ys.append(float(parts[y_col]))
            except ValueError:
                skipped += 1
                continue
    if not xs:
        raise SystemExit(
            f"dl_plot: no numeric rows found in {path}.\n"
            f"  Checked columns {x_col} and {y_col}; {skipped} lines did not parse.\n"
            f"  Inspect the file and pass --x-col/--y-col, or if this is a binary\n"
            f"  instrument format (.xrdml, .brml, .rasx) it cannot be read here --\n"
            f"  use datalab's own parser via a block instead (see reference/blocks.md)."
        )
    return np.asarray(xs), np.asarray(ys)


def main() -> int:
    ap = argparse.ArgumentParser(prog="dl_plot", description=__doc__.split("\n\n")[0])
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("-o", "--out", required=True, type=Path)
    ap.add_argument("--label", action="append", help="series label; repeat per file")
    ap.add_argument("--x-col", type=int, default=0)
    ap.add_argument("--y-col", type=int, default=1)
    ap.add_argument("--title", default="")
    ap.add_argument("--xlabel", default="")
    ap.add_argument("--ylabel", default="")
    ap.add_argument("--xlim", nargs=2, type=float)
    ap.add_argument("--normalise", "--normalize", action="store_true", dest="normalise",
                    help="scale each series to max 1, for comparing shapes")
    ap.add_argument("--offset", default="0",
                    help="vertical offset between series; 'auto' staggers them")
    ap.add_argument("--no-manifest", action="store_true",
                    help="skip the companion .manifest.json")
    args = ap.parse_args()

    labels = args.label or []
    series, manifest = [], []
    for i, path in enumerate(args.files):
        if not path.is_file():
            raise SystemExit(f"dl_plot: no such file: {path}")
        x, y = read_columns(path, args.x_col, args.y_col)
        # Default label is the parent directory, which dl.py names after the
        # item_id -- so a stack of files is labelled by provenance for free.
        label = labels[i] if i < len(labels) else path.parent.name or path.stem
        series.append((label, x, y))
        manifest.append({
            "label": label, "file": str(path), "n_points": int(x.size),
            "x_range": [float(x.min()), float(x.max())],
            "y_range": [float(y.min()), float(y.max())],
        })

    # Normalise first, then compute the offset from what will actually be drawn.
    # Deriving the step from pre-normalisation spans and then applying a
    # different factor meant an explicit --offset was silently rescaled, and the
    # manifest recorded a value that was never used.
    drawn = []
    for label, x, y in series:
        vals = y / y.max() if (args.normalise and y.max()) else y
        drawn.append((label, x, vals))

    if args.offset == "auto":
        spans = [float(np.ptp(v)) for _, _, v in drawn]
        step = (max(spans) * 0.35) if spans else 0.0
    else:
        step = float(args.offset)

    fig, ax = plt.subplots(figsize=(9, 5.5), dpi=140)
    for i, (label, x, vals) in enumerate(drawn):
        ax.plot(x, vals + i * step, lw=0.8, label=label)
    ax.set_title(args.title or f"{len(series)} series")
    ax.set_xlabel(args.xlabel)
    ax.set_ylabel(args.ylabel + (" (offset)" if step else ""))
    if args.xlim:
        ax.set_xlim(*args.xlim)
    ax.legend(fontsize=8, frameon=False)
    fig.tight_layout()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out)

    print(f"{args.out}  ({len(series)} series)")
    if not args.no_manifest:
        meta_path = args.out.with_suffix(".manifest.json")
        meta_path.write_text(json.dumps({
            "output": str(args.out), "n_series": len(series),
            "labels": [s[0] for s in series], "series": manifest,
            "normalised": args.normalise, "offset_applied": step,
        }, indent=2))
        print(f"{meta_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
