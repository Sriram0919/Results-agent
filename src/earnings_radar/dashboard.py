from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .store import Store
from .presentation import build_result_view


HTML = """<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>
<title>Earnings Radar India</title><style>
body{font:15px system-ui;margin:0;background:#0b1020;color:#e7ebf3}header{padding:24px;background:#141c33}
main{max-width:1100px;margin:auto;padding:24px}.card{background:#151e35;border:1px solid #263451;border-radius:14px;padding:16px;margin:12px 0}
.muted{color:#9aa8c2}.badge{padding:4px 8px;border-radius:99px;background:#263451}.score{font-size:20px;margin:10px 0}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px}.metric{background:#0d1427;padding:10px;border-radius:8px}.pos{color:#63d39b}.risk{color:#ff9b91}details{margin-top:12px}input{width:75%;padding:12px;border-radius:8px;border:1px solid #47577a;background:#0b1020;color:white}button{padding:12px;background:#49a078;color:white;border:0;border-radius:8px}
</style></head><body><header><h1>Earnings Radar India</h1><span class='muted'>NSE/BSE result detection and verified financial extraction</span></header>
<main><section id='filings'></section><div class='card'><h3>Ask the radar</h3><input id='q' placeholder='Which results need verification?'><button onclick='ask()'>Ask</button><pre id='answer'></pre></div></main>
<script>function metric(m){return `<div class=metric><b>${m.name.toUpperCase()}</b><div>${m.current} ${m.unit}</div><small class=muted>${m.yoy_percent!==null?'YoY '+m.yoy_percent+'%':''} ${m.qoq_percent!==null?'QoQ '+m.qoq_percent+'%':''}</small></div>`} async function load(){let x=await fetch('/api/results').then(r=>r.json());filings.innerHTML=x.map(f=>`<div class=card><div><b>${f.symbol}</b> <span class=badge>${f.status}</span></div><div class=score>${f.quality_rating} · ${f.expected_bias}</div><div class=grid>${f.metrics.map(metric).join('')}</div><div class=pos>${f.positives.map(v=>'✓ '+v).join('<br>')}</div><div class=risk>${f.risks.map(v=>'⚠ '+v).join('<br>')}</div><p class=muted>${f.reason}</p><small class=muted>${f.exchange_timestamp} · Confidence: ${f.confidence||'pending'}</small></div>`).join('')||'<div class=card>No filings stored yet.</div>'} async function ask(){let q=document.querySelector('#q').value;document.querySelector('#answer').textContent=(await fetch('/api/chat?q='+encodeURIComponent(q)).then(r=>r.json())).answer}load();setInterval(load,30000)</script></body></html>"""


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
