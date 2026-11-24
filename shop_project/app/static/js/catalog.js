/*
 * Проверка данных карточек и вспомогательные функции карты.
 * Поиск лекарств выполняется на сервере в app/catalog.py.
 * loadCatalog нужен чату для расшифровки полученных от сервера ID.
 */
// Названия городов, формы для предложений и точки отсчёта расстояний.
export const cities = ['Алматы', 'Астана', 'Шымкент', 'Кокшетау', 'Қызылорда']
export const cityCases = {
  Алматы: 'Алматы',
  Астана: 'Астане',
  Шымкент: 'Шымкенте',
  Кокшетау: 'Кокшетау',
  Қызылорда: 'Қызылорде',
}
export const cityCenters = {
  Алматы: [43.2389, 76.8897],
  Астана: [51.1282, 71.4304],
  Шымкент: [42.3417, 69.5901],
  Кокшетау: [53.2833, 69.3833],
  Қызылорда: [44.8488, 65.4823],
}
export const categories = [
  { id: 'all', label: 'Все товары' },
  { id: 'cold', label: 'Простуда' },
  { id: 'pain', label: 'От боли' },
  { id: 'vitamins', label: 'Витамины' },
  { id: 'allergy', label: 'Аллергия' },
  { id: 'care', label: 'Уход и здоровье' },
]
const categoryIds = new Set(['cold', 'pain', 'vitamins', 'allergy', 'care', 'other'])
const packs = new Set(['box', 'bottle', 'tube', 'spray'])
const tones = new Set(['mint', 'blue', 'peach', 'violet', 'yellow', 'rose'])
const text = (value) => (typeof value === 'string' ? value.trim() : '')
// Разрешаем ссылки только на источник каталога и сервер его фотографий.
// Чужие хосты, HTTP, пароль в URL и нестандартный порт не принимаем.
function trustedUrl(value, image = false) {
  try {
    const url = new URL(text(value))
    if (url.protocol !== 'https:' || url.username || url.password || url.port) return
    if (url.hostname !== (image ? 'st.europharma.kz' : 'europharma.kz')) return
    return url.href
  } catch {
    return
  }
}
// JSON ещё не означает правильные данные. Проверяем обязательные поля,
// убираем дубликаты и задаём честные значения для отсутствующих сведений.
// rx: null означает «неизвестно», а не «без рецепта».
export function parseCatalog(value) {
  if (!Array.isArray(value)) throw new Error('Каталог имеет неподдерживаемый формат')
  const ids = new Set()
  return value.flatMap((raw) => {
    if (!raw || typeof raw !== 'object') return []
    const row = raw
    const id = text(row.id),
      name = text(row.name),
      sourceUrl = trustedUrl(row.sourceUrl)
    if (!id || !name || !sourceUrl || ids.has(id)) return []
    ids.add(id)
    return [
      {
        id,
        name,
        sourceUrl,
        sourceName: text(row.sourceName) || 'Europharma',
        subtitle: text(row.subtitle),
        ingredient: text(row.ingredient),
        manufacturer: text(row.manufacturer),
        category: categoryIds.has(text(row.category)) ? text(row.category) : 'other',
        pack: packs.has(text(row.pack)) ? text(row.pack) : 'box',
        tone: tones.has(text(row.tone)) ? text(row.tone) : 'blue',
        rx: typeof row.rx === 'boolean' ? row.rx : null,
        imageUrl: trustedUrl(row.imageUrl, true),
        instructionUrl: trustedUrl(row.instructionUrl),
        description: text(row.description) || undefined,
        sourceId: text(row.sourceId) || undefined,
      },
    ]
  })
}
// signal позволяет отменить fetch через AbortController. Сначала проверяем
// HTTP-статус, затем разбираем JSON и пропускаем его через parseCatalog.
export async function loadCatalog(signal) {
  const response = await fetch('/data/catalog.json', { signal })
  if (!response.ok) throw new Error('Каталог временно недоступен')
  const result = parseCatalog(await response.json())
  if (!result.length) throw new Error('В каталоге пока нет загруженных товаров')
  return result
}
// Единая форма для сравнения: нижний регистр, ё → е, без пунктуации.
// Unicode-класс \p{L} сохраняет буквы русского и казахского алфавитов.
export function normalize(value) {
  return value
    .toLocaleLowerCase('ru')
    .replace(/ё/g, 'е')
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim()
}
// До километра показываем метры; формат чисел зависит от языка интерфейса.
export function formatDistance(km, locale = 'ru') {
  return km < 1
    ? `${Math.round(km * 1000)} ${locale === 'en' ? 'm' : 'м'}`
    : `${km.toLocaleString(locale === 'kk' ? 'kk-KZ' : locale, { maximumFractionDigits: 1 })} ${locale === 'en' ? 'km' : 'км'}`
}
// Формула гаверсинусов даёт расстояние по поверхности Земли, не маршрут.
// Ограничение 0..1 защищает расчёт от погрешности чисел с плавающей точкой.
export function distanceKm(a, b) {
  const r = Math.PI / 180,
    dLat = (b[0] - a[0]) * r,
    dLon = (b[1] - a[1]) * r
  const value = Math.min(
    1,
    Math.max(
      0,
      Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLon / 2) ** 2,
    ),
  )
  return 6371 * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value))
}
