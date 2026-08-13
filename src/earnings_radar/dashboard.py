from __future__ import annotations

import json
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .store import Store
from .presentation import build_result_view
from .presentation import format_result_alert
from .alerts import send_telegram
from .config import Settings


HTML = """<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>
<title>Earnings Radar India</title><style>
:root{--bg:#07101d;--panel:#0e1929;--panel2:#111f33;--line:#22344b;--text:#edf3fa;--muted:#8fa1b7;--blue:#3d9cff;--green:#36d37e;--amber:#f4b62f;--red:#ff665f}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px Inter,system-ui,sans-serif}.app{display:grid;grid-template-columns:220px 1fr;min-height:100vh}.sidebar{position:sticky;top:0;height:100vh;padding:24px 14px;border-right:1px solid var(--line);background:#081321}.brand{font-size:21px;font-weight:800;margin:0 10px 30px}.brand span{color:var(--amber)}.nav{display:grid;gap:7px}.nav button{background:transparent;color:var(--muted);text-align:left;border:0;padding:12px 14px;border-radius:9px;font-size:14px;cursor:pointer}.nav button:hover,.nav button.active{color:white;background:#102c4d}.footnote{position:absolute;bottom:20px;padding:12px;color:var(--muted);font-size:12px}.content{padding:24px;min-width:0}.top{display:flex;align-items:center;justify-content:space-between;gap:16px}.top h1{margin:0}.live{color:var(--green);font-size:12px;margin-left:10px}.search{width:min(430px,45vw)}input,select{border:1px solid var(--line);background:#091422;color:white;border-radius:8px;padding:10px 12px}.kpis{display:grid;grid-template-columns:repeat(4,minmax(150px,1fr));gap:14px;margin:22px 0}.kpi,.panel{background:linear-gradient(145deg,var(--panel),#0a1524);border:1px solid var(--line);border-radius:12px}.kpi{padding:18px}.kpi b{font-size:30px;display:block;margin-top:8px}.muted{color:var(--muted)}.workspace{display:grid;grid-template-columns:minmax(580px,1.65fr) minmax(330px,1fr);gap:14px}.panel{overflow:hidden}.panel-title{padding:15px 17px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:center}.filters{display:flex;gap:8px;flex-wrap:wrap}.table-wrap{overflow:auto;max-height:560px}table{width:100%;border-collapse:collapse;white-space:nowrap}th,td{text-align:left;padding:12px;border-bottom:1px solid #18283c}th{font-size:11px;text-transform:uppercase;color:var(--muted);position:sticky;top:0;background:#0b1727}tr.result{cursor:pointer}tr.result:hover,tr.result.selected{background:#122640}.pill{display:inline-block;border-radius:6px;padding:4px 7px;font-size:12px}.green{color:var(--green);background:#0e3226}.amber{color:var(--amber);background:#332710}.red{color:var(--red);background:#351a1e}.gray{color:#b3c0cf;background:#1d2a3b}.detail{padding:18px}.detail-head{display:flex;justify-content:space-between}.scorebox{display:grid;grid-template-columns:120px 1fr;gap:18px;align-items:center;margin:20px 0}.gauge{width:112px;height:112px;border-radius:50%;display:grid;place-items:center;background:conic-gradient(var(--amber) calc(var(--score)*1%),#26374b 0);position:relative}.gauge:after{content:'';position:absolute;inset:12px;background:var(--panel);border-radius:50%}.gauge strong{z-index:1;font-size:26px}.facts,.why{display:grid;grid-template-columns:repeat(2,1fr);gap:9px}.fact,.factor{padding:11px;border:1px solid var(--line);border-radius:8px;background:#091523}.fact b{display:block;margin-top:5px}.lists{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin:16px 0}.lists ul{padding-left:18px;margin:7px 0}.source{display:block;text-align:center;border:1px solid var(--blue);color:#69b8ff;padding:10px;border-radius:8px;text-decoration:none}.why-wrap{margin-top:14px;padding:17px}.why{grid-template-columns:repeat(3,1fr)}.factor b{font-size:17px}.view{display:none}.view.active{display:block}.validation-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}.empty{padding:30px;text-align:center;color:var(--muted)}.warning{border:1px solid #6c531d;background:#292111;color:#ffd36a;padding:12px;border-radius:8px;margin-top:14px}.diag{font-size:11px;color:var(--muted);margin-top:12px}.mobile-nav{display:none}@media(max-width:1000px){.app{grid-template-columns:1fr}.sidebar{display:none}.mobile-nav{display:flex;gap:7px;overflow:auto;margin-bottom:15px}.workspace{grid-template-columns:1fr}.kpis{grid-template-columns:repeat(2,1fr)}}@media(max-width:600px){.content{padding:14px}.top{align-items:flex-start;flex-direction:column}.search{width:100%}.kpis{grid-template-columns:1fr 1fr}.why{grid-template-columns:1fr}.validation-grid{grid-template-columns:1fr}.facts,.lists{grid-template-columns:1fr}}
</style></head><body><div class=app><aside class=sidebar><div class=brand>◉ Earnings Radar <span>India</span></div><div class=nav><button class=active data-view=live>▦ Overview</button><button data-view=live>◉ Live Results</button><button data-view=live>▣ Calendar</button><button data-view=live>▤ Backfill</button><button data-view=live>☆ Watchlist</button><button data-view=validation>◇ Validation</button><button data-view=settings>⚙ Settings</button></div><div class=footnote>AI-assisted insights from exchange filings.<br><br>Experimental — not investment advice.</div></aside><main class=content><div class=mobile-nav><button data-view=live>Live Results</button><button data-view=validation>Validation</button><button data-view=settings>Settings</button></div>
<section id=live class='view active'><div class=top><div><h1>Live Earnings <span class=live>● LIVE</span></h1><span id=updated class=muted>Loading…</span></div><input id=search class=search placeholder='Search companies or symbols…'></div><div id=kpis class=kpis></div><div class=workspace><div class=panel><div class=panel-title><b>All results</b><div class=filters><select id=confidence><option value=''>All confidence</option><option>high</option><option>medium</option><option>low</option><option value=pending>pending</option></select><select id=status><option value=''>All status</option><option value=result_confirmed>Confirmed</option><option value=manual_verification_required>Wait / verify</option></select></div></div><div class=table-wrap><table><thead><tr><th>Company</th><th>Announced</th><th>Quality</th><th>Confidence</th><th>Bias</th><th>Revenue YoY</th><th>Status</th></tr></thead><tbody id=rows></tbody></table></div></div><div id=detail class=panel></div></div><div id=why class='panel why-wrap'></div><div id=diagnostic class=diag></div></section>
<section id=validation class=view><div class=top><div><h1>Signal Validation</h1><span class=muted>Measured outcomes only—no simulated accuracy</span></div><button id=refreshValidation>Refresh</button></div><div id=validationContent></div></section>
<section id=settings class=view><h1>Settings & diagnostics</h1><div class=panel style='padding:20px'><p>This release keeps secrets and operational settings in <code>~/.earnings-radar/config.env</code>.</p><p id=settingsMeta class=muted></p><div class=warning>Changes to Telegram or feed settings require an agent restart.</div></div></section></main></div>
<script>
let results=[],meta={},selected=null;const $=id=>document.getElementById(id);const esc=v=>String(v??'').replace(/[&<>\"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;'}[c]));const score=f=>f.score??0;const tone=f=>f.actionable?(f.expected_bias.toLowerCase().includes('bear')?'red':'green'):'amber';const metric=(f,name)=>(f.metrics.find(m=>m.name===name)||{});const pct=v=>v===null||v===undefined?'—':`${Number(v)>=0?'+':''}${v}%`;const time=v=>{try{return new Date(v).toLocaleTimeString('en-IN',{hour:'2-digit',minute:'2-digit'})}catch{return v}};
function showView(name){document.querySelectorAll('.view').forEach(v=>v.classList.toggle('active',v.id===name));document.querySelectorAll('[data-view]').forEach(b=>b.classList.toggle('active',b.dataset.view===name));if(name==='validation')loadValidation()}document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>showView(b.dataset.view));
function displayResults(){let seen=new Set;return results.filter(f=>{let key=f.symbol+'|'+(f.reporting_period||f.exchange_timestamp.slice(0,10));if(seen.has(key))return false;seen.add(key);return true})}
function renderKpis(){let clean=displayResults(),today=new Date().toISOString().slice(0,10),daily=clean.filter(f=>f.exchange_timestamp.slice(0,10)===today);$('kpis').innerHTML=[['Detected today',daily.length],['Financial results confirmed',clean.filter(f=>f.status==='result_confirmed').length],['Manual verification',clean.filter(f=>f.status==='manual_verification_required').length],['High-confidence signals',clean.filter(f=>f.confidence==='high').length]].map(([n,v])=>`<div class=kpi><span class=muted>${n}</span><b>${v}</b></div>`).join('')}
function filtered(){let q=$('search').value.toLowerCase(),c=$('confidence').value,s=$('status').value;return displayResults().filter(f=>(!q||(f.symbol+' '+f.company_name).toLowerCase().includes(q))&&(!c||(f.confidence||'pending')===c)&&(!s||f.status===s))}
function renderRows(){let data=filtered();$('rows').innerHTML=data.map(f=>{let rev=metric(f,'revenue').yoy_percent??metric(f,'total_income').yoy_percent;return `<tr class='result ${selected===f.id?'selected':''}' data-id=${f.id}><td><b>${esc(f.symbol)}</b><br><span class=muted>${esc(f.company_name).slice(0,28)}</span></td><td>${time(f.exchange_timestamp)}</td><td><span class='pill ${tone(f)}'>${esc(f.quality_rating)}</span></td><td><span class='pill ${f.confidence==='high'?'green':f.confidence==='low'?'red':'amber'}'>${esc(f.confidence||'pending')}</span></td><td>${esc(f.expected_bias)}</td><td>${pct(rev)}</td><td><span class='pill ${f.actionable?'green':'amber'}'>${f.actionable?'ACTIONABLE':'WAIT / VERIFY'}</span></td></tr>`}).join('')||`<tr><td colspan=7 class=empty>No matching results.</td></tr>`;document.querySelectorAll('tr.result').forEach(r=>r.onclick=()=>{selected=Number(r.dataset.id);renderRows();renderDetail()})}
function renderDetail(){let f=results.find(x=>x.id===selected)||filtered()[0]||results[0];if(!f){$('detail').innerHTML='<div class=empty>No result selected.</div>';return}selected=f.id;let revenue=metric(f,'revenue').current?metric(f,'revenue'):metric(f,'total_income'),pat=metric(f,'pat'),pbt=metric(f,'pbt');$('detail').innerHTML=`<div class=detail><div class=detail-head><div><h2 style='margin:0'>${esc(f.symbol)}</h2><span class=muted>${esc(f.company_name)}</span></div><span class='pill ${tone(f)}'>${f.actionable?'ACTIONABLE':'WAIT / VERIFY'}</span></div><div class=scorebox><div class=gauge style='--score:${score(f)}'><strong>${score(f)}/100</strong></div><div><span class=muted>Confidence</span><h3>${esc((f.confidence||'pending').toUpperCase())}</h3><span class=muted>Model bias</span><h3>${esc(f.expected_bias)}</h3></div></div><div class=facts><div class=fact>Revenue YoY<b class=${Number(revenue.yoy_percent)>=0?'green':'red'}>${pct(revenue.yoy_percent)}</b></div><div class=fact>PBT QoQ<b class=${Number(pbt.qoq_percent)>=0?'green':'red'}>${pct(pbt.qoq_percent)}</b></div><div class=fact>PAT<b>${pat.current?esc(pat.current)+' '+esc(pat.unit):'Not extracted'}</b></div><div class=fact>Benchmark<b>${esc(f.benchmark)}</b></div></div><div class=lists><div><b class=green>Positives</b><ul>${f.positives.map(x=>`<li>${esc(x)}</li>`).join('')||'<li>None confirmed</li>'}</ul></div><div><b class=red>Risks</b><ul>${f.risks.map(x=>`<li>${esc(x)}</li>`).join('')||'<li>None recorded</li>'}</ul></div></div>${f.source_url?`<a class=source href='${esc(f.source_url)}' target=_blank rel=noopener>Open exchange filing ↗</a>`:''}</div>`;renderWhy(f)}
function renderWhy(f){let p=metric(f,'pat'),hasPat=!!p.current,hasRevenue=!!(metric(f,'revenue').current||metric(f,'total_income').current),validation=(p.validation||'missing').replaceAll('_',' '),patReason=hasPat?`${validation}; ${p.column_basis||'column basis unavailable'}`:'Row label or current-period column could not be mapped safely';$('why').innerHTML=`<h3 style='margin-top:0'>Why this rating?</h3><p class=muted>Transparent factors from the filing. The score is not a price prediction.</p><div class=why><div class=factor>Extraction confidence<b class=${f.confidence==='high'?'green':'amber'}>${esc(f.confidence||'pending')}</b></div><div class=factor>Revenue evidence<b class=${hasRevenue?'green':'red'}>${hasRevenue?'Available':'Missing'}</b></div><div class=factor>PAT evidence<b class=${hasPat&&p.validation!=='accounting_check_failed'?'green':'red'}>${hasPat?esc(validation):'Not verified'}</b><small class=muted>${esc(patReason)}</small></div></div>${p.source_label?`<div class=warning>PAT source row: ${esc(p.source_label)}</div>`:''}<div class=warning>${esc(f.reason)}</div>`}
async function load(){try{let [a,b]=await Promise.all([fetch('/api/results',{cache:'no-store'}),fetch('/api/meta',{cache:'no-store'})]);results=await a.json();meta=await b.json();$('updated').textContent='Last updated: '+new Date().toLocaleTimeString('en-IN')+' IST';$('diagnostic').textContent='Auto-refresh 30s · Database: '+meta.database;$('settingsMeta').textContent=`Database: ${meta.database} · ${meta.filings} stored filings`;renderKpis();renderRows();renderDetail()}catch(e){$('rows').innerHTML=`<tr><td colspan=7 class=empty>Dashboard could not read results: ${esc(e.message)}</td></tr>`}}
async function loadValidation(){try{let v=await fetch('/api/validation',{cache:'no-store'}).then(r=>r.json());let accuracy=v.direction_correct_percent===null?'Not enough data':v.direction_correct_percent+'%';$('validationContent').innerHTML=`<div class=kpis><div class=kpi><span class=muted>Signals tracked</span><b>${v.signals_tracked}</b></div><div class=kpi><span class=muted>Measured outcomes</span><b>${v.signals_measured}</b></div><div class=kpi><span class=muted>Direction correct</span><b>${accuracy}</b></div><div class=kpi><span class=muted>Minimum sample</span><b>${v.minimum_observations}</b></div></div><div class=panel><div class=panel-title><b>Recent validation outcomes</b></div>${v.outcomes.length?`<div class=table-wrap><table><thead><tr><th>Symbol</th><th>Bias</th><th>Confidence</th><th>Outcomes</th><th>Direction</th></tr></thead><tbody>${v.outcomes.map(o=>`<tr><td><b>${esc(o.symbol)}</b></td><td>${esc(o.bias)}</td><td>${esc(o.confidence)}</td><td>${esc(Object.entries(o.outcomes).map(([k,x])=>k+': '+x+'%').join(' · ')||'Pending')}</td><td>${o.direction_correct===true?'✓ Correct':o.direction_correct===false?'✕ Incorrect':'Pending'}</td></tr>`).join('')}</tbody></table></div>`:'<div class=empty>No paper outcomes recorded yet.</div>'}</div><div class=warning>Experimental signals need at least ${v.minimum_observations} measured observations before product-level conclusions.</div>`}catch(e){$('validationContent').innerHTML='<div class=empty>Validation data unavailable.</div>'}}
function flash(message,ok=true){let old=document.getElementById('telegram-toast');if(old)old.remove();let box=document.createElement('div');box.id='telegram-toast';box.textContent=message;box.style.cssText=`position:fixed;right:22px;bottom:22px;z-index:99;padding:13px 17px;border-radius:9px;color:white;background:${ok?'#176642':'#7b2626'};box-shadow:0 8px 30px #0008`;document.body.appendChild(box);setTimeout(()=>box.remove(),4500)}
async function postTelegram(path,payload,button){button.disabled=true;let original=button.textContent;button.textContent='Sending…';try{let response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)}),data=await response.json();if(!response.ok)throw Error(data.error||'Send failed');button.textContent='✓ Sent';flash(data.message||'Telegram update sent');setTimeout(()=>button.textContent=original,3000)}catch(e){button.textContent=original;flash(e.message,false)}finally{button.disabled=false}}
function ensureTelegramControls(){if(!meta.telegram_enabled){document.getElementById('send-summary')?.remove();document.getElementById('send-result')?.remove();return}let top=document.querySelector('#live .top');if(top&&!document.getElementById('send-summary')){let b=document.createElement('button');b.id='send-summary';b.textContent='Send daily summary';b.style.cssText='padding:10px 14px;border:1px solid #3d9cff;background:#1675c8;color:white;border-radius:8px;cursor:pointer';b.onclick=()=>{if(confirm('Send today’s compact earnings summary to Telegram?'))postTelegram('/api/telegram/summary',{},b)};top.appendChild(b)}let detail=document.querySelector('#detail .detail');if(detail&&!document.getElementById('send-result')){let b=document.createElement('button');b.id='send-result';b.textContent='Send selected result to Telegram';b.style.cssText='width:100%;margin-top:8px;padding:10px;border:1px solid #3d9cff;background:#1675c8;color:white;border-radius:8px;cursor:pointer';b.onclick=()=>{let f=results.find(x=>x.id===selected);if(f&&confirm(`Send ${f.symbol} earnings update to Telegram?\n\nConfidence: ${f.confidence||'pending'}\nStatus: ${f.actionable?'Actionable watch':'Wait / Verify'}`))postTelegram('/api/telegram/result',{filing_id:f.id},b)};detail.appendChild(b)}}
$('search').oninput=()=>{renderRows();renderDetail()};$('confidence').onchange=()=>{renderRows();renderDetail()};$('status').onchange=()=>{renderRows();renderDetail()};$('refreshValidation').onclick=loadValidation;load();setInterval(load,30000);setInterval(ensureTelegramControls,500);
</script></body></html>"""


def answer_question(store: Store, question: str) -> str:
    filings = store.list_filings()
    text = question.lower()
    if not filings:
        return "No earnings filings have been stored yet."
    if "latest" in text or "today" in text:
        top = filings[0]
        return f"Latest detected filing: {top['symbol']} — {top['title']} at {top['exchange_timestamp']}."
    if "verification" in text or "verify" in text:
        return "Low-confidence or provisional extractions must be verified before a directional alert. Use the extraction status and warnings stored for each filing."
    symbols = [f["symbol"] for f in filings if f["symbol"].lower() in text]
    if symbols:
        matching = next(f for f in filings if f["symbol"] == symbols[0])
        return f"{matching['symbol']}: {matching['title']} ({matching['status']}); {len(matching['attachments'])} attachments captured."
    return f"I have {len(filings)} stored result filing(s). Ask for the latest filing, a symbol, or verification status."


def make_handler(store: Store, settings: Settings | None = None):
    sent_at: dict[str, float] = {}

    def telegram_ready() -> bool:
        return bool(settings and settings.telegram_enabled and settings.telegram_token and settings.telegram_chat_id)

    def result_view(filing_id: int):
        filing = store.get_filing(filing_id)
        return build_result_view(filing, store.latest_extraction_for_filing(filing_id)) if filing else None

    class Handler(BaseHTTPRequestHandler):
        def _send(self, payload: bytes, content_type: str, status: int = 200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send(HTML.encode(), "text/html; charset=utf-8")
            elif parsed.path == "/health":
                self._send(b'{"status":"ok"}', "application/json")
            elif parsed.path == "/api/filings":
                self._send(json.dumps(store.list_filings(), ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/results":
                results = [build_result_view(filing, store.latest_extraction_for_filing(filing["id"])) for filing in store.list_filings()]
                self._send(json.dumps(results, ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/meta":
                filings = store.list_filings()
                payload = {
                    "database": str(store.path),
                    "filings": len(filings),
                    "confirmed": sum(item["status"] == "result_confirmed" for item in filings),
                    "needs_verification": sum(item["status"] == "manual_verification_required" for item in filings),
                    "telegram_enabled": telegram_ready(),
                }
                self._send(json.dumps(payload, ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/analyses":
                self._send(json.dumps(store.list_analyses(), ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/validation":
                self._send(json.dumps(store.validation_summary(), ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/chat":
                question = parse_qs(parsed.query).get("q", [""])[0]
                self._send(json.dumps({"answer": answer_question(store, question)}, ensure_ascii=False).encode(), "application/json")
            else:
                self._send(b'{"error":"not found"}', "application/json", 404)

        def do_POST(self):
            if self.client_address[0] not in {"127.0.0.1", "::1"}:
                self._send(b'{"error":"local requests only"}', "application/json", 403)
                return
            if not telegram_ready():
                self._send(b'{"error":"Telegram credentials are not configured"}', "application/json", 503)
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length < 2 or length > 4096:
                self._send(b'{"error":"invalid request"}', "application/json", 400)
                return
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                now = time.monotonic()
                if self.path == "/api/telegram/result":
                    filing_id = int(body.get("filing_id"))
                    key = f"result:{filing_id}"
                    if now - sent_at.get(key, 0) < 60:
                        raise RuntimeError("This result was sent less than 60 seconds ago")
                    view = result_view(filing_id)
                    if view is None:
                        self._send(b'{"error":"filing not found"}', "application/json", 404)
                        return
                    message = "MANUALLY SENT FROM DASHBOARD\n" + format_result_alert(view)
                elif self.path == "/api/telegram/summary":
                    key = f"summary:{date.today().isoformat()}"
                    if now - sent_at.get(key, 0) < 60:
                        raise RuntimeError("The summary was sent less than 60 seconds ago")
                    filings = store.list_filings(date.today())
                    views = [build_result_view(item, store.latest_extraction_for_filing(item["id"])) for item in filings]
                    top = sorted(views, key=lambda item: item.get("score") or 0, reverse=True)[:5]
                    message = "\n".join([
                        "MANUALLY SENT FROM DASHBOARD",
                        f"📊 DAILY EARNINGS SUMMARY — {date.today().isoformat()}",
                        f"Detected {len(views)} · Confirmed {sum(v['status'] == 'result_confirmed' for v in views)}",
                        f"High confidence {sum(v['confidence'] == 'high' for v in views)} · Manual verification {sum(v['status'] == 'manual_verification_required' for v in views)}",
                        *(f"{'🟢' if v['actionable'] else '🟡'} {v['symbol']}: {v['quality_rating']} · {v['expected_bias']}" for v in top),
                        "Dashboard: http://127.0.0.1:8000",
                    ])
                else:
                    self._send(b'{"error":"not found"}', "application/json", 404)
                    return
                send_telegram(settings.telegram_token, settings.telegram_chat_id, message)
                store.record_telegram_delivery("selected_result" if self.path.endswith("result") else "daily_summary", filing_id if self.path.endswith("result") else None)
                sent_at[key] = now
                self._send(json.dumps({"ok": True, "message": "Telegram update sent"}).encode(), "application/json")
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self._send(json.dumps({"error": str(exc)}).encode(), "application/json", 400)
            except Exception as exc:
                self._send(json.dumps({"error": str(exc)}).encode(), "application/json", 429 if "60 seconds" in str(exc) else 502)

        def log_message(self, format, *args):
            return
    return Handler


def serve(store: Store, host: str = "127.0.0.1", port: int = 8000, settings: Settings | None = None):
    server = ThreadingHTTPServer((host, port), make_handler(store, settings or Settings.from_environment()))
    print(f"Dashboard: http://{host}:{port}")
    server.serve_forever()
