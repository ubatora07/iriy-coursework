"""Базовая схема запроса и сообщения валидации."""
from pydantic import BaseModel, ConfigDict


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ShopError(BaseModel):
    detail: str


def validation_reason(item):
    """Читаемая причина для форм и REST. Введённые значения в неё не попадают."""
    if item["type"] == "value_error":
        return item["msg"].removeprefix("Value error, ")
    field = item["loc"][-1] if item["loc"] else ""
    reasons = {
        "page": "Введите целый положительный номер страницы в допустимом диапазоне.",
        "page_size": "На странице может быть от 1 до 100 товаров.",
        "q": "Поисковый запрос должен содержать не более 200 символов.",
        "category": "Выберите категорию из списка.",
        "prescription": "Выберите условие отпуска из списка.",
        "sort": "Выберите порядок сортировки из списка.",
        "quantity": "Введите целое количество от 1 до 99.",
        "description": "Введите описание товара длиной от 1 до 6000 символов.",
        "username": "Проверьте длину и допустимые символы логина.",
        "display_name": "Введите имя длиной от 1 до 80 символов.",
        "email": "Введите действительный адрес электронной почты.",
        "code": "Введите шестизначный код из письма.",
        "password": "Проверьте длину пароля.",
        "category_id": "Выберите категорию из списка.",
        "price_tiyn": "Укажите положительную цену в пределах 1 000 000 тенге.",
        "name": "Проверьте название и его длину.",
        "identifier": "Укажите корректный идентификатор записи.",
        "id": "Код категории должен начинаться с латинской буквы и содержать только строчные латинские буквы, цифры или дефис.",
        "product_id": "Выберите товар из каталога.",
        "min_price": "Проверьте границы диапазона цены.",
        "max_price": "Проверьте границы диапазона цены.",
        "photos_only": "Выберите допустимое значение фильтра фотографий.",
    }
    if field in reasons:
        return reasons[field]
    if item["type"] == "extra_forbidden":
        return "Передан неизвестный параметр."
    return "Проверьте значение указанного поля."


def validation_message(error):
    return validation_reason(error.errors()[0])
