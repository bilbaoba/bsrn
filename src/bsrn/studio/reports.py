"""Portable revision-pinned HTML and PDF reports; no network or data mutation."""
from html import escape
from io import BytesIO
import json
from xml.sax.saxutils import escape as xml_escape

import pandas as pd

from bsrn.review.session import iso, utc
from .quality import monthly_overview


def pct(n, d):
    return f'{100*n/d:.2f}%' if d else 'N/A'


def number(n):
    return f'{n:,}'


def report_data(session, events, source_meta=None):
    from . import __version__
    stats = monthly_overview(session, events)
    m = session.manifest
    active = session._active(events)
    return dict(station=m['station'], month=m['start'][:7], revision=len(events),
                dataset_id=m['dataset_id'], snapshot_sha256=m['snapshot_sha256'],
                source_sha256=(source_meta or {}).get('content_sha256'),
                source_file_sha256=(source_meta or {}).get('file_sha256'), studio_version=__version__, report_schema=1,
                source_name=(source_meta or {}).get('filename'), source_version=(source_meta or {}).get('source_version'),
                parent_version=(source_meta or {}).get('parent'),
                bsrn_version=m['bsrn_version'], qc_mode=m['qc_mode'], provenance=m['provenance'],
                review_status='All days reviewed' if stats['validated_days']==stats['total_days'] else 'Draft / review in progress',
                stats=stats, journal=[dict(e, active=active.get(e['revision'])) for e in events],
                outstanding=[q for q in session.queue(events=events) if q['priority']!='missing' and q['status']!='REVIEWED'])


def component_rows(r):
    return [[c['variable'].replace('bni','dni').upper(),pct(c['present'],c['expected']),pct(c['auto_retained'],c['expected']),pct(c['retained'],c['expected']),number(c['manual_rejected']),number(c['manual_accepted']),number(c['suspect'])] for c in r['stats']['components']]


def kpis(r):
    s=r['stats']
    return [('Source availability',pct(s['present'],s['expected'])),('Effective availability',pct(s['retained'],s['expected'])),('Reviewed days',f"{s['validated_days']}/{s['total_days']}"),('Outstanding automatic events',str(s['open_events'])),('Manual rejection cells',number(s['manual_rejected'])),('Source-missing cells',number(s['expected']-s['present']))]


def energy_rows(r):
    def display(v): return f'{v:.2f}' if v is not None else 'N/A'
    return [[d['day'],display(d.get('raw_ghi_wh_m2')),d.get('raw_ghi_minutes',0),display(d.get('auto_ghi_wh_m2')),d.get('auto_ghi_minutes',0),display(d.get('effective_ghi_wh_m2')),d.get('effective_ghi_minutes',0)] for d in r['stats']['daily']]


def interval(start, end):
    """Half-open journal interval shown with its last minute included (one minute: that minute)."""
    last=iso(utc(end)-pd.Timedelta(minutes=1))
    return start if last==start else start+' - '+last


def journal_rows(r):
    for e in r['journal']:
        sel=e.get('selection',{})
        scope=', '.join(sel.get('variables',[]))
        if 'points' in sel: scope+=f" / {len(sel['points'])} exact minutes"
        elif 'start' in sel: scope+=' / '+interval(sel['start'],sel['end'])
        elif 'target' in e: scope=f"revision {e['target']}"
        elif 'record' in e: scope='LR'+e['record']
        else: scope=e.get('day',e.get('event_id',''))
        yield [str(e['revision']),e['created_at'][:19]+'Z',e['operator'],e['action'], 'Control' if e['active'] is None else 'Active' if e['active'] else 'Undone',scope,' / '.join(filter(None,[e.get('reason'),e.get('comment')]))]


NOTE='Availability uses expected minute/component cells, including night-time. Manual decisions count currently effective manual labels, not cumulative actions. Observed irradiation is partial: no interpolation or extrapolation. This report is not BSRN certification.'


def html_report(r):
    def table(headers, rows):
        return '<table><thead><tr>'+''.join(f'<th>{escape(str(h))}</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{escape(str(v))}</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'
    s=r['stats']; bars=[]; width=720; height=140; step=width/len(s['daily'])
    for i,d in enumerate(s['daily']):
        x=i*step+2; raw=100*d['present']/d['expected']; eff=100*d['retained']/d['expected']
        bars.append(f'<rect x="{x:.2f}" y="{110-raw:.2f}" width="{step-4:.2f}" height="{raw:.2f}" fill="#cbdce8"/><rect x="{x:.2f}" y="{110-eff:.2f}" width="{(step-4)*.65:.2f}" height="{eff:.2f}" fill="#00878b"/><text x="{x+step/3:.2f}" y="126" font-size="9" text-anchor="middle">{i+1}</text>')
    title=escape(f"{r['station']} · {r['month']} · Revision {r['revision']}")
    provenance={k:v for k,v in r.items() if k not in ('stats','journal','outstanding')}
    body=f'''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>BSRN Quality Report — {title}</title><style>
    *{{box-sizing:border-box}}body{{font:14px system-ui,sans-serif;color:#213549;margin:0;background:#eef3f8}}main{{max-width:1000px;margin:24px auto;background:#fff;padding:32px}}header{{background:#192c40;color:#fff;padding:20px;margin:-32px -32px 24px}}h1{{font-size:26px;margin:4px 0}}h2{{font-size:19px;border-bottom:1px solid #d5e0e8;padding-bottom:8px;margin-top:28px}}.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:10px}}.kpi{{border:1px solid #d5e0e8;border-radius:6px;padding:12px}}.kpi strong{{display:block;font-size:23px;color:#00878b}}table{{border-collapse:collapse;width:100%;font-size:12px;table-layout:auto}}th,td{{border-bottom:1px solid #d5e0e8;padding:7px;text-align:left;overflow-wrap:anywhere;vertical-align:top}}th{{background:#eaf1f7}}svg{{width:100%;max-width:100%;height:auto}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:11px}}p{{line-height:1.55}}@media print{{body{{background:white}}main{{max-width:none;margin:0;padding:16px}}header{{margin:-16px -16px 16px}}tr{{break-inside:avoid}}thead{{display:table-header-group}}}}@media(max-width:600px){{main{{padding:14px;margin:0}}header{{margin:-14px -14px 14px}}.scroll{{overflow:auto}}}}
    </style><main><header><small>BASELINE SURFACE RADIATION NETWORK</small><h1>Monthly Quality Report</h1>{title} — {escape(r['review_status'])}</header><div class="kpis">'''
    body+=''.join(f'<div class="kpi">{escape(a)}<strong>{escape(b)}</strong></div>' for a,b in kpis(r))+'</div>'
    body+='<h2>Daily availability</h2><p>Light blue: source · teal: retained after automatic and manual QC. Scale 0–100%.</p><svg role="img" aria-label="Daily availability chart" viewBox="0 0 720 140">'+''.join(bars)+'</svg>'
    body+='<h2>Components</h2><div class="scroll">'+table(['Component','Source','Auto retained','Effective','Manual rejects','Manual accepts','Suspect'],component_rows(r))+'</div>'
    if any('raw_ghi_wh_m2' in d for d in s['daily']):
        body+='<h2>Observed daily GHI irradiation (Wh/m²)</h2><p>Partial observed energy only; coverage is shown in minutes.</p>'+table(['Day','Raw Wh/m²','Raw min','Auto Wh/m²','Auto min','Effective Wh/m²','Effective min'],energy_rows(r))
    body+='<h2>Automatic flags</h2>'+table(['Test','Failed minutes','Minutes with usable inputs'],[[f['flag'],f['failed_minutes'],f['usable_minutes']] for f in s['flags']])
    body+='<h2>Outstanding automatic events</h2>'+ (table(['Day','Start UTC','Minutes','Priority','Status','Flags'],[[q['day'],q['start'],q['minutes'],q['priority'],q['status'],', '.join(q['flags'])] for q in r['outstanding']]) if r['outstanding'] else '<p>None.</p>')
    body+='<h2>Audit journal</h2><div class="scroll">'+(table(['Revision','UTC','Operator','Action','State','Scope','Reason / note'],journal_rows(r)) if r['journal'] else '<p>No manual actions.</p>')+'</div>'
    body+='<h2>Provenance</h2><pre>'+escape(json.dumps(provenance,indent=2,sort_keys=True))+'</pre><p>'+escape(NOTE)+'</p></main></html>'
    return body.encode('utf-8')


def pdf_report(r):
    from reportlab.lib import colors
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.graphics.shapes import Drawing, Rect, String
    from reportlab.pdfgen.canvas import Canvas
    buff=BytesIO(); styles=getSampleStyleSheet(); navy=colors.HexColor('#192c40'); teal=colors.HexColor('#00878b')
    styles.add(ParagraphStyle(name='Cell', fontName='Helvetica', fontSize=8, leading=10, textColor=navy, splitLongWords=True))
    styles.add(ParagraphStyle(name='SmallBody', fontName='Helvetica', fontSize=9, leading=12, textColor=navy, splitLongWords=True))
    def p(value,style='SmallBody'):
        return Paragraph(xml_escape(str(value)).replace('\n','<br/>'),styles[style])
    def grid(headers, rows, widths):
        values=[[p(x,'Cell') for x in headers]]+[[p(x,'Cell') for x in row] for row in rows]
        t=Table(values,colWidths=widths,repeatRows=1,splitByRow=1,splitInRow=1)
        t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eaf1f7')),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.3,colors.HexColor('#d5e0e8')),('TOPPADDING',(0,0),(-1,-1),5),('BOTTOMPADDING',(0,0),(-1,-1),5)]))
        return t
    doc=SimpleDocTemplate(buff,pagesize=A4,leftMargin=40,rightMargin=40,topMargin=46,bottomMargin=40,title=f"BSRN Quality Report {r['station']} {r['month']} r{r['revision']}")
    w=doc.width; story=[p('BASELINE SURFACE RADIATION NETWORK'),p('Monthly Quality Report','Title'),p(f"{r['station']} | {r['month']} | revision {r['revision']} | {r['review_status']}"),Spacer(1,10),grid(['Indicator','Value'],kpis(r),[w*.7,w*.3]),p('Daily availability','Heading2'),p('Light blue = source; teal = retained; scale 0-100%.')]
    drawing=Drawing(w,125); step=w/len(r['stats']['daily'])
    for i,d in enumerate(r['stats']['daily']):
        x=i*step+1; raw=100*d['present']/d['expected']; eff=100*d['retained']/d['expected']; drawing.add(Rect(x,16,step-2,raw,fillColor=colors.HexColor('#cbdce8'),strokeColor=None)); drawing.add(Rect(x,16,(step-2)*.65,eff,fillColor=teal,strokeColor=None)); drawing.add(String(x+step/2,3,str(i+1),fontSize=7,textAnchor='middle',fillColor=navy))
    story.extend([drawing,p('Components','Heading2'),grid(['Component','Source','Auto retained','Effective','Manual rejects','Manual accepts','Suspect'],component_rows(r),[w/7]*7),p('Automatic flags','Heading2'),grid(['Test','Failed minutes','Usable input minutes'],[[f['flag'],f['failed_minutes'],f['usable_minutes']] for f in r['stats']['flags']],[w*.45,w*.25,w*.30]),p('Outstanding automatic events','Heading2')])
    if r['outstanding']: story.append(grid(['Start UTC','Minutes','Priority','Status','Flags'],[[q['start'],q['minutes'],q['priority'],q['status'],', '.join(q['flags'])] for q in r['outstanding']],[w*.25,w*.12,w*.13,w*.15,w*.35]))
    else: story.append(p('None.'))
    if any('raw_ghi_wh_m2' in d for d in r['stats']['daily']):
        story.extend([p('Observed daily GHI irradiation (Wh/m²)','Heading2'),p('Partial observed energy only; coverage is shown in minutes.'),grid(['UTC day','Raw Wh/m2','Raw min','Auto Wh/m2','Auto min','Effective Wh/m2','Effective min'],energy_rows(r),[w*.19]+[w*.135]*6)])
    story.append(p('Audit journal','Heading2'))
    if r['journal']:
        rows=[[a+' / '+b,c,d+' / '+e,f,g] for a,b,c,d,e,f,g in journal_rows(r)]
        story.append(grid(['Revision / UTC','Operator','Action / state','Scope','Reason / note'],rows,[w*.18,w*.13,w*.18,w*.25,w*.26]))
    else: story.append(p('No manual actions.'))
    story.append(p('Provenance','Heading2'))
    for k,v in r.items():
        if k not in ('stats','journal','outstanding'): story.append(p(f'{k}: {json.dumps(v,sort_keys=True,ensure_ascii=True)}'))
    story.append(p(NOTE))
    def footer(canvas,document):
        canvas.saveState();canvas.setFillColor(navy);canvas.setFont('Helvetica',8);canvas.drawString(40,22,f"BSRN Studio | {r['station']} {r['month']} | r{r['revision']}");canvas.drawRightString(A4[0]-40,22,str(document.page));canvas.restoreState()
    doc.build(story,onFirstPage=footer,onLaterPages=footer,canvasmaker=lambda *a,**kw: Canvas(*a,**dict(kw,invariant=1)))
    return buff.getvalue()
