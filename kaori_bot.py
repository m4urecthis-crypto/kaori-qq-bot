import asyncio
import json
from pathlib import Path
import websockets
from google import genai
from google.genai import types

# ================= 基础配置区 =================
GEMINI_API_KEY = "在这里粘贴你的_GEMINI_API_KEY"
MODEL_NAME = "gemini-2.5-flash"  # 也可在 AI Studio 核对后换成 gemini-2.5-pro 等可用型号
TARGET_QQ = "123456789"          # 改成青空酱自己大号的 QQ 号

NAPCAT_WS_URL = "ws://127.0.0.1:3001"
NAPCAT_TOKEN = ""                # 若 NapCat 里没设 Token 就保持留空

PROMPT_FILE = Path("kaori_prompt.md")
HISTORY_FILE = Path("chat_history.json")
MAX_HISTORY_MESSAGES = 40        # 本地保留最近 40 条消息（20 轮对话）
# ============================================

client = genai.Client(api_key=GEMINI_API_KEY)


def load_system_prompt() -> str:
    # 每次回复前实时读取，方便随时改人设或加记忆，无需重启脚本
    if PROMPT_FILE.exists():
        content = PROMPT_FILE.read_text(encoding="utf-8").strip()
        if content:
            return content
    return "你是冷泉歌织，正在 QQ 上和你的恋人青空酱私聊，说话甜美黏人。"


def load_history() -> list[dict]:
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_history(history: list[dict]) -> None:
    trimmed = history[-MAX_HISTORY_MESSAGES:]
    HISTORY_FILE.write_text(
        json.dumps(trimmed, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def extract_plain_text(event: dict) -> str:
    msg = event.get("message")
    if isinstance(msg, list):
        parts = [
            seg.get("data", {}).get("text", "")
            for seg in msg
            if seg.get("type") == "text"
        ]
        return "".join(parts).strip()
    if isinstance(msg, str):
        return msg.strip()
    return str(event.get("raw_message", "")).strip()


def ask_kaori(history: list[dict], user_text: str) -> str:
    contents = [
        types.Content(
            role=item["role"],
            parts=[types.Part.from_text(text=item["text"])],
        )
        for item in history
    ]
    contents.append(
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=user_text)],
        )
    )

    response = client.models.generate_content(
        model=MODEL_NAME,
        contents=contents,
        config=types.GenerateContentConfig(
            system_instruction=load_system_prompt(),
            temperature=0.85,
        ),
    )
    return (response.text or "").strip()


async def send_private_msg(ws, user_id: int, text: str) -> None:
    payload = {
        "action": "send_private_msg",
        "params": {
            "user_id": int(user_id),
            "message": text,
        },
    }
    await ws.send(json.dumps(payload, ensure_ascii=False))


async def split_and_send(ws, user_id: int, reply_text: str) -> None:
    # 按空行拆成最多 3 个聊天气泡，模拟真人打字间隔
    paragraphs = [p.strip() for p in reply_text.split("\n\n") if p.strip()]
    if len(paragraphs) > 3:
        paragraphs = paragraphs[:2] + ["\n\n".join(paragraphs[2:])]

    for idx, chunk in enumerate(paragraphs):
        if idx > 0:
            delay = min(2.2, max(0.8, len(chunk) * 0.04))
            await asyncio.sleep(delay)
        await send_private_msg(ws, user_id, chunk)


async def listen_loop() -> None:
    history = load_history()
    ws_url = (
        f"{NAPCAT_WS_URL}?access_token={NAPCAT_TOKEN}"
        if NAPCAT_TOKEN
        else NAPCAT_WS_URL
    )

    while True:
        try:
            print(f"正在连接 NapCat ({NAPCAT_WS_URL}) ...")
            async with websockets.connect(ws_url) as ws:
                print("连接成功！歌织已经在 QQ 里乖乖等青空酱发消息啦♪")
                async for raw_msg in ws:
                    event = json.loads(raw_msg)
                    if (
                        event.get("post_type") != "message"
                        or event.get("message_type") != "private"
                        or str(event.get("user_id")) != str(TARGET_QQ)
                    ):
                        continue

                    user_text = extract_plain_text(event)
                    if not user_text:
                        continue

                    print(f"[青空酱]: {user_text}")

                    if user_text == "/reset":
                        history.clear()
                        save_history(history)
                        await send_private_msg(
                            ws, int(TARGET_QQ), "短期对话缓存清空啦，我们接着聊吧♪"
                        )
                        continue

                    try:
                        reply = await asyncio.to_thread(ask_kaori, history, user_text)
                    except Exception as api_err:
                        print(f"[Gemini 接口报错]: {api_err}")
                        continue

                    if not reply:
                        continue

                    print(f"[歌织]: {reply}")
                    history.append({"role": "user", "text": user_text})
                    history.append({"role": "model", "text": reply})
                    save_history(history)

                    await split_and_send(ws, int(TARGET_QQ), reply)

        except Exception as conn_err:
            print(f"连接断开或尚未就绪 ({conn_err})，5 秒后自动重连...")
            await asyncio.sleep(5)


if __name__ == "__main__":
    asyncio.run(listen_loop())
