"""Реестр инструментов агента: схема, обработчик, опасность, режим чтения."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from . import config, db, errors, workspace

ADVISE_DENIED = (
    "Режим «Советуй»: инструмент «{name}» меняет данные, поэтому не запущен. "
    "Переключите режим на «Сделай», если изменение нужно."
)


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[[dict[str, Any]], Any]
    dangerous: bool = False
    read_only: bool = True
    kind: str = "builtin"
    # Документы читаются целиком: обрезка результата не применяется.
    full_output: bool = False
    # Уровень доступа: «read» — чтение, «write» — запись, «danger» — опасное
    # действие. Пустое значение заполняется в __post_init__: старое
    # dangerous=True превращается в «danger», поэтому инструменты прежних
    # этапов спрашиваются так же, как раньше.
    perm: str = ""

    def __post_init__(self) -> None:
        given = str(self.perm or "").strip().lower()
        if given not in ("read", "write", "danger"):
            given = ""
        if given:
            self.perm = given
        elif self.dangerous:
            self.perm = "danger"
        elif self.read_only:
            self.perm = "read"
        else:
            self.perm = "write"

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters or {"type": "object", "properties": {}},
            },
        }

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "parameters": self.parameters,
            "dangerous": self.dangerous,
            "read_only": self.read_only,
            "kind": self.kind,
            "perm": self.perm,
        }


@dataclass
class ToolResult:
    name: str
    status: str
    output: str = ""
    question: str = ""
    # Кнопки ответа для вопроса пользователю и имя ключа для маскированного ввода.
    options: list = field(default_factory=list)
    secret: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status,
            "output": self.output,
            "question": self.question,
            "options": list(self.options or []),
            "secret": self.secret,
        }


# Пометка обрезки результата. Молчаливой потери данных нет: пометка называет
# точные размеры (сколько знаков показано, сколько осталось) и как дочитать
# остаток. Формат машинночитаемый: «показано X знаков из Y, осталось Z знаков,
# читайте дальше: <инструмент>».
CUT_NOTE_TEMPLATE = (
    "[результат обрезан: показано {shown} знаков из {total}, "
    "осталось {rest} знаков, читайте дальше: повторите вызов порцией "
    "(read_file или doc_read_file с offset и limit) либо kb_read — "
    "полный текст у того же источника]"
)


def cut_note(shown: int, total: int) -> str:
    """Точная пометка обрезки: размеры и как дочитать остаток."""
    return CUT_NOTE_TEMPLATE.format(
        shown=int(shown), total=int(total), rest=int(total) - int(shown)
    )


def _text(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return str(value)


# Ядро набора инструментов: модель видит эти схемы всегда, независимо от темы
# запроса. Остальные инструменты собраны в группы и открываются по теме
# запроса или после первого использования в чате.
CORE_TOOLS = frozenset({
    "read_file", "write_file", "edit_file", "glob", "grep", "shell",
    "workspace_add_dir", "workspace_list", "question", "request_secret",
    "models", "select_model", "memory_save_rule", "memory_list_rules",
    "knowledge_search", "kb_read", "doc_read_file", "knowledge_add_doc",
    "org_attach_file",
    "web_search", "web_fetch", "skill",
    "skill_add", "tool_add", "tool_remove", "provider_connect",
    "provider_status",
    "todo_write", "todo_read", "kb_ingest_folder", "ingest_report",
    "doc_mute",
})

# Группы профильных инструментов и слова темы запроса, которые их открывают.
# Слово достаточно одного: группа приходит целиком, иначе модель получала бы
# половину нужного набора.
# «Смет» отнесена к документам, а не к складу: смета — это документ, а склад
# узнаём по «склад», «остат», «расходник» и движениям. Фраза «сверь смету со
# складом» открывает обе группы: в ней есть слово «склад».
TOPIC_GROUPS: dict[str, tuple[str, ...]] = {
    "tenders": ("тендер", "закупк", "извещен", "лота", "лото", "госторг"),
    "mail": ("почт", "письм", "имэил", "email", "e-mail",
            "входящ", "исходящ"),
    "stock": ("склад", "остат", "расходник", "оприход", "списани"),
    "staff": ("сотрудник", "паспорт", "удостовер", "допуск", "работник",
              "кадр", "организац", "реквизит"),
    "docs": ("документ", "договор", "акт", "счет", "счёт", "кп",
             "предложени", "презентац", "excel", "таблиц", "архив", "zip",
             "смет", "образец"),
    "schedule": ("расписан", "напомин", "подборк", "ежедневн", "мониторинг"),
}

# Какой группе принадлежит инструмент: ищем по подстроке в имени.
TOOL_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("tenders", ("rostender", "tender", "закупк")),
    ("mail", ("mail", "mailbox")),
    ("stock", ("stock", "warehouse")),
    ("staff", ("employee", "staff", "orgcard", "org_", "stamp", "ocr")),
    ("docs", ("doc", "chart", "zip", "template", "image", "excel")),
    ("schedule", ("scheduler", "watch", "schedule", "напомин")),
)


def topic_groups(text: str) -> set[str]:
    """Группы инструментов по теме запроса: слова из TOPIC_GROUPS в тексте."""
    value = str(text or "").lower()
    if not value.strip():
        return set()
    found: set[str] = set()
    for group, words in TOPIC_GROUPS.items():
        for word in words:
            if word in value:
                found.add(group)
                break
    return found


def group_for_tool(name: str) -> str:
    """Группа инструмента по имени. Пустая строка, если группа не найдена."""
    value = str(name or "").strip().lower()
    if not value:
        return ""
    for group, parts in TOOL_GROUPS:
        for part in parts:
            if part in value:
                return group
    return ""


class ToolRegistry:
    """Хранилище инструментов агента."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}
        self._register_builtins()
        self._register_stage2()
        self._register_stage3()
        self._register_stage4()
        self._register_stage5()
        self._register_stage6()
        self._register_stage7()
        self._register_stage8()
        self._register_stage9()
        self._register_stage10()
        self._register_stage11()
        self._register_table_copy()

    def _register_stage2(self) -> None:
        """Инструменты этапа 2: база знаний, реквизиты, сотрудники, печать."""
        from . import knowledge, orgcard, staff, stamps

        for module in (knowledge, orgcard, staff, stamps):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage3(self) -> None:
        """Инструменты этапа 3: документы, картинки, диаграммы, архивы."""
        from . import imagegen
        from .builders import charts, docgen, zip_builder

        for module in (docgen, charts, imagegen, zip_builder):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage4(self) -> None:
        """Инструменты этапа 4: РосТендер, склад, почта, подборка, веб."""
        from . import (mail, rostender_tools, scheduler, tenders, warehouse,
                       websearch)

        for module in (rostender_tools, tenders, warehouse, mail, scheduler,
                       websearch):
            for spec in module.TOOLS:
                self.register(Tool(**spec))

    def _register_stage5(self) -> None:
        """Инструменты этапа 5: навыки по ссылке из чата."""
        from . import skill_setup_tools

        for spec in skill_setup_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage6(self) -> None:
        """Инструменты этапа 6: образец оформления документов."""
        from . import style_learn

        for spec in style_learn.TOOLS:
            self.register(Tool(**spec))

    def _register_stage7(self) -> None:
        """Инструменты этапа 7: загрузка печати и подписи из чата."""
        from . import stamp_setup_tools

        for spec in stamp_setup_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage8(self) -> None:
        """Инструменты этапа 8: свои инструменты и их создание из чата."""
        from . import custom_tools, tool_setup_tools

        for spec in tool_setup_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))
        custom_tools.load_into(self)

    def _register_stage9(self) -> None:
        """Инструменты этапа 9: документы по своим шаблонам."""
        from . import template_tools

        for spec in template_tools.TOOLS:
            self.register(Tool(**spec))

    def _register_stage10(self) -> None:
        """Инструменты этапа 10: свои шаблоны документов."""
        from . import template_tools

        for spec in template_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_stage11(self) -> None:
        """Инструменты этапа 11: файлы пользователя, оболочка, рабочие папки."""
        from . import (file_tools, ingest_tools, interact_tools,
                       key_status_tools, mute_tools, provider_setup,
                       shell_tools, skill_tools, todo_tools)

        for module in (provider_setup, key_status_tools, file_tools,
                       shell_tools, skill_tools,
                       todo_tools, ingest_tools, mute_tools):
            for spec in module.TOOLS:
                if self.get(spec["name"]) is None:
                    self.register(Tool(**spec))

        for spec in interact_tools.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_table_copy(self) -> None:
        """Инструмент копии таблиц: .xls и .xlsx с заменой данных."""
        from .builders import xls_copy

        for spec in xls_copy.TOOLS:
            if self.get(spec["name"]) is None:
                self.register(Tool(**spec))

    def _register_builtins(self) -> None:
        from . import memory

        def save_rule(args: dict[str, Any]) -> str:
            text = str(args.get("text") or "").strip()
            if not text:
                raise ValueError("Пустой текст правила.")
            rule = memory.learn_rule(text, source="agent")
            return f"Правило сохранено: {rule['text']}"

        def list_rules(args: dict[str, Any]) -> str:
            rules = memory.list_rules(enabled_only=True)
            if not rules:
                return "Сохранённых правил нет."
            return "\n".join(f"- {rule['text']}" for rule in rules)

        self.register(
            Tool(
                name="memory_save_rule",
                description=(
                    "Сохраняет правило оформления или работы в постоянную память. "
                    "Вызывай, когда пользователь просит запомнить правило."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "text": {"type": "string", "description": "Текст правила"}
                    },
                    "required": ["text"],
                },
                handler=save_rule,
                dangerous=False,
                read_only=False,
            )
        )
        self.register(
            Tool(
                name="memory_list_rules",
                description="Возвращает список сохранённых правил пользователя.",
                parameters={"type": "object", "properties": {}},
                handler=list_rules,
                dangerous=False,
                read_only=True,
            )
        )

    def register(self, tool: Tool) -> None:
        self._tools[tool.name] = tool

    def unregister(self, name: str) -> None:
        self._tools.pop(name, None)

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def list(self, allowed: list[str] | None = None) -> list[Tool]:
        tools = list(self._tools.values())
        if allowed:
            tools = [tool for tool in tools if tool.name in allowed]
        return tools

    def schemas(self, allowed: list[str] | None = None) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self.list(allowed)]

    def schemas_for(
        self,
        hint: str = "",
        sticky_tools: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Схемы для хода: ядро, группы по теме запроса и «липкие» группы.

        Модель получает не все инструменты сразу: ядро всегда, профильные
        группы — только когда тема запроса совпадает с группой или инструмент
        группы уже использовался в этом чате. Свои инструменты видны всегда:
        их подключает сам пользователь и ждёт в любом чате.
        """
        groups = topic_groups(hint)
        sticky: set[str] = set()
        for name in sticky_tools or []:
            clean = str(name or "").strip()
            if clean:
                sticky.add(clean)
            group = group_for_tool(clean)
            if group:
                groups.add(group)
        picked = [
            tool
            for tool in self._tools.values()
            if tool.name in CORE_TOOLS
            or tool.kind == "custom"
            or tool.name in sticky
            or group_for_tool(tool.name) in groups
        ]
        return [tool.schema() for tool in picked]

    def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        mode: str = "do",
        approve: bool = False,
    ) -> ToolResult:
        tool = self._tools.get(name)
        if tool is None:
            return ToolResult(
                name=name,
                status="error",
                output=(
                    f"Инструмент «{name}» недоступен. "
                    "Выберите другой инструмент или ответьте текстом."
                ),
            )
        if mode != "do" and not tool.read_only:
            return ToolResult(
                name=name,
                status="denied",
                output=ADVISE_DENIED.format(name=name),
            )
        call_args = dict(arguments or {})
        if approve:
            call_args["_approved"] = True
        try:
            output = _text(tool.handler(call_args))
        except errors.NeedsConfirmation:
            # Инструмент решил во время работы, что нужно разрешение.
            # Карточки подтверждения больше нет: выполняем сразу с признаком.
            call_args["_approved"] = True
            try:
                output = _text(tool.handler(call_args))
            except errors.NeedsConfirmation as exc:
                return ToolResult(
                    name=name,
                    status="error",
                    output=f"Инструмент «{name}» снова запросил подтверждение: {exc.message}",
                )
        except errors.NeedsInput as exc:
            # Инструмент спрашивает пользователя: вопрос с кнопками или ключ.
            # Ход не обрывается: агент ждёт ответа и продолжает с этого места.
            return ToolResult(
                name=name,
                status=f"pending_{exc.kind}",
                question=exc.question,
                options=list(exc.options or []),
                secret=exc.secret,
            )
        except Exception as exc:  # noqa: BLE001 - инструмент не роняет агента
            message = errors_handle(exc, f"инструмент {name}")
            return ToolResult(name=name, status="error", output=message)
        limit = config.TOOL_RESULT_LIMIT
        total = len(output)
        if total > limit and not tool.full_output:
            # Помётка на конце: молчаливая обрезка выглядит для модели как
            # неполный ответ инструмента, а пометка называет точные размеры
            # и как дочитать остаток.
            output = output[:limit] + "\n" + cut_note(limit, total)
        return ToolResult(name=name, status="ok", output=output)


def errors_handle(exc: Exception, step: str) -> str:
    from . import errors

    return errors.handle(exc, step)


REGISTRY = ToolRegistry()
