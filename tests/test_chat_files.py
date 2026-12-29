"""Проверка вложений чата: архив, картинка, документ, отказ по размеру."""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tars import (  # noqa: E402
    agent,
    config,
    db,
    documents,
    errors,
    providers,
    secrets,
)


class FakeChat:
    """Подменяет providers.chat: отвечает текстом и запоминает сообщения."""

    def __init__(self, reply: str):
        self.reply = reply
        self.seen: list[list[dict]] = []

    def __call__(self, provider, model, messages, **kwargs):
        self.seen.append(messages)
        return providers.ChatResult(
            text=self.reply, model=model, finish_reason="stop"
        )


def kb_count() -> int:
    return int(db.scalar("SELECT COUNT(*) FROM kb_items") or 0)


def flat(message: dict) -> str:
    """Текст сообщения: строкой или списком частей с картинками."""
    content = message.get("content")
    if isinstance(content, list):
        return "\n".join(
            part.get("text", "")
            for part in content
            if part.get("type") == "text"
        )
    return str(content or "")


def user_message(fake: FakeChat) -> dict:
    """Последнее сообщение человека для модели."""
    for messages in reversed(fake.seen):
        for message in reversed(messages):
            if message.get("role") != "user":
                continue
            return message
    return {}


def make_zip(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for index in range(1, 6):
            archive.writestr(
                f"документ {index}.txt",
                f"Текст документа {index}. Кабель и провод, метраж и цена.",
            )


def make_png(path: Path) -> None:
    from PIL import Image

    Image.new("RGB", (12, 12), (200, 30, 30)).save(path, format="PNG")


def main() -> int:
    config.ensure_dirs()
    db.init_db()
    secrets.bootstrap()
    
    failures: list[str] = []
    fake = FakeChat("Готово, посмотрел вложения.")
    real_chat = providers.chat
    providers.chat = fake  # type: ignore[assignment]
    folder = config.DATA_DIR / "uploads" / "проверка"
    folder.mkdir(parents=True, exist_ok=True)
    chats: list[int] = []
    first_kb = db.scalar("SELECT MAX(id) FROM kb_items") or 0

    def run(text: str, files):
        events: list[dict] = []
        chat_id = db.execute("INSERT INTO chats (title) VALUES (?)", ("вложения",))
        chats.append(chat_id)
        agent.run_chat(chat_id, text, events.append, files)
        return chat_id, events

    try:
        zip_path = folder / "проверка_архива.zip"
        make_zip(zip_path)
        before = kb_count()
        chat_id, events = run("Что внутри архива?", [str(zip_path)])
        added = kb_count() - before
        unpacked = config.DATA_DIR / "archives" / documents.clean_name(zip_path.stem)
        print(f"архив: на диске {len(list(unpacked.glob('*.txt')))}, "
              f"в базе {added}")
        if len(list(unpacked.glob("*.txt"))) != 5:
            failures.append("архив не распакован в Data/archives")
        if added != 5:
            failures.append("файлы архива не проиндексированы в базу знаний")
        text = flat(user_message(fake))
        print(f"текст для модели: {text[:100]!r}")
        if "Вложение: архив распакован, файлов: 5" not in text:
            failures.append("в тексте нет строки про распакованный архив")
        rows = db.fetch_all(
            "SELECT attachments FROM messages WHERE chat_id = ? AND role = 'user'",
            (chat_id,),
        )
        if not rows or "проверка_архива.zip" not in (rows[0]["attachments"] or ""):
            failures.append("имена вложений не сохранены в messages")
        answer = next(
            (item.get("content", "") for item in events if item["type"] == "message"),
            "",
        )
        print(f"ответ модели: {answer[:60]!r}")
        if "Готово" not in answer:
            failures.append("ответ модели не получен")

        png_path = folder / "проверка_картинка.png"
        make_png(png_path)
        run("Что на картинке?", [str(png_path)])
        message = user_message(fake)
        content = message.get("content")
        if not isinstance(content, list):
            failures.append("сообщение с картинкой ушло одним текстом")
        else:
            image = next(
                (part for part in content if part.get("type") == "image_url"), None
            )
            if not image or not str(
                image["image_url"]["url"]
            ).startswith("data:image/png;base64,"):
                failures.append("картинка не ушла как image_url")
            print(f"картинка: частей {len(content)}, "
                  f"типы {[part.get('type') for part in content]}")
        if "изображение" not in flat(message):
            failures.append("в тексте нет строки про изображение")

        doc_path = folder / "проверка_документ.txt"
        doc_path.write_text("Смета на кабель: 120 метров.", encoding="utf-8")
        before = kb_count()
        run("Что в документе?", [str(doc_path)])
        if kb_count() - before < 1:
            failures.append("документ не добавлен в базу знаний")
        text = flat(user_message(fake))
        print(f"документ: {text[:100]!r}")
        if "добавлен в базу знаний" not in text or "символов" not in text:
            failures.append("в тексте нет строки про документ в базе знаний")

        big = folder / "проверка_большой.txt"
        big.write_bytes(b"x" * (documents.MAX_UPLOAD_BYTES + 1024))
        try:
            run("Пришли большой файл", [str(big)])
            failures.append("файл больше лимита не отклонён")
        except errors.TarsError as exc:
            print(f"отказ по размеру: {exc.message}")
            if "50 МБ" not in exc.message:
                failures.append("в отказе нет требования про 50 МБ")
    finally:
        providers.chat = real_chat  # type: ignore[assignment]
        db.execute("DELETE FROM kb_items WHERE id > ?", (first_kb,))
        db.execute("DELETE FROM messages")
        for chat_id in chats:
            db.execute("DELETE FROM chats WHERE id = ?", (chat_id,))
        shutil.rmtree(config.DATA_DIR / "archives" / "проверка_архива",
                      ignore_errors=True)
        shutil.rmtree(folder, ignore_errors=True)

    if failures:
        print("\nПРОВАЛ:")
        for item in failures:
            print(f" - {item}")
        return 1
    print("\nВЛОЖЕНИЯ ЧАТА ПРОЙДЕНЫ")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())