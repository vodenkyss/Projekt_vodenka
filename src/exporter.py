# Autor: Martin Vodenka
# Školní projekt - Export rozpisů služeb (SPŠE Ječná)

import html
import os


def format_console(slots, solution, limit=5):
    lines = [f"Rozpis #{solution['num']} (skóre preferencí: {solution['score']}):"]
    by_day = {}
    for slot, team in zip(slots, solution["schedule"]):
        by_day.setdefault(slot["day"], {})[slot["shift"]] = ", ".join(team)

    for day, shifts in by_day.items():
        d_str = shifts.get("D", "-")
        n_str = shifts.get("N", "-")
        lines.append(f"  {day:<6} | Den: {d_str:<25} | Noc: {n_str}")
    return "\n".join(lines[: limit * 2 + 2] if limit else lines)


def export_html(data, slots, solutions, out_path="output/rozpis.html"):
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    best = sorted(solutions, key=lambda s: s["score"], reverse=True)[:10]

    rows_html = []
    for sol in best:
        by_day = {}
        for slot, team in zip(slots, sol["schedule"]):
            by_day.setdefault(slot["day"], {})[slot["shift"]] = ", ".join(team)

        trs = []
        for day in data["days"]:
            if day not in by_day:
                continue
            d_txt = html.escape(by_day[day].get("D", "-"))
            n_txt = html.escape(by_day[day].get("N", "-"))
            cls = "wknd" if day in data.get("weekend_days", []) else ""
            trs.append(f"<tr class='{cls}'><td>{html.escape(day)}</td><td>{d_txt}</td><td>{n_txt}</td></tr>")

        rows_html.append(
            f"<section><h3>Rozpis #{sol['num']} (skóre preferencí: {sol['score']})</h3>"
            f"<table><tr><th>Den</th><th>Denní služba (12 h)</th><th>Noční služba (12 h)</th></tr>"
            f"{''.join(trs)}</table></section>"
        )

    doc = f"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="utf-8">
<title>{html.escape(data.get("name", "Rozpis služeb"))}</title>
<style>
  body {{ font-family: Arial, sans-serif; max-width: 900px; margin: 24px auto; padding: 0 16px; color: #222; }}
  h1 {{ margin-bottom: 4px; }}
  .meta {{ color: #555; margin-bottom: 24px; }}
  table {{ border-collapse: collapse; width: 100%; margin-bottom: 24px; }}
  th, td {{ border: 1px solid #ccc; padding: 8px 10px; text-align: left; }}
  th {{ background: #f0f3f7; }}
  tr.wknd {{ background: #faf6e8; }}
</style>
</head>
<body>
  <h1>{html.escape(data.get("name", "Rozpis služeb"))}</h1>
  <div class="meta">Zobrazeno nejlepších {len(best)} z {len(solutions)} nalezených rozpisů (řazeno podle preferencí lékařů).</div>
  {''.join(rows_html) if rows_html else '<p>Nebyl nalezen žádný přípustný rozpis.</p>'}
</body>
</html>"""

    with open(out_path, "w", encoding="utf-8") as f:
        f.write(doc)
    return out_path