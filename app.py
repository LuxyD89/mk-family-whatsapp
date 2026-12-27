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
