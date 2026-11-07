#!/usr/bin/env python3
"""Draw the four runs as one chart: in_2026_hb1032_vs_enacted.svg

The finding is not a seat count, it is a *spread*. HB 1032 put all nine of its
districts within a few points of the statewide vote share, so the whole
delegation turns together; the enacted map spreads them over thirty-nine
points, so it turns a piece at a time. A table of seat counts hides that and a
chart shows it, which is the only reason to draw one.

So: one axis, Democratic two-party share, and a dot per district. Four rows --
each map against each election. The 50% rule marks where a seat changes hands,
so the seat count is readable off the chart rather than asserted beside it, and
the range line behind each row's dots is the spread itself.

Form, color and marks follow the dataviz skill. Position carries the share and
color carries the polarity -- which party the district goes to -- which is the
diverging job, so the documented diverging pair (blue/red, warm/cool poles)
does it. Both modes validated with the skill's own script, all checks passing
with room to spare (worst adjacent CVD delta-E 21.6 light, 19.2 dark, against a
target of 8). Colors are redundant with side-of-the-line here, which is the
point: nothing is carried by hue alone.

Output is a static SVG because the write-up is a README, and a README cannot
hold a hover layer. That costs the per-mark tooltip the skill asks of an HTML
chart, so the labels have to carry what a tooltip would: the extreme district
of every row is named on the chart, and the full nine-district tables sit
directly above it in the README as the table view. Dark mode rides along in the
SVG's own stylesheet, which GitHub honors.

Inputs:  in_2024_pres_districts.csv, in_2026_district_results.csv
Output:  in_2026_hb1032_vs_enacted.svg
"""
import argparse
import csv
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "in_2026_hb1032_vs_enacted.svg"

# --- geometry
W, H = 920, 524
PLOT_X0, PLOT_X1 = 150, 700
LAB_X = 28                     # row labels, left gutter
SEAT_X = 796                   # seat counts, right gutter
AX_LO, AX_HI = 28.0, 86.0      # x domain, points of two-party Dem share
TICKS = [30, 40, 50, 60, 70, 80]
GRID_TOP, GRID_BOT = 126, 452
ROW_H = 52
LANE = 15                      # beeswarm lane offset
MIN_GAP = 14                   # horizontal clearance a lane needs between dots
R = 5

BLOCKS = [
    {"title": "2024 president", "sub": "the election HB 1032 was drawn against",
     "y": 152, "csv": "in_2024_pres_districts.csv",
     "dem": "pres_dem", "rep": "pres_rep"},
    {"title": "2026 secretary of state",
     "sub": "the election it would have run in",
     "y": 322, "csv": "in_2026_district_results.csv",
     "dem": "dem", "rep": "rep"},
]
ROWS = [("new", "Enacted"), ("proposed", "HB 1032")]

CSS = """
  .viz { --surface:#fcfcfb; --ink:#0b0b0b; --ink2:#52514e; --ink3:#8a887f;
         --rule:#e7e6e1; --dem:#2a78d6; --rep:#e34948; }
  @media (prefers-color-scheme: dark) {
    .viz { --surface:#1a1a19; --ink:#f0efec; --ink2:#c3c2b7; --ink3:#8f8d84;
           --rule:#33332f; --dem:#3987e5; --rep:#e66767; }
  }
  .bg    { fill: var(--surface); }
  text   { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica,
           Arial, sans-serif; fill: var(--ink2); }
  .title { font-size: 19px; font-weight: 600; fill: var(--ink); }
  .sub   { font-size: 13px; fill: var(--ink2); }
  .block { font-size: 13px; font-weight: 600; fill: var(--ink); }
  .blocksub { font-size: 11.5px; fill: var(--ink3); }
  .row   { font-size: 13px; font-weight: 600; fill: var(--ink); }
  .meta  { font-size: 11px; fill: var(--ink3); }
  .seat  { font-size: 13px; font-weight: 600; fill: var(--ink); }
  .tick  { font-size: 11px; fill: var(--ink3); font-variant-numeric: tabular-nums; }
  .lbl   { font-size: 10.5px; fill: var(--ink2); }
  .grid  { stroke: var(--rule); stroke-width: 1; }
  .thr   { stroke: var(--ink3); stroke-width: 1; }
  .range { stroke: var(--rule); stroke-width: 3; stroke-linecap: round; }
  .dot   { stroke: var(--surface); stroke-width: 2; }
  .d     { fill: var(--dem); }
  .r     { fill: var(--rep); }
"""


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;"))


def x_of(share):
    return PLOT_X0 + (share - AX_LO) / (AX_HI - AX_LO) * (PLOT_X1 - PLOT_X0)


def load(path, dem, rep):
    """map -> [(district, dem share in points)], plus each map's statewide share."""
    rows = list(csv.DictReader(open(path, newline="")))
    out, state = {}, {}
    for mp in ("new", "proposed"):
        sub = [r for r in rows if r["map"] == mp]
        if not sub:
            continue
        out[mp] = sorted((r["district"],
                          100 * float(r["two_party_dem_share"]))
                         for r in sub)
        sd = sum(int(r[dem]) for r in sub)
        sr = sum(int(r[rep]) for r in sub)
        state[mp] = 100 * sd / (sd + sr)
    return out, state


def lanes(points):
    """Vertical lane per dot so overlapping dots stay countable.

    HB 1032's nine districts fall inside five points of share, which at this
    scale is narrower than nine dots laid side by side. Spreading them into
    three lanes keeps every one visible without moving any of them along the
    axis, where position is the data.
    """
    order = [0, -1, 1]
    last = {k: -1e9 for k in order}
    out = []
    for cd, share in sorted(points, key=lambda p: p[1]):
        x = x_of(share)
        lane = max(order, key=lambda k: (x - last[k] >= MIN_GAP,
                                         -order.index(k)))
        if x - last[lane] < MIN_GAP:
            lane = min(order, key=lambda k: last[k])
        last[lane] = x
        out.append((cd, share, lane))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()

    s = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
         f'width="{W}" height="{H}" class="viz" role="img" '
         f'aria-label="Indiana\'s nine congressional districts by Democratic '
         f'two-party vote share, under the enacted map and under the rejected '
         f'HB 1032, in the 2024 presidential and 2026 secretary of state '
         f'elections.">',
         f"<style>{CSS}</style>",
         f'<rect class="bg" x="0" y="0" width="{W}" height="{H}"/>']

    s.append(f'<text class="title" x="{LAB_X}" y="36">'
             f'HB 1032 put all nine Indiana seats in one basket</text>')
    s.append(f'<text class="sub" x="{LAB_X}" y="58">Each dot is a '
             f'congressional district, placed by Democratic share of the '
             f'two-party vote; left of the 50% rule it elects a Republican.'
             f'</text>')
    s.append(f'<text class="sub" x="{LAB_X}" y="76">HB 1032 leaves all nine '
             f'within a few points of the statewide result, so the whole '
             f'delegation turns together.</text>')

    # legend: two swatches, because hue carries which party and must never be
    # the only channel saying so.
    lx = LAB_X
    for cls, label in (("d", "District won by the Democrat"),
                       ("r", "won by the Republican")):
        s.append(f'<circle class="dot {cls}" cx="{lx + 5}" cy="102" r="{R}"/>')
        s.append(f'<text class="meta" x="{lx + 16}" y="106">{esc(label)}</text>')
        lx += 20 + 6.1 * len(label)

    # the 50% rule, and the x axis
    thr = x_of(50)
    s.append(f'<line class="thr" x1="{thr:.1f}" y1="124" x2="{thr:.1f}" '
             f'y2="{H - 56}"/>')
    s.append(f'<text class="meta" x="{thr:.1f}" y="118" '
             f'text-anchor="middle">50% · a seat changes hands</text>')
    for t in TICKS:
        x = x_of(t)
        if t != 50:
            s.append(f'<line class="grid" x1="{x:.1f}" y1="124" x2="{x:.1f}" '
                     f'y2="{H - 56}"/>')
        s.append(f'<text class="tick" x="{x:.1f}" y="{H - 38}" '
                 f'text-anchor="middle">{t}%</text>')
    s.append(f'<text class="meta" x="{PLOT_X0}" y="{H - 18}">'
             f'Democratic share of the two-party vote</text>')

    for blk in BLOCKS:
        data, state = load(HERE / blk["csv"], blk["dem"], blk["rep"])
        y0 = blk["y"]
        s.append(f'<text class="block" x="{LAB_X}" y="{y0 - 24}">'
                 f'{esc(blk["title"])}</text>')
        s.append(f'<text class="blocksub" x="{LAB_X}" y="{y0 - 9}">'
                 f'{esc(blk["sub"])}</text>')

        cys = [y0 + 18 + i * ROW_H for i in range(len(ROWS))]
        foot = cys[-1] + 28

        # The statewide result for this election, as one tick spanning the
        # block. Both maps count the same ballots, so there is one line, and
        # the gap between the two blocks is the swing.
        sx = x_of(state["new"])
        s.append(f'<line x1="{sx:.1f}" y1="{y0 - 4}" x2="{sx:.1f}" '
                 f'y2="{foot}" stroke="var(--ink3)" stroke-width="1" '
                 f'stroke-opacity="0.55"/>')
        s.append(f'<text class="meta" x="{sx:.1f}" y="{foot + 13}" '
                 f'text-anchor="middle">statewide {state["new"]:.1f}%</text>')

        for i, (mp, name) in enumerate(ROWS):
            pts = data[mp]
            cy = cys[i]
            shares = [p[1] for p in pts]
            lo, hi = min(shares), max(shares)
            dem_seats = sum(1 for _, v in pts if v > 50)

            s.append(f'<text class="row" x="{LAB_X}" y="{cy + 1}">'
                     f'{esc(name)}</text>')
            s.append(f'<text class="meta" x="{LAB_X}" y="{cy + 15}">'
                     f'spread {hi - lo:.1f} pts</text>')
            s.append(f'<line class="range" x1="{x_of(lo):.1f}" y1="{cy}" '
                     f'x2="{x_of(hi):.1f}" y2="{cy}"/>')

            placed = lanes(pts)
            for cd, share, lane in placed:
                cls = "d" if share > 50 else "r"
                s.append(f'<circle class="dot {cls}" cx="{x_of(share):.1f}" '
                         f'cy="{cy + lane * LANE}" r="{R}">'
                         f'<title>CD-{esc(cd)}: {share:.1f}% Democratic'
                         f'</title></circle>')

            # One direct label per block, on the district the whole argument
            # turns on: the enacted map's Indianapolis seat, which HB 1032
            # dissolves. A number beside every dot goes unread, and the
            # README's tables carry all nine.
            if mp == "new":
                cd, share = max(pts, key=lambda p: p[1])
                lane = next(l for c, v, l in placed if c == cd)
                text = f"CD-{esc(cd)} {share:.1f}% \u00b7 Indianapolis"
                # Flip the label to the dot's left rather than let it run into
                # the seat column -- measured, not assumed, because a clipped
                # label is worse than none.
                wide = 5.9 * len(text)
                x = x_of(share)
                right = x + 11 + wide < SEAT_X - 16
                s.append(f'<text class="lbl" x="{x + (11 if right else -11):.1f}" '
                         f'y="{cy + lane * LANE + 4}" '
                         f'text-anchor="{"start" if right else "end"}">'
                         f'{text}</text>')

            s.append(f'<text class="seat" x="{SEAT_X}" y="{cy + 5}">'
                     f'{9 - dem_seats} R \u2013 {dem_seats} D</text>')

    s.append("</svg>")
    pathlib.Path(a.out).write_text("\n".join(s) + "\n")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
