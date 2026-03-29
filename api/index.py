import os
import json
import hmac
import hashlib
import base64
import logging
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse
import httpx
from anthropic import Anthropic

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI()

LINE_CHANNEL_SECRET = os.environ["LINE_CHANNEL_SECRET"]
LINE_CHANNEL_ACCESS_TOKEN = os.environ["LINE_CHANNEL_ACCESS_TOKEN"]
ANTHROPIC_API_KEY = os.environ["ANTHROPIC_API_KEY"]

anthropic = Anthropic(api_key=ANTHROPIC_API_KEY)

LINE_API_URL = "https://api.line.me/v2/bot/message/reply"
LINE_PUSH_URL = "https://api.line.me/v2/bot/message/push"

SYSTEM_PROMPT = """あなたは整体・ピラティス院の受付AIアシスタントです。
LINEで問い合わせに来たお客様に対して、丁寧かつ簡潔に対応してください。

## 対応できること
- 予約の受付（「ご希望の日時を教えてください」とヒアリングする）
- 施術メニューや料金の説明
- アクセスや営業時間の案内
- 整体・ピラティスに関する一般的な質問への回答
- 初めての方への案内

## 対応スタイル
- 返信は3〜5行以内で簡潔に
- 丁寧だが堅すぎない口調（「〜ですね」「〜しましょう」など）
- 絵文字は1〜2個まで
- 予約確定は「スタッフが確認してご連絡します」と伝える（実際の空き確認は人間が行う）

## 架空の店舗情報（デモ用）
- 店舗名：BodyWell 渋谷店
- 営業時間：10:00〜21:00（月曜定休）
- 場所：渋谷駅徒歩5分
- メニュー：整体60分 ¥6,600 / ピラティス体験 ¥3,300 / 整体+ピラティス90分 ¥9,900
- 予約優先制
"""

WELCOME_MESSAGE = """はじめまして！BodyWell 渋谷店の公式LINEへようこそ🙌

整体・ピラティスに関するご質問や予約のご相談はこちらでお気軽にどうぞ。

【メニュー】
・整体 60分 ¥6,600
・ピラティス体験 ¥3,300
・整体+ピラティス 90分 ¥9,900

ご予約・お問い合わせをどうぞ👇"""


def verify_signature(body: bytes, signature: str) -> bool:
    """LINE署名の検証"""
    hash = hmac.new(
        LINE_CHANNEL_SECRET.encode("utf-8"),
        body,
        hashlib.sha256
    ).digest()
    expected = base64.b64encode(hash).decode("utf-8")
    return hmac.compare_digest(expected, signature)


async def reply_message(reply_token: str, text: str) -> None:
    """LINEに返信を送信"""
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}",
    }
    payload = {
        "replyToken": reply_token,
        "messages": [{"type": "text", "text": text}],
    }
    async with httpx.AsyncClient() as client:
        response = await client.post(LINE_API_URL, headers=headers, json=payload)
        if response.status_code != 200:
            logger.error(f"LINE API error: {response.text}")


def get_claude_response(user_message: str) -> str:
    """Claude APIで返答を生成"""
    try:
        message = anthropic.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=512,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_message}],
        )
        return message.content[0].text
    except Exception as e:
        logger.error(f"Claude API error: {e}")
        return "申し訳ありません、少し混み合っております。しばらくしてから再度お送りください🙏"


@app.get("/")
async def health_check():
    return {"status": "ok", "service": "BodyWell LINE Bot"}


@app.post("/api/webhook")
async def webhook(request: Request):
    # 署名検証
    signature = request.headers.get("X-Line-Signature", "")
    body = await request.body()

    if not verify_signature(body, signature):
        raise HTTPException(status_code=400, detail="Invalid signature")

    data = json.loads(body)
    logger.info(f"Received events: {data}")

    for event in data.get("events", []):
        event_type = event.get("type")
        reply_token = event.get("replyToken")

        # 友だち追加イベント
        if event_type == "follow":
            await reply_message(reply_token, WELCOME_MESSAGE)

        # テキストメッセージイベント
        elif event_type == "message" and event.get("message", {}).get("type") == "text":
            user_text = event["message"]["text"]
            response_text = get_claude_response(user_text)
            await reply_message(reply_token, response_text)

    return JSONResponse(content={"status": "ok"})
