# Telegram helper bot (aiogram 3 + Business Connection)
# Python 3.11+, multi-user, async
import asyncio
import logging
import re

from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    FSInputFile,
    BufferedInputFile,
    BusinessConnection,
)
from aiogram.exceptions import TelegramRetryAfter

from config import BOT_TOKEN
from database import (
    init_db,
    ensure_user,
    update_settings,
    set_ghost_chat,
    set_business_connection,
    is_muted,
    add_mute,
    remove_mute,
    get_muted_list,
)
from keyboards import main_menu_kb, settings_kb, ghost_kb, cancel_kb, mutes_kb
from animations import animate_acu, animate_ace, animate_aha
from tiktok import download_tiktok, cleanup_file

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)
router = Router()

MAX_SPAM = 20

# connection_id -> owner_id (чтобы не дёргать get_business_connection на каждое сообщение)
_owner_cache: dict[str, int] = {}


class GhostStates(StatesGroup):
    waiting_chat = State()
    active = State()


# -------------------- Вспомогательные функции --------------------

async def get_owner_id(connection_id: str) -> int | None:
    if connection_id in _owner_cache:
        return _owner_cache[connection_id]
    try:
        conn = await bot.get_business_connection(connection_id)
    except Exception as e:
        logger.error(f"Cannot get business connection: {e}")
        return None
    _owner_cache[connection_id] = conn.user.id
    return conn.user.id


async def notify(owner_id: int, text: str):
    """Сообщение владельцу в чат с ботом"""
    try:
        await bot.send_message(owner_id, text)
    except Exception as e:
        logger.warning(f"Cannot notify {owner_id}: {e}")


async def send_text(chat_id: int, text: str, bc_id: str | None = None):
    for attempt in range(3):
        try:
            return await bot.send_message(
                chat_id=chat_id,
                text=text,
                business_connection_id=bc_id,
            )
        except TelegramRetryAfter as e:
            if attempt == 2:
                raise
            await asyncio.sleep(e.retry_after + 0.5)


async def delete_business_msg(bc_id: str, message_id: int):
    try:
        await bot.delete_business_messages(
            business_connection_id=bc_id,
            message_ids=[message_id],
        )
    except Exception as e:
        logger.warning(f"Cannot delete business message: {e}")


def parse_spam(text: str) -> tuple[str, int] | None:
    match = re.match(r"\.spam\s+(.+?)\s*\((\d+)\)\s*$", text, re.DOTALL | re.IGNORECASE)
    if match:
        content, count = match.group(1).strip(), int(match.group(2))
    else:
        parts = text[6:].rsplit(maxsplit=1)
        if len(parts) == 2 and parts[1].isdigit():
            content, count = parts[0].strip(), int(parts[1])
        else:
            return None
    if not content:
        return None
    return content, max(1, min(count, MAX_SPAM))


async def run_command(
    text: str,
    *,
    owner_id: int,
    chat_id: int,
    bc_id: str | None,
    msg_id: int | None = None,
    mute_target: int | None = None,
) -> bool:
    """
    Выполняет команду (.acu .ace .аха .mute .unmute .spam).
    msg_id задан -> команда написана в бизнес-чате: анимации правят это сообщение,
    остальные команды его удаляют.
    Возвращает True, если текст был командой.
    """
    low = text.lower()

    # ---------- Анимации ----------
    if low.startswith(".acu "):
        content = text[5:].strip()
        if content:
            await animate_acu(bot, chat_id, content, bc_id, message_id=msg_id)
            if bc_id and msg_id is None:
                await notify(owner_id, "✅ анимация .acu отправлена")
        return True

    if low.startswith(".ace "):
        content = text[5:].strip()
        if content:
            await animate_ace(bot, chat_id, content, bc_id, message_id=msg_id)
            if bc_id and msg_id is None:
                await notify(owner_id, "✅ анимация .ace отправлена")
        return True

    if low in (".аха", ".aha"):
        await animate_aha(bot, chat_id, bc_id, message_id=msg_id)
        if bc_id and msg_id is None:
            await notify(owner_id, "✅ смех отправлен")
        return True

    # ---------- Мут ----------
    if low == ".mute" or low.startswith(".mute "):
        if mute_target is None:
            await notify(
                owner_id,
                "Напиши .mute прямо в чате с человеком "
                "(или включи режим привида и выбери чат).",
            )
        elif await is_muted(owner_id, mute_target):
            await remove_mute(owner_id, mute_target)
            await notify(owner_id, f"🔊 Мьют снят с id {mute_target}.")
        else:
            await add_mute(owner_id, mute_target)
            await notify(
                owner_id,
                f"🔇 Мьют включён для id {mute_target}. "
                "Его новые сообщения будут удаляться (нужно право на удаление).\n"
                "Чтобы выключить — напиши .mute ещё раз или .unmute.",
            )
        if msg_id and bc_id:
            await delete_business_msg(bc_id, msg_id)
        return True

    if low == ".unmute" or low.startswith(".unmute "):
        if mute_target is None:
            await notify(owner_id, "Напиши .unmute прямо в чате с человеком.")
        else:
            await remove_mute(owner_id, mute_target)
            await notify(owner_id, f"🔊 Мьют снят с id {mute_target}.")
        if msg_id and bc_id:
            await delete_business_msg(bc_id, msg_id)
        return True

    # ---------- Спам ----------
    if low.startswith(".spam "):
        parsed = parse_spam(text)
        if not parsed:
            await notify(owner_id, "Формат: .spam текст (количество)\nили .spam текст 5")
            if msg_id and bc_id:
                await delete_business_msg(bc_id, msg_id)
            return True

        content, count = parsed
        if msg_id and bc_id:
            await delete_business_msg(bc_id, msg_id)

        sent = 0
        for _ in range(count):
            try:
                await send_text(chat_id, content, bc_id)
                sent += 1
            except Exception as e:
                await notify(owner_id, f"Ошибка спама: {e}")
                break
            await asyncio.sleep(0.3)
        else:
            if bc_id:
                await notify(owner_id, f"✅ Отправлено {sent} сообщений")
        return True

    return False


# -------------------- Пересылка входящих владельцу --------------------

_FILENAMES = {
    "photo": "photo.jpg",
    "video": "video.mp4",
    "animation": "animation.mp4",
    "audio": "audio.mp3",
    "voice": "voice.ogg",
    "document": "file",
    "video_note": "video_note.mp4",
    "sticker": "sticker.webp",
}


def _get_media(message: Message):
    if message.photo:
        return "photo", message.photo[-1].file_id
    # animation раньше document: у гифок заполнены оба поля
    for kind in ("video", "animation", "audio", "voice", "document", "video_note", "sticker"):
        obj = getattr(message, kind, None)
        if obj:
            return kind, obj.file_id
    return None, None


async def send_content(message: Message, owner_id: int):
    """Копия содержимого business-сообщения (copy_to для них не работает)"""
    if message.text:
        await bot.send_message(
            owner_id,
            message.text,
            entities=message.entities,
            parse_mode=None,
        )
        return

    kind, file_id = _get_media(message)
    if not kind:
        await bot.send_message(
            owner_id,
            f"[тип сообщения не поддерживается: {message.content_type}]",
        )
        return

    kwargs = {}
    if kind not in ("video_note", "sticker") and message.caption:
        kwargs["caption"] = message.caption
        kwargs["caption_entities"] = message.caption_entities
        kwargs["parse_mode"] = None

    send = getattr(bot, f"send_{kind}")
    try:
        await send(chat_id=owner_id, **{kind: file_id}, **kwargs)
    except Exception as e:
        # запасной путь: скачиваем и отправляем файлом заново
        logger.info(f"Send by file_id failed ({e}), trying re-upload")
        buf = await bot.download(file_id)
        if buf is None:
            raise
        name = _FILENAMES[kind]
        if kind == "document" and message.document and message.document.file_name:
            name = message.document.file_name
        data = BufferedInputFile(buf.read(), filename=name)
        await send(chat_id=owner_id, **{kind: data}, **kwargs)


async def relay_to_owner(message: Message, owner_id: int, ghost: bool = False):
    sender = message.from_user
    name = sender.full_name if sender else (message.chat.full_name or "unknown")
    header = ("👻 " if ghost else "📥 ") + f"Сообщение от {name}"
    if sender and sender.username:
        header += f" (@{sender.username})"
    header += f"\nid: {sender.id if sender else message.chat.id}"

    try:
        await bot.send_message(owner_id, header)
        await send_content(message, owner_id)
    except Exception as e:
        logger.warning(f"Cannot save message: {e}")


# -------------------- /start --------------------

@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await ensure_user(message.from_user.id)

    text = (
        "привет)\n"
        "это бот-помощник,\n"
        "у которого есть такие функции:\n\n"
        "1 — сохранение сообщений 🙈\n"
        "(фотки, кружки, видео, файлы. И даже на 1 раз!)\n\n"
        "2 — классные анимации 💋\n"
        "(некоторые можно настроить)\n\n"
        "3 — МЮТ И СПАМ 🤯\n"
        "(мьют просто не позволяет писать собеседнику, а спам просто спамит заготовленным текстом)\n\n"
        "4 — видео тт прямо в ЧАТЕ 🫡\n"
        "(просто нужно скинуть ссылку видео из тт и оно будет как видео и можно просмотреть)\n\n"
        "5 — режим привида 👻\n"
        "(всегда не в сети, но можно отвечать)\n\n"
        "САМОЕ ГЛАВНОЕ — ВСЁ МОЖНО НАСТРОИТЬ!!!\n\n"
        "Сначала подключи бота через «Автоматизация чатов» в настройках Telegram."
    )
    await message.answer(text, reply_markup=main_menu_kb())


# -------------------- Callbacks --------------------

@router.callback_query(F.data == "back_main")
async def back_main(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.message.edit_text(
        "Главное меню. Выбери действие:",
        reply_markup=main_menu_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "how_to_connect")
async def how_to_connect(callback: CallbackQuery):
    text = (
        "📖 Как подключить бота\n\n"
        "1. Создай бота у @BotFather (если ещё нет) и включи ему Business Mode:\n"
        "   /mybots → выбери бота → Bot Settings → Business Mode → Turn on\n\n"
        "2. На своём аккаунте зайди:\n"
        "   Настройки → Автоматизация чатов (Chat Automation)\n\n"
        "3. Добавь этого бота по username и выдай права:\n"
        "   • Читать сообщения\n"
        "   • Отвечать на сообщения\n"
        "   • Удалять сообщения (нужно для .mute и .spam)\n\n"
        "4. Выбери, в каких чатах бот может работать\n\n"
        "Все команды — в разделе «Помощь» главного меню."
    )
    await callback.message.edit_text(text, reply_markup=main_menu_kb())
    await callback.answer()


@router.callback_query(F.data == "help")
async def help_menu(callback: CallbackQuery):
    text = (
        "❓ Помощь\n\n"
        "Команды пиши прямо в нужном диалоге (бот изменит твоё сообщение)\n"
        "или в чате с ботом.\n\n"
        "✨ Анимации\n"
        ".acu текст — текст печатается по буквам\n"
        ".ace текст — крутящийся текст\n"
        ".аха — серия смеха\n\n"
        "🔇 Мьют\n"
        ".mute — включить мьют собеседника (его сообщения удаляются)\n"
        ".mute ещё раз или .unmute — выключить\n"
        "Список мьютов и кнопки снятия — в меню «Мьюты»\n\n"
        "📢 Спам\n"
        ".spam текст (5) или .spam текст 5 — максимум 20 сообщений\n\n"
        "🎬 TikTok\n"
        "Отправь ссылку на видео TikTok — бот пришлёт видео\n\n"
        "💾 Сохранение сообщений\n"
        "Входящие сообщения пересылаются тебе в этот чат\n\n"
        "👻 Режим привида\n"
        "Пишешь боту — уходит в выбранный чат от твоего имени,\n"
        "ответы приходят сюда. Выход: /ghost_exit\n\n"
        "⚙️ Настройки — включение и выключение функций"
    )
    await callback.message.edit_text(text, reply_markup=main_menu_kb())
    await callback.answer()


async def _show_mutes(callback: CallbackQuery):
    muted = await get_muted_list(callback.from_user.id)
    text = (
        "🔇 Мьюты\n\nНажми на кнопку, чтобы снять мьют."
        if muted
        else "🔇 Мьюты\n\nСписок пуст. Напиши .mute в диалоге с человеком."
    )
    await callback.message.edit_text(text, reply_markup=mutes_kb(muted))


@router.callback_query(F.data == "mutes")
async def mutes_menu(callback: CallbackQuery):
    await _show_mutes(callback)
    await callback.answer()


@router.callback_query(F.data.startswith("unmute_"))
async def unmute_btn(callback: CallbackQuery):
    target = int(callback.data.removeprefix("unmute_"))
    await remove_mute(callback.from_user.id, target)
    await _show_mutes(callback)
    await callback.answer("Мьют снят")


@router.callback_query(F.data == "settings")
async def open_settings(callback: CallbackQuery):
    user = await ensure_user(callback.from_user.id)
    text = (
        "опа настройка\n"
        "здесь можно настроить своего помощника\n\n"
        "кто что делает:\n"
        "• время — просто делает после вашего имени [00:00]\n"
        "• сохранение сообщений — просто перекидывает все сообщения,\n"
        "  которые идут вам на аккаунт, в этот чат\n"
        "• видео прямо в чате — обработка ссылок TikTok\n"
    )
    await callback.message.edit_text(text, reply_markup=settings_kb(user["settings"]))
    await callback.answer()


@router.callback_query(F.data.startswith("toggle_"))
async def toggle_setting(callback: CallbackQuery):
    key = callback.data.replace("toggle_", "")
    user = await ensure_user(callback.from_user.id)
    settings = user["settings"]
    settings[key] = not settings.get(key, False)
    await update_settings(callback.from_user.id, settings)

    await callback.message.edit_reply_markup(reply_markup=settings_kb(settings))
    await callback.answer(f"{'Включено' if settings[key] else 'Выключено'}")


@router.callback_query(F.data == "ghost_mode")
async def ghost_menu(callback: CallbackQuery, state: FSMContext):
    user = await ensure_user(callback.from_user.id)
    ghost_chat_id = user.get("ghost_chat_id")
    has_chat = bool(ghost_chat_id)
    status = f"активен (чат {ghost_chat_id})" if has_chat else "не выбран"
    text = (
        f"👻 Режим привида\n\n"
        f"Статус: {status}\n\n"
        "Когда режим активен — всё, что ты пишешь боту,\n"
        "отправляется в выбранный чат от твоего имени,\n"
        "а все ответы из этого чата приходят сюда.\n\n"
        "Чтобы выбрать чат — нажми кнопку и перешли любое сообщение\n"
        "из нужного диалога или просто напиши @username / id."
    )
    await callback.message.edit_text(text, reply_markup=ghost_kb(has_chat))
    await callback.answer()


@router.callback_query(F.data == "ghost_select_chat")
async def ghost_select(callback: CallbackQuery, state: FSMContext):
    await state.set_state(GhostStates.waiting_chat)
    await callback.message.answer(
        "Перешли сюда любое сообщение из нужного чата\n"
        "или напиши @username / числовой id.\n\n"
        "Для отмены нажми кнопку.",
        reply_markup=cancel_kb(),
    )
    await callback.answer()


@router.callback_query(F.data == "ghost_exit")
async def ghost_exit(callback: CallbackQuery, state: FSMContext):
    await set_ghost_chat(callback.from_user.id, None)
    await state.clear()
    await callback.message.edit_text(
        "Режим привида выключен.",
        reply_markup=main_menu_kb(),
    )
    await callback.answer()


# -------------------- Выбор чата для привида --------------------

def extract_forward_chat_id(message: Message) -> int | None:
    origin = getattr(message, "forward_origin", None)
    if origin is not None:
        t = getattr(origin, "type", None)
        if t == "user":
            return origin.sender_user.id
        if t == "chat":
            return origin.sender_chat.id
        if t == "channel":
            return origin.chat.id
        return None  # hidden_user — id скрыт

    # старые версии aiogram
    chat = getattr(message, "forward_from_chat", None)
    if chat:
        return chat.id
    user = getattr(message, "forward_from", None)
    if user:
        return user.id
    return None


@router.message(GhostStates.waiting_chat)
async def ghost_set_chat(message: Message, state: FSMContext):
    if message.text == "❌ Отмена":
        await state.clear()
        await message.answer("Отменено.", reply_markup=main_menu_kb())
        return

    chat_id = extract_forward_chat_id(message)

    if chat_id is None and message.text:
        text = message.text.strip()
        if text.startswith("@"):
            try:
                chat = await bot.get_chat(text)
                chat_id = chat.id
            except Exception:
                await message.answer("Не смог найти такой чат. Перешли сообщение из него или напиши id.")
                return
        elif text.lstrip("-").isdigit():
            chat_id = int(text)

    if not chat_id:
        await message.answer(
            "Не понял чат. Перешли сообщение или напиши id/@username.\n"
            "(Если у человека скрыта пересылка — напиши его числовой id.)"
        )
        return

    await set_ghost_chat(message.from_user.id, chat_id)
    await state.set_state(GhostStates.active)
    await message.answer(
        f"Чат установлен (id: {chat_id}).\n"
        "Теперь всё, что пишешь боту — уйдёт туда от твоего имени,\n"
        "а все его ответы будут приходить сюда.\n"
        "Чтобы выйти — /ghost_exit или кнопка в меню.",
        reply_markup=main_menu_kb(),
    )


@router.message(Command("ghost_exit"))
async def cmd_ghost_exit(message: Message, state: FSMContext):
    await set_ghost_chat(message.from_user.id, None)
    await state.clear()
    await message.answer("Режим привида выключен.")


# -------------------- Business Connection --------------------

@router.business_connection()
async def on_business_connection(business_connection: BusinessConnection):
    user_id = business_connection.user.id
    await ensure_user(user_id)

    if business_connection.is_enabled:
        _owner_cache[business_connection.id] = user_id
        await set_business_connection(user_id, business_connection.id)
        logger.info(f"Business connection enabled for {user_id}: {business_connection.id}")
        try:
            await bot.send_message(
                user_id,
                "✅ Бот успешно подключён к твоему аккаунту через «Автоматизация чатов».\n"
                "Теперь я вижу входящие сообщения в разрешённых чатах.",
            )
        except Exception:
            pass
    else:
        _owner_cache.pop(business_connection.id, None)
        await set_business_connection(user_id, None)
        logger.info(f"Business connection disabled for {user_id}")


# -------------------- Business-сообщения (в твоих диалогах) --------------------

@router.business_message()
async def on_business_message(message: Message):
    bc_id = message.business_connection_id
    if not bc_id:
        return

    # сообщения, отправленные самим ботом от твоего имени — игнорируем (защита от петель)
    if getattr(message, "sender_business_bot", None):
        return

    owner_id = await get_owner_id(bc_id)
    if owner_id is None:
        return

    user = await ensure_user(owner_id)
    settings = user["settings"]

    # запоминаем актуальный connection_id (нужен режиму привида)
    if user.get("business_connection_id") != bc_id:
        await set_business_connection(owner_id, bc_id)

    chat_id = message.chat.id
    sender_id = message.from_user.id if message.from_user else None

    # --- Твои собственные сообщения: команды ---
    if sender_id == owner_id:
        if message.text and message.text.startswith("."):
            await run_command(
                message.text.strip(),
                owner_id=owner_id,
                chat_id=chat_id,
                bc_id=bc_id,
                msg_id=message.message_id,
                mute_target=chat_id,
            )
        return

    # --- Мут ---
    if await is_muted(owner_id, chat_id):
        await delete_business_msg(bc_id, message.message_id)
        return

    # --- Сохранение / привид: пересылаем владельцу ---
    is_ghost = user.get("ghost_chat_id") == chat_id
    if settings.get("save_messages") or is_ghost:
        await relay_to_owner(message, owner_id, ghost=is_ghost)


# -------------------- Текст от пользователя боту (чат с ботом) --------------------

@router.message(F.text)
async def text_handler(message: Message, state: FSMContext):
    owner_id = message.from_user.id
    user = await ensure_user(owner_id)
    text = message.text.strip()
    settings = user["settings"]
    business_connection_id = user.get("business_connection_id")
    ghost_chat_id = user.get("ghost_chat_id")

    # Режим привида: обычный текст уходит в выбранный чат
    if ghost_chat_id and not text.startswith((".", "/")):
        if not business_connection_id:
            await message.answer(
                "Бот не подключён через «Автоматизация чатов», отправить от твоего имени не могу."
            )
            return
        try:
            await send_text(ghost_chat_id, text, business_connection_id)
            await message.answer("→ отправлено")
        except Exception as e:
            await message.answer(f"Не смог отправить: {e}")
        return

    # Команды (анимации / мут / спам) из чата с ботом
    if text.startswith("."):
        target_chat = ghost_chat_id or message.chat.id
        bc_id = business_connection_id if ghost_chat_id else None
        handled = await run_command(
            text,
            owner_id=owner_id,
            chat_id=target_chat,
            bc_id=bc_id,
            msg_id=None,
            mute_target=ghost_chat_id,
        )
        if handled:
            return

    # TikTok
    if settings.get("tiktok_video") and "tiktok.com" in text:
        url_match = re.search(r"https?://\S*tiktok\.com\S+", text)
        if url_match:
            url = url_match.group(0)
            wait = await message.answer("скачиваю видео...")
            path = await download_tiktok(url)
            if path:
                try:
                    target_chat = ghost_chat_id or message.chat.id
                    bc_id = business_connection_id if ghost_chat_id else None
                    await bot.send_video(
                        chat_id=target_chat,
                        video=FSInputFile(path),
                        business_connection_id=bc_id,
                    )
                    if ghost_chat_id:
                        await message.answer("видео отправлено")
                except Exception as e:
                    await message.answer(f"Не смог отправить видео: {e}")
                finally:
                    cleanup_file(path)
            else:
                await message.answer("Не удалось скачать видео.")
            try:
                await wait.delete()
            except Exception:
                pass
            return


# -------------------- Запуск --------------------

async def main():
    await init_db()
    dp.include_router(router)
    logger.info("Bot starting...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())