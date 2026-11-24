/*
 * Переводы интерфейса: русский текст служит ключом, en/kk хранятся в JSON.
 * В памяти держим загруженные словари; localStorage запоминает выбранный язык.
 * Другие модули вызывают t(key, ...values) и не работают со словарями напрямую.
 */
const tables = {}
let localeAssets = {}
try {
  localeAssets = JSON.parse(document.getElementById('iriy-state')?.textContent || '{}').localeAssets || {}
} catch {
  /* Статическая страница без серверного состояния использует обычный путь. */
}
let locale = 'ru'
let localeRequest = 0
try {
  locale = ['ru', 'kk', 'en'].includes(localStorage.getItem('iriy.locale.v1'))
    ? localStorage.getItem('iriy.locale.v1')
    : 'ru'
} catch {
  /* Хранилище может быть запрещено настройками браузера. */
}
export const localeTags = { ru: 'ru-RU', kk: 'kk-KZ', en: 'en-GB' }
export const getLocale = () => locale
// Ищем перевод без крайних пробелов, затем возвращаем пробелы для разметки.
// Подстановки {0}, {1} заменяются значениями: например, число избранных товаров.
export function translate(language, key, ...values) {
  const translated = tables[language]?.[key.trim()]
  const text =
    translated === undefined
      ? key
      : `${key.match(/^\s*/)?.[0] ?? ''}${translated}${key.match(/\s*$/)?.[0] ?? ''}`
  return text.replace(/\{(\d+)\}/g, (placeholder, index) =>
    Number(index) < values.length ? String(values[Number(index)] ?? '') : placeholder,
  )
}
export const t = (key, ...values) => translate(locale, key, ...values)
// Первый выбор языка загружает словарь через fetch. Номер localeRequest
// защищает от гонки: медленный старый запрос не отменит новый выбор.
// false сообщает app.js, что устаревший результат не надо отображать.
export async function setLocale(language) {
  if (!['ru', 'kk', 'en'].includes(language)) return false
  const request = ++localeRequest
  try {
    if (language !== 'ru' && !tables[language]) {
      const response = await fetch(localeAssets[language] || `/locales/${language}.json`)
      if (!response.ok) throw new Error('Не удалось загрузить перевод')
      tables[language] = await response.json()
    }
  } catch (error) {
    if (request !== localeRequest) return false
    throw error
  }
  // После await выбор уже мог измениться: применяем только последний запрос.
  if (request !== localeRequest) return false
  locale = language
  document.documentElement.lang = locale
  document.title = t('Ирий — лекарства и аптеки Казахстана')
  try {
    localStorage.setItem('iriy.locale.v1', locale)
  } catch {
    /* Без сохранения в браузере язык работает до закрытия страницы. */
  }
  return true
}
