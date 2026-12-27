import hashlib, hmac, os, secrets, json, sqlite3, time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode
from dotenv import load_dotenv
from fastapi import FastAPI, Request, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from twilio.request_validator import RequestValidator
from twilio.twiml.messaging_response import MessagingResponse
from bot import reply, now

base = Path(__file__).resolve().parent
load_dotenv(base / ".env")
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
db = os.getenv("DATABASE_PATH", "orders.sqlite3")
with closing(sqlite3.connect(db)) as c:
    c.executescript("""CREATE TABLE IF NOT EXISTS chats(sid TEXT PRIMARY KEY, data TEXT, stamp INT);
 CREATE TABLE IF NOT EXISTS inbox(code TEXT PRIMARY KEY, data TEXT, stamp INT);
 CREATE TABLE IF NOT EXISTS seen(mid TEXT PRIMARY KEY, answer TEXT, stamp INT);""")


def handle(sid, msg, mid=None):
    stamp = int(time.time())
    with closing(sqlite3.connect(db, timeout=6)) as c, c:
        c.execute("BEGIN IMMEDIATE")
        for table in ["chats", "inbox", "seen"]:
            c.execute(f"DELETE FROM {table} WHERE stamp<?", (stamp - 259200,))
        if mid:
            row = c.execute("SELECT answer FROM seen WHERE mid=?", (mid,)).fetchone()
            if row:
                return row[0]
        row = c.execute("SELECT data,stamp FROM chats WHERE sid=?", (sid,)).fetchone()
        d = json.loads(row[0]) if row else {}
        if row and stamp - row[1] > 1800:
            d = {k: v for k, v in d.items() if k == "last"}
        answer = reply(d, msg[:600], now())
        event = d.pop("event", None)
        if topic := d.pop("ticket", None):
            event = dict(
                id=secrets.token_hex(4),
                kind=topic,
                check=d.get("reason", []),
                cart=d.get("cart", {}),
                summary="Проверка состава / связь с оператором",
            )
            answer += " #" + event["id"]
        if event:
            c.execute(
                "INSERT INTO inbox VALUES (?,?,?)",
                (event["id"], json.dumps(event, ensure_ascii=False), stamp),
            )
        c.execute(
            "INSERT OR REPLACE INTO chats VALUES (?,?,?)", (sid, json.dumps(d), stamp)
        )
        if mid:
            c.execute("INSERT INTO seen VALUES (?,?,?)", (mid, answer, stamp))
        return answer


@app.get("/")
def home():
    return FileResponse(base / "chat.html")


@app.get("/health")
def health():
    return {
        "ok": True,
        "twilio_configured": all(
            os.getenv(k)
            for k in (
                "TWILIO_AUTH_TOKEN",
                "WEBHOOK_URL",
                "SESSION_SECRET",
                "SANDBOX_NUMBER",
            )
        ),
    }


class Input(BaseModel):
    message: str = Field(min_length=1, max_length=600)


@app.post("/chat")
def web(b: Input, req: Request, res: Response):
    sid = req.cookies.get("mkbot", "")
    if len(sid) != 48 or not sid.isalnum():
        sid = secrets.token_hex(24)
    res.set_cookie(
        "mkbot", sid, httponly=True, samesite="strict", secure=req.url.scheme == "https"
    )
    return {"answer": handle("web:" + sid, b.message)}


@app.post("/whatsapp")
async def whatsapp(req: Request):
    if not health()["twilio_configured"]:
        raise HTTPException(503, "Sandbox not configured")
    form = await req.form()
    if not RequestValidator(os.environ["TWILIO_AUTH_TOKEN"]).validate(
        os.environ["WEBHOOK_URL"], form, req.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(403)
    if (
        form.get("To") != "whatsapp:" + os.environ["SANDBOX_NUMBER"]
        or not str(form.get("From", "")).startswith("whatsapp:+")
        or not form.get("MessageSid")
    ):
        raise HTTPException(403)

    def digest(s):
        return hmac.new(
            os.environ["SESSION_SECRET"].encode(), s.encode(), hashlib.sha256
        ).hexdigest()

    result = MessagingResponse()
    if not form.get("Body"):
        answer = "Пришлите текст / Мәтін жіберіңіз."
    else:
        answer = handle(digest(form["From"]), form["Body"], digest(form["MessageSid"]))
    callback = os.environ["WEBHOOK_URL"].rstrip("/") + "/status"
    # Use the same URL for both Twilio callback conventions.
    result.message(answer, action=callback, status_callback=callback, method="POST")
    print("MK_WA reply_ready chars=%d" % len(answer), flush=True)
    return Response(str(result), media_type="application/xml")


@app.post("/whatsapp/status")
async def whatsapp_status(req: Request):
    """Log signed delivery events only. Never send another message from here."""
    if not health()["twilio_configured"]:
        raise HTTPException(503, "Sandbox not configured")
    form = await req.form()
    url = os.environ["WEBHOOK_URL"].rstrip("/") + "/status"
    if not RequestValidator(os.environ["TWILIO_AUTH_TOKEN"]).validate(
        url, form, req.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(403)
    status = form.get("MessageStatus") or form.get("SmsStatus")
    if status not in {
        "accepted", "queued", "sending", "sent", "delivered", "read",
        "failed", "undelivered", "canceled",
    }:
        status = "unknown"
    error = str(form.get("ErrorCode") or "")
    if not (error.isascii() and error.isdigit() and len(error) <= 8):
        error = "-"
    print(f"MK_WA delivery={status} error={error}", flush=True)
    return Response("<Response/>", media_type="application/xml")


# Meta Cloud API test number. Keep setup tokens out of Uvicorn query logs.
import logging
import re
import requests
from starlette.concurrency import run_in_threadpool

class MetaQueryFilter(logging.Filter):
    def filter(self, record):
        return "/meta?" not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(MetaQueryFilter())

@app.get("/meta")
def verify_meta(req: Request):
    params = req.query_params
    key = os.getenv("META_VERIFY_TOKEN", "")
    if not key or params.get("hub.mode") != "subscribe" or not hmac.compare_digest(
        params.get("hub.verify_token", "").encode(), key.encode()
    ):
        raise HTTPException(403)
    return Response(params.get("hub.challenge", ""), media_type="text/plain")


def send_meta(message, phone_id, version):
    sender, mid = message.get("from", ""), message.get("id", "")
    if not re.fullmatch(r"[0-9]{6,16}", sender) or not mid:
        return
    def digest(value):
        return hmac.new(os.environ["SESSION_SECRET"].encode(),
                        ("meta:"+value).encode(), hashlib.sha256).hexdigest()
    key = digest(mid)
    # Single service instance. Deduplicate completed deliveries and reuse cached replies.
    with closing(sqlite3.connect(db)) as c:
        if c.execute("SELECT 1 FROM seen WHERE mid=?", ("sent:"+key,)).fetchone():
            return
    text = message.get("text", {}).get("body", "")
    answer = handle(digest(sender),text,key) if text else "Пришлите текст / Мәтін жіберіңіз."
    try:
        r = requests.post(
            f"https://graph.facebook.com/{version}/{phone_id}/messages",
            headers={"Authorization":"Bearer "+os.environ["META_ACCESS_TOKEN"]},
            json={"messaging_product":"whatsapp","to":sender,"type":"text",
                  "text":{"body":answer}},timeout=8,allow_redirects=False)
    except requests.RequestException:
        print("MK_META network_error",flush=True)
        raise HTTPException(502)
    if not 200 <= r.status_code < 300:
        try:
            code = int(r.json()["error"]["code"])
        except (KeyError,ValueError,TypeError):
            code = 0
        print(f"MK_META http={r.status_code} error={code}",flush=True)
        if r.status_code == 429 or r.status_code >= 500:
            raise HTTPException(502)
        return
    with closing(sqlite3.connect(db)) as c,c:
        c.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)",("sent:"+key,"",int(time.time())))
    print("MK_META accepted",flush=True)


import threading
meta_lock = threading.Lock()

def process_meta(payload, phone_id, version):
    with meta_lock:
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                v = change.get("value", {})
                if change.get("field")!="messages" or str(v.get("metadata",{}).get("phone_number_id"))!=phone_id:
                    continue
                for event in v.get("statuses",[]):
                    status = event.get("status")
                    if status in ("sent","delivered","read","failed"):
                        code=(event.get("errors") or [{}])[0].get("code")
                        print(f"MK_META delivery={status} error={code if isinstance(code,int) else '-'}",flush=True)
                for message in v.get("messages",[]):
                    send_meta(message,phone_id,version)

@app.post("/meta")
async def meta(req: Request):
    phone_id=os.getenv("META_PHONE_NUMBER_ID","")
    version=os.getenv("META_GRAPH_VERSION","")
    if not (re.fullmatch(r"[0-9]+",phone_id) and re.fullmatch(r"v[0-9]+\.[0-9]+",version)
            and all(os.getenv(k) for k in ["META_APP_SECRET","META_ACCESS_TOKEN","SESSION_SECRET"])):
        raise HTTPException(503)
    raw=await req.body()
    expected="sha256="+hmac.new(os.environ["META_APP_SECRET"].encode(),raw,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(),req.headers.get("x-hub-signature-256","").encode()):
        raise HTTPException(403)
    payload=await req.json()
    if payload.get("object")=="whatsapp_business_account":
        await run_in_threadpool(process_meta,payload,phone_id,version)
    return {"ok":True}


# Vonage Messages API Sandbox only. No endpoint for arbitrary outbound messages.
class SandboxLogFilter(logging.Filter):
    def filter(self, record):
        return "/vonage/" not in record.getMessage()

logging.getLogger("uvicorn.access").addFilter(SandboxLogFilter())
sandbox_lock = threading.Lock()
sandbox_last = 0.0

def vonage_missing():
    keys = ("VONAGE_API_KEY", "VONAGE_API_SECRET", "VONAGE_WHATSAPP_FROM",
            "VONAGE_WEBHOOK_TOKEN", "SESSION_SECRET")
    missing = [key for key in keys if not os.getenv(key, "").strip()]
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", os.getenv("VONAGE_WEBHOOK_TOKEN", "")):
        missing.append("VONAGE_WEBHOOK_TOKEN")
    if not re.fullmatch(r"[1-9][0-9]{6,14}", os.getenv("VONAGE_WHATSAPP_FROM", "")):
        missing.append("VONAGE_WHATSAPP_FROM")
    return sorted(set(missing))

@app.get("/health/vonage")
def v_health():
    missing = vonage_missing()
    return {"configured": not missing, "missing_or_invalid": missing}

def v_send(data):
    global sandbox_last
    sender = str(data.get("from", ""))
    mid = data.get("message_uuid")
    source = os.environ["VONAGE_WHATSAPP_FROM"]
    if (data.get("channel") != "whatsapp" or str(data.get("to")) != source
            or sender == source or not re.fullmatch(r"[1-9][0-9]{6,14}", sender)
            or not isinstance(mid,str) or not 1 <= len(mid) <= 128):
        print("MK_VONAGE ignored_inbound", flush=True)
        return
    def digest(value):
        return hmac.new(os.environ["SESSION_SECRET"].encode(),
                        ("vonage:" + value).encode(), hashlib.sha256).hexdigest()
    key = digest(mid)
    with sandbox_lock:
        with closing(sqlite3.connect(db)) as conn:
            if conn.execute("SELECT 1 FROM seen WHERE mid=?", ("vs:"+key,)).fetchone():
                return
        text = data.get("text")
        if data.get("message_type") == "text" and isinstance(text,str) and text.strip():
            answer = handle(digest(sender),text,key)
        else:
            answer = "Пришлите текст / Мәтін жіберіңіз."
        delay = sandbox_last + 1.05 - time.monotonic()
        if delay > 0:
            time.sleep(delay)
        sandbox_last = time.monotonic()
        try:
            response = requests.post(
                "https://messages-sandbox.nexmo.com/v1/messages",
                auth=(os.environ["VONAGE_API_KEY"].strip(), os.environ["VONAGE_API_SECRET"].strip()),
                json={"from":source,"to":sender,"channel":"whatsapp",
                      "message_type":"text","text":answer},
                timeout=6, allow_redirects=False)
        except requests.RequestException:
            print("MK_VONAGE network_error", flush=True)
            raise HTTPException(502)
        print("MK_VONAGE outbound_http=%d" % response.status_code,flush=True)
        if response.status_code >= 500:
            raise HTTPException(502)
        if 200 <= response.status_code < 300:
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)",
                             ("vs:"+key,"",int(time.time())))

@app.post("/vonage/{token}/{event}")
def v_hook(token: str, event: str, data: dict):
    if vonage_missing():
        raise HTTPException(503)
    if not secrets.compare_digest(token.encode(), os.environ["VONAGE_WEBHOOK_TOKEN"].encode()):
        raise HTTPException(403)
    if event == "inbound":
        v_send(data)
    elif event == "status":
        status = data.get("status")
        if status in ("submitted","delivered","read","rejected","undeliverable","failed"):
            print("MK_VONAGE delivery="+status, flush=True)
    else:
        raise HTTPException(404)
    return {"ok":True}


if __name__ == "__main__":
    import sys

    if "queue" in sys.argv:
        with closing(sqlite3.connect(db)) as c:
            for record, stamp in c.execute(
                "SELECT data,stamp FROM inbox WHERE stamp>? ORDER BY stamp DESC LIMIT 30",
                (time.time() - 259200,),
            ):
                o = json.loads(record)
                print(
                    o["id"],
                    o["kind"],
                    o["summary"],
                    o.get("check", ""),
                    o.get("cart", ""),
                    sep="\n",
                )
                print("---")
    elif "link" in sys.argv:
        num = os.environ["SANDBOX_NUMBER"].lstrip("+")
        code = os.environ["JOIN_CODE"].removeprefix("join ")
        if num.isdigit() and code:
            print(
                "https://wa.me/"
                + num
                + "?"
                + urlencode({"text": "join " + code}).replace("+", "%20")
            )
    else:
        import uvicorn

        uvicorn.run(app, host="127.0.0.1", port=8000, access_log=False)

