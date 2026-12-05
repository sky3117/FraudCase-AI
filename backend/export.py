"""Printable HTML export of the investigation report (use the browser's Print -> Save as PDF)."""
import html

def esc(x):
    return html.escape(str(x if x is not None else ""))

def render_report_html(case, report, analysis, evidence, reviews):
    ev_rows = "".join(f"<tr><td>{esc(e['ref'])}</td><td>{esc(e['kind'])}</td><td>{esc(e['filename'])}</td></tr>" for e in report["evidence_index"])
    sents = {}
    for s in report["sentences"]:
        sents.setdefault(s["section"], []).append(s)
    body = ""
    for sec, items in sents.items():
        body += f"<h2>{esc(sec)}</h2><ul>" + "".join(f"<li>{esc(i['text'])} <span class='refs'>[{esc(', '.join(i['refs']))}]</span></li>" for i in items) + "</ul>"
    rules = "".join(f"<tr><td>{esc(t['rule_id'])}</td><td>{esc(t['name'])}</td><td>{esc(t['explanation'])}</td><td>{esc(', '.join(t['txn_ids']) or 'customer statement')}</td></tr>" for t in report["risk"]["triggered"])
    discs = "".join(
        f"<tr><td>{esc(d['id'])}</td><td>{esc(d['title'])}</td><td>{'<br>'.join(esc(v['source']) + ': ' + esc(v['value']) for v in d['values'])}</td><td>{esc(d.get('analyst_note') or 'Open')}</td></tr>"
        for d in analysis["discrepancies"] if d["type"] != "MISSING_INFO")
    chron = "".join(f"<tr><td>{esc((e['ts'] or 'no time stated').replace('T', ' '))}{' (approx.)' if e['precision'] == 'approx' else ''}</td><td>{esc(e['title'])}</td><td class='refs'>{esc(', '.join(e['refs']))}</td></tr>" for e in report.get("chronology", []))
    missing = "".join(f"<li>{esc(m['title'])}</li>" for m in report["missing_information"])
    acts = "".join(f"<li>{esc(a)}</li>" for a in report["suggested_actions"])
    decisions = "".join(f"<li>{esc(r['ts'].replace('T',' '))} - {esc(r['analyst'])}: <b>{esc(r['decision'])}</b> - {esc(r['note'])}</li>" for r in reviews) or "<li>No analyst decision recorded yet.</li>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Investigation report {esc(case['id'])}</title>
<style>body{{font:14px/1.55 Georgia,serif;color:#1b1b18;max-width:860px;margin:32px auto;padding:0 24px}}h1{{font-size:26px;margin-bottom:2px}}h2{{font-size:17px;border-bottom:1px solid #b5a16b;padding-bottom:3px;margin-top:26px}}
table{{border-collapse:collapse;width:100%;font-size:12.5px}}td,th{{border:1px solid #ccc;padding:5px 7px;vertical-align:top;text-align:left}}th{{background:#f3ecd6}}.refs{{color:#7a6a35;font:11.5px monospace}}
.box{{border:1px solid #b5a16b;background:#faf5e4;padding:10px 14px;font-size:12.5px}}.meta{{color:#555}}@media print{{body{{margin:0}}}}</style></head><body>
<h1>Investigation report - {esc(case['id'])}</h1>
<div class="meta">Customer: {esc(case['customer_name'])} · Status: {esc(report['status'])} · Generated {esc(report['generated_at'].replace('T',' '))} · Narrative: {esc(report['narrative_source'])}</div>
<p class="box">{esc(report['disclaimer'])}</p>
<h2>Risk indicators (advisory score {report['risk']['score']}/100 - {esc(report['risk']['band'])})</h2>
<table><tr><th>Rule</th><th>Name</th><th>Why it triggered</th><th>Supporting transactions</th></tr>{rules}</table>
{body}
<h2>Chronology</h2><table><tr><th>Time</th><th>Event</th><th>Source</th></tr>{chron}</table>
<h2>Unresolved discrepancies (values shown side by side, none selected)</h2>
<table><tr><th>ID</th><th>Issue</th><th>Conflicting values with source</th><th>Analyst note</th></tr>{discs or '<tr><td colspan=4>None detected</td></tr>'}</table>
<h2>Missing information</h2><ul>{missing or '<li>None identified</li>'}</ul>
<h2>Suggested analyst actions (advisory only)</h2><ul>{acts}</ul>
<h2>Analyst decision log</h2><ul>{decisions}</ul>
<h2>Evidence index</h2><table><tr><th>Ref</th><th>Type</th><th>File</th></tr>{ev_rows}</table>
<p class="meta">Source reference key: E# = uploaded evidence item; T:&lt;id&gt; = row in the bank transaction CSV.</p>
</body></html>"""
