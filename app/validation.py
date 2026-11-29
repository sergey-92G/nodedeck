"""Russian request validation messages without echoing submitted credentials."""

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


def validation_message(error: dict) -> str:
    kind = error.get("type", "")
    context = error.get("ctx") or {}
    messages = {
        "missing": "Обязательное поле",
        "string_type": "Введите текст",
        "string_pattern_mismatch": "Недопустимый формат значения",
        "int_parsing": "Введите целое число",
        "int_type": "Введите целое число",
        "int_from_float": "Введите целое число без дробной части",
        "float_parsing": "Введите число",
        "float_type": "Введите число",
        "finite_number": "Введите конечное число",
        "bool_parsing": "Укажите логическое значение: true или false",
        "bool_type": "Укажите логическое значение: true или false",
        "list_type": "Ожидается список значений",
        "dict_type": "Ожидается объект",
        "model_attributes_type": "Ожидается объект с полями",
        "literal_error": "Выберите одно из допустимых значений",
        "enum": "Выберите одно из допустимых значений",
        "extra_forbidden": "Неизвестный параметр",
        "json_invalid": "Некорректный JSON",
        "url_parsing": "Некорректный адрес URL",
    }
    if kind in messages:
        return messages[kind]
    limits = {
        "string_too_short": ("Минимальная длина текста: {}", "min_length"),
        "string_too_long": ("Максимальная длина текста: {}", "max_length"),
        "greater_than": ("Значение должно быть больше {}", "gt"),
        "greater_than_equal": ("Минимальное значение: {}", "ge"),
        "less_than": ("Значение должно быть меньше {}", "lt"),
        "less_than_equal": ("Максимальное значение: {}", "le"),
        "too_short": ("Минимальное количество элементов: {}", "min_length"),
        "too_long": ("Максимальное количество элементов: {}", "max_length"),
    }
    if kind in limits:
        template, key = limits[kind]
        return template.format(context.get(key, "—"))
    # Only application-authored Russian messages are safe to expose here.
    if kind == "value_error":
        message = str(error.get("msg", "")).removeprefix("Value error, ")
        if any("А" <= char <= "я" or char in "Ёё" for char in message):
            return message
    return "Некорректное значение"


async def request_validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(error.get("loc", ())), "type": error.get("type", "value_error"),
         "msg": validation_message(error)}
        for error in exc.errors()
    ]})
