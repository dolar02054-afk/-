# Telegram helper bot — keyboards
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder


def main_menu_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="⚙️ Настройки", callback_data="settings"),
        InlineKeyboardButton(text="📖 Как подключить", callback_data="how_to_connect"),
    )
    builder.row(
        InlineKeyboardButton(text="👻 Режим привида", callback_data="ghost_mode"),
        InlineKeyboardButton(text="🔇 Мьюты", callback_data="mutes"),
    )
    builder.row(
        InlineKeyboardButton(text="❓ Помощь", callback_data="help"),
    )
    return builder.as_markup()


def settings_kb(settings: dict) -> InlineKeyboardMarkup:
    def status(key: str) -> str:
        return "✅ ON" if settings.get(key) else "❌ OFF"

    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(
            text=f"⏰ Время после ника: {status('time_after_nick')}",
            callback_data="toggle_time_after_nick",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"💾 Сохранение сообщений: {status('save_messages')}",
            callback_data="toggle_save_messages",
        )
    )
    builder.row(
        InlineKeyboardButton(
            text=f"я лох ?: {status('tiktok_video')}",
            callback_data="toggle_tiktok_video",
        )
    )
    builder.row(
        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
    )
    return builder.as_markup()


def ghost_kb(has_chat: bool) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if has_chat:
        builder.row(
            InlineKeyboardButton(text="🔄 Сменить чат", callback_data="ghost_select_chat"),
            InlineKeyboardButton(text="❌ Выйти из привида", callback_data="ghost_exit"),
        )
    else:
        builder.row(
            InlineKeyboardButton(text="📌 Выбрать чат", callback_data="ghost_select_chat"),
        )
    builder.row(
        InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"),
    )
    return builder.as_markup()


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="❌ Отмена")]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )

def mutes_kb(muted: list[int]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for target_id in muted:
        builder.row(
            InlineKeyboardButton(
                text=f"🔊 Снять мьют: {target_id}",
                callback_data=f"unmute_{target_id}",
            )
        )
    builder.row(InlineKeyboardButton(text="◀️ Назад", callback_data="back_main"))
    return builder.as_markup()