/*
 * Общая защита текста перед вставкой через innerHTML. Название товара,
 * ввод пользователя или ответ сервера не должны становиться HTML-кодом.
 * Функция h — короткое имя той же escapeHtml, используемое в шаблонах.
 */
export function escapeHtml(value) {
  return String(value ?? '').replace(
    /[&<>"']/g,
    (character) =>
      ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[character],
  )
}
export const h = escapeHtml
