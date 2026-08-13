from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .store import Store
from .presentation import build_result_view


HTML = """<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>
<title>Earnings Radar India</title><style>
body{font:15px system-ui;margin:0;background:#0b1020;color:#e7ebf3}header{padding:24px;background:#141c33}main{max-width:1180px;margin:auto;padding:24px}
.toolbar,.stats{display:flex;gap:10px;flex-wrap:wrap;margin:14px 0}.stat,.card{background:#151e35;border:1px solid #263451;border-radius:14px;padding:16px}.stat{min-width:130px}.card{margin:12px 0;border-left:5px solid #52617e}.green{border-left-color:#38c983}.yellow{border-left-color:#f5bf42}.red{border-left-color:#f06464}.muted{color:#9aa8c2}.badge{padding:4px 8px;border-radius:99px;background:#263451}.score{font-size:20px;margin:10px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}.metric{background:#0d1427;padding:10px;border-radius:8px}.pos{color:#63d39b}.risk{color:#ff9b91}input,select{padding:11px;border-radius:8px;border:1px solid #47577a;background:#0b1020;color:white}input{min-width:260px}button{padding:11px;background:#49a078;color:white;border:0;border-radius:8px}.error{background:#4a2027;padding:14px;border-radius:10px}
</style></head><body><header><h1>Earnings Radar India</h1><span class='muted'>NSE/BSE result detection and verified financial extraction</span></header>
<main><div class=stats id=stats></div><div class=toolbar><input id=search placeholder='Search symbol or company' oninput='render()'><select id=confidence onchange='render()'><option value=''>All confidence</option><option>high</option><option>medium</option><option>low</option><option value='pending'>pending</option></select><select id=status onchange='render()'><option value=''>All status</option><option>result_confirmed</option><option>manual_verification_required</option><option>processing</option></select><button onclick='load()'>Refresh</button></div><div id=diagnostic class=muted></div><section id='filings'></section><div class='card'><h3>Ask the radar</h3><input id='q' placeholder='Which results need verification?'><button onclick='ask()'>Ask</button><pre id='answer'></pre></div></main>
<script>let data=[];function esc(v){return String(v??'').replace(/[&<>\"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;'}[c]))}function metric(m){return `<div class=metric><b>${esc(m.name).toUpperCase()}</b><div>${esc(m.current)} ${esc(m.unit)}</div><small class=muted>${m.yoy_percent!==null?'YoY '+esc(m.yoy_percent)+'%':''} ${m.qoq_percent!==null?'QoQ '+esc(m.qoq_percent)+'%':''}</small></div>`}function colour(f){if(f.actionable)return f.expected_bias.toLowerCase().includes('bear')?'red':'green';return 'yellow'}function render(){let term=search.value.toLowerCase(),c=confidence.value,s=status.value;let x=data.filter(f=>(!term||(f.symbol+' '+f.company_name).toLowerCase().includes(term))&&(!c||(f.confidence||'pending')===c)&&(!s||f.status===s));filings.innerHTML=x.map(f=>`<div class='card ${colour(f)}'><div><b>${esc(f.symbol)}</b> <span class=badge>${esc(f.status)}</span></div><div class=muted>${esc(f.company_name)}</div><div class=score>${esc(f.quality_rating)} · ${esc(f.expected_bias)}</div><div class=grid>${f.metrics.map(metric).join('')}</div><div class=pos>${f.positives.map(v=>'✓ '+esc(v)).join('<br>')}</div><div class=risk>${f.risks.map(v=>'⚠ '+esc(v)).join('<br>')}</div><p class=muted>${esc(f.reason)}</p><small class=muted>${esc(f.exchange_timestamp)} · Confidence: ${esc(f.confidence||'pending')}</small></div>`).join('')||'<div class=card>No results match these filters.</div>'}async function load(){try{let [r,m]=await Promise.all([fetch('/api/results',{cache:'no-store'}),fetch('/api/meta',{cache:'no-store'})]);if(!r.ok||!m.ok)throw Error('Dashboard API unavailable');data=await r.json();let meta=await m.json();stats.innerHTML=`<div class=stat><b>${meta.filings}</b><div class=muted>Filings</div></div><div class=stat><b>${meta.confirmed}</b><div class=muted>Confirmed</div></div><div class=stat><b>${meta.needs_verification}</b><div class=muted>Need verification</div></div>`;diagnostic.textContent=`Auto-refresh: 30s · Database: ${meta.database}`;render()}catch(e){filings.innerHTML=`<div class=error>Dashboard could not read results: ${esc(e.message)}. Restart the agent and refresh.</div>`}}async function ask(){let q=document.querySelector('#q').value;document.querySelector('#answer').textContent=(await fetch('/api/chat?q='+encodeURIComponent(q)).then(r=>r.json())).answer}load();setInterval(load,30000)</script></body></html>"""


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


def make_handler(store: Store):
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
                }
                self._send(json.dumps(payload, ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/analyses":
                self._send(json.dumps(store.list_analyses(), ensure_ascii=False).encode(), "application/json")
            elif parsed.path == "/api/chat":
                question = parse_qs(parsed.query).get("q", [""])[0]
                self._send(json.dumps({"answer": answer_question(store, question)}, ensure_ascii=False).encode(), "application/json")
            else:
                self._send(b'{"error":"not found"}', "application/json", 404)

        def log_message(self, format, *args):
            return
    return Handler


def serve(store: Store, host: str = "127.0.0.1", port: int = 8000):
    server = ThreadingHTTPServer((host, port), make_handler(store))
    print(f"Dashboard: http://{host}:{port}")
    server.serve_forever()
