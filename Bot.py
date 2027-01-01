import base64
from dataclasses import dataclass
import json
import mimetypes
import os
from typing import Any, Dict, List, Optional
import urllib.error
import urllib.request
from google import genai
from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Tizim konfiguratsiyasi
TARIX_FAYL = "uzx_tarix.json"
FAKT_FAYL = "uzx_xotira.json"
SAQLA_FAYL = "uzx_natija.txt"
MODELLAR = [
    "gemini-2.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-2.0-flash",
]

ASOS = "Sen UzX AI'san. Faqat tabiiy o‘zbek tilida, aniq va foydali javob ber."

REJIMLAR = {
    "oddiy": "Rejim oddiy: aniq va mantiqli javob ber.",
    "qisqa": "Rejim qisqa: FAQAT 1 ta gap, 15 so‘zdan oshmasin.",
    "kod": "Rejim kod: faqat ishlaydigan kod (markdown blogda), izoh eng ko‘pi 2 ta.",
    "post": "Rejim post: faqat 3 blok: Hook:, Ssenariy:, Sarlavha:.",
    "tarjima": "Rejim tarjima: faqat tabiiy tarjima, izohsiz.",
}

USLUB = {
    "islom": "Uslub: tahliliy. Avval zaif nuqta yoki xatoni ko‘rsat, keyin yechim ber.",
    "selem": "Uslub: qisqa va tezkor. Ortiqcha so‘zsiz natija ber.",
}

KINOYA = (
    " Javobning oxirida 1 ta qisqa, kutilmagan burilish qo‘sh: kutilmagan fakt, yengil hazil yoki o‘ylantiradigan savol. Do‘stona bo‘l, foydalanuvchini kamsitma."
)

MAX_TOKENS = {
    "oddiy": 700,
    "qisqa": 80,
    "kod": 800,
    "post": 600,
    "tarjima": 500,
}


# Yordamchi funksiyalar
@dataclass
class UserContext:
    rejim: str = "oddiy"
    uslub: str = "islom"
    faktlar: List[str] = None

    def __post_init__(self):
        if self.faktlar is None:
            self.faktlar = []


class BotManager:

    def __init__(self, token: str, gemini_key: str):
        self.bot_token = token
        self.client = genai.Client(api_key=gemini_key)
        self.user_contexts: Dict[int, UserContext] = {}

    def get_context(self, user_id: int) -> UserContext:
        if user_id not in self.user_contexts:
            self.user_contexts[user_id] = UserContext()
            self.user_contexts[user_id].faktlar = self._json_yuklash(
                FAKT_FAYL, []
            )
        return self.user_contexts[user_id]

    def _json_yuklash(self, fayl: str, default: Any) -> Any:
        if not os.path.exists(fayl):
            return default
        try:
            with open(fayl, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    def _json_saqlash(self, fayl: str, data: Any):
        with open(fayl, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    def chaqir(self, body: Dict[str, Any], timeout: int = 90) -> tuple[bool, str]:
        payload = json.dumps(body).encode("utf-8")
        xatolar = []
        for model in MODELLAR:
            for urinish in range(3):
                try:
                    response = self.client.models.generate_content(
                        model=model, contents=body
                    )
                    return True, response.text
                except Exception as e:
                    if "400" in str(e) and "API key" in str(e):
                        return False, "API kalit noto‘g‘ri."
                    if urinish < 2:
                        continue
                    xatolar.append(f"{model}: {e}")
                    break
        return False, " | ".join(xatolar) or "Model javob bermadi."

    def javob_ol(
        self,
        matn: str,
        user_id: int,
        kinoya: bool = False,
        temp_rejim: Optional[str] = None,
    ) -> str:
        ctx = self.get_context(user_id)
        rejim = temp_rejim or ctx.rejim

        tizim = f"{ASOS} {USLUB[ctx.uslub]} {REJIMLAR[rejim]}"
        if ctx.faktlar:
            tizim += " Eslab qol: " + "; ".join(ctx.faktlar[-6:]) + "."
        if kinoya and rejim == "oddiy":
            tizim += KINOYA

        body = {
            "system_instruction": {"parts": [{"text": tizim}]},
            "contents": [{"role": "user", "parts": [{"text": matn}]}],
            "config": {
                "max_output_tokens": MAX_TOKENS.get(rejim, 600),
                "temperature": 0.7 if rejim == "oddiy" else 0.3,
            },
        }
        ok, natija = self.chaqir(body)
        return natija if ok else "Xato: " + natija


# Telegram Handler funksiyalari
manager: Optional[BotManager] = None


async def start_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Salom! Men Gemini asosidagi aqlli botman. Savol bering."
    )


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Buyruqlar:\n"
        "/start - Botni ishga tushirish\n"
        "/help - Yordam va qo‘llanmani ko‘rsatish\n"
        "/reset - Suhbat tarixini tozalash\n"
        "/islom - Islom uslubini yoqish\n"
        "/selem - Selem uslubini yoqish\n"
        "/oddiy - Oddiy rejim\n"
        "/qisqa - Qisqa javob rejimi\n"
        "/kod - Kod olish rejimi\n"
        "/post - Post tayyorlash rejimi\n"
        "/kinoya <savol> - Kinoyali javob olish\n"
        "/duet <savol> - Islom va Selem solishtiruvi\n"
        "/tarjima <til> <matn> - Tarjima qilish\n"
        "/esla <fakt> - Faktni xotiraga saqlash"
    )


async def reset_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if os.path.exists(TARIX_FAYL):
        os.remove(TARIX_FAYL)
    await update.message.reply_text("UzX AI: Suhbat tarixi tozalandi.")


async def style_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ctx = manager.get_context(user_id)
    cmd = update.message.text.lower()
    if "/islom" in cmd:
        ctx.uslub = "islom"
        await update.message.reply_text("UzX AI: Islom uslubi yoqildi.")
    elif "/selem" in cmd:
        ctx.uslub = "selem"
        await update.message.reply_text("UzX AI: Selem uslubi yoqildi.")


async def mode_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ctx = manager.get_context(user_id)
    cmd = update.message.text.lower()
    for mode in REJIMLAR:
        if f"/{mode}" in cmd:
            ctx.rejim = mode
            await update.message.reply_text(f"UzX AI: rejim='{mode}' qilindi.")
            break


async def esla_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ctx = manager.get_context(user_id)
    text = update.message.text.replace("/esla", "").strip()
    if text:
        ctx.faktlar.append(text)
        manager._json_saqlash(FAKT_FAYL, ctx.faktlar[-20:])
        await update.message.reply_text("UzX AI: Fakt saqlandi.")
    else:
        await update.message.reply_text(
            "Iltimos, saqlanadigan faktni kiriting. Masalan: /esla Islom Pythonni yaxshi ko‘radi."
        )


async def kinoya_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.replace("/kinoya", "").strip()
    if text:
        await update.message.reply_chat_action("typing")
        natija = manager.javob_ol(text, user_id, kinoya=True)
        await update.message.reply_text(f"UzX AI: {natija}")
    else:
        await update.message.reply_text(
            "Iltimos, savolni yozing. Masalan: /kinoya Bugun qanday kun?"
        )


async def duet_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    text = update.message.text.replace("/duet", "").strip()
    if text:
        await update.message.reply_chat_action("typing")
        ctx = manager.get_context(user_id)

        # vaqtinchalik kontekst saqlash
        old_uslub = ctx.uslub
        ctx.uslub = "islom"
        g = manager.javob_ol(text, user_id, temp_rejim="oddiy")

        ctx.uslub = "selem"
        j = manager.javob_ol(
            f"Quyidagini 1 gapda xulosala: {g}",
            user_id,
            temp_rejim="qisqa",
        )

        ctx.uslub = old_uslub
        oxirgi = f"--- Islom ---\n{g}\n--- Selem ---\n{j}"
        await update.message.reply_text(oxirgi)
    else:
        await update.message.reply_text(
            "Iltimos, savolni yozing. Masalan: /duet Sun’iy intellekt kelajagi qanday?"
        )


async def tarjima_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    parts = update.message.text.split(" ", 2)
    if len(parts) == 3:
        await update.message.reply_chat_action("typing")
        prompt = f"'{parts[1]}' tiliga tarjima qil:\n{parts[2]}"
        natija = manager.javob_ol(prompt, user_id, temp_rejim="tarjima")
        await update.message.reply_text(f"UzX AI:\n{natija}")
    else:
        await update.message.reply_text(
            "Foydalanish: /tarjima <til> <matn>. Masalan: /tarjima inglizcha Salom"
        )


async def rasm_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if not update.message.photo:
        await update.message.reply_text("Iltimos, tahlil uchun rasm yuboring.")
        return

    await update.message.reply_chat_action("upload_document")
    # Eng katta rasmni yuklab olish
    photo_file = await update.message.photo[-1].get_file()
    image_bytes = await photo_file.download_as_bytearray()
    b64_image = base64.b64encode(image_bytes).decode("utf-8")

    caption = update.message.caption or "Rasmni qisqa va aniq tahlil qil."
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": caption},
                    {
                        "inline_data": {
                            "mime_type": "image/jpeg",
                            "data": b64_image,
                        }
                    },
                ],
            }
        ],
        "config": {"max_output_tokens": 600, "temperature": 0.5},
    }

    ok, natija = manager.chaqir(body)
    reply = f"UzX AI:\n{natija}" if ok else f"Xato: {natija}"
    await update.message.reply_text(reply)


async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    user_id = update.effective_user.id
    text = update.message.text

    await update.message.reply_chat_action("typing")
    natija = manager.javob_ol(text, user_id)
    await update.message.reply_text(f"UzX AI: {natija}")


def main():
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    gemini_key = os.environ.get("GEMINI_API_KEY")

    if not bot_token or not gemini_key:
        print("Xatolik: TELEGRAM_BOT_TOKEN va GEMINI_API_KEY sozlanmagan.")
        return

    global manager
    manager = BotManager(token=bot_token, gemini_key=gemini_key)

    application = ApplicationBuilder().token(bot_token).build()

    # Buyruqlar registratsiyasi
    application.add_handler(CommandHandler("start", start_handler))
    application.add_handler(CommandHandler("help", help_handler))
    application.add_handler(CommandHandler("reset", reset_handler))

    for cmd in ["islom", "selem"]:
        application.add_handler(CommandHandler(cmd, style_handler))

    for mode in REJIMLAR:
        application.add_handler(CommandHandler(mode, mode_handler))

    application.add_handler(CommandHandler("esla", esla_handler))
    application.add_handler(CommandHandler("kinoya", kinoya_handler))
    application.add_handler(CommandHandler("duet", duet_handler))
    application.add_handler(CommandHandler("tarjima", tarjima_handler))
    application.add_handler(CommandHandler("rasm", rasm_handler))

    # Rasm tahlil uchun alohida handler
    application.add_handler(
        MessageHandler(filters.PHOTO & ~filters.COMMAND, rasm_handler)
    )

    # Oddiy matnli xabarlar
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler)
    )

    print("Bot muvaffaqiyatli ishga tushirildi...")
    application.run_polling()


if __name__ == "__main__":
    main()
