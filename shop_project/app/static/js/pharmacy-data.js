/*
 * Клиент аптечного API: запрос списка, проверка координат и обычные ссылки.
 * Leaflet рисует карту OpenStreetMap; ссылки 2ГИС открывают внешний маршрут.
 * Ключ 2ГИС и платный API в этих функциях не используются.
 */
export const CITY_LOCATIONS = {
  Алматы: { lat: 43.2363924, lon: 76.9457275, relationId: 2465058 },
  Астана: { lat: 51.1159933, lon: 71.4677059, relationId: 3087155 },
  Шымкент: { lat: 42.3146962, lon: 69.5883282, relationId: 3389772 },
  Кокшетау: { lat: 53.2895876, lon: 69.378737, relationId: 21173378 },
  Қызылорда: { lat: 44.8426778, lon: 65.5036151, relationId: 4621411 },
}

// URLSearchParams безопасно собирает параметры URL. signal отменяет запрос
// при смене города. Ошибочный ответ сервера не выдаём за пустой справочник.
export async function fetchPharmacies(params, signal) {
  const query = new URLSearchParams({ city: params.city, v: '20261015-kokshetau-addresses-1' })
  for (const field of ['lat', 'lon', 'radius']) {
    if (params[field] === undefined) continue
    if (!Number.isFinite(params[field])) throw new Error('Некорректные параметры поиска аптек.')
    query.set(field, String(params[field]))
  }
  const response = await fetch(`/api/pharmacies?${query}`, {
    signal,
    headers: { Accept: 'application/json' },
  })
  const body = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(
      typeof body?.error === 'string'
        ? body.error
        : 'Не удалось загрузить аптеки. Попробуйте ещё раз.',
    )
  }
  if (!Array.isArray(body?.items) || !['2gis', 'openstreetmap', 'mixed'].includes(body.provider)) {
    throw new Error('Источник аптек вернул некорректный ответ.')
  }
  return body
}

// Отсутствующие координаты не заменяем нулями или центром города.
export function hasCoordinates(item) {
  return (
    Number.isFinite(item.lat) &&
    Number.isFinite(item.lon) &&
    Math.abs(item.lat) <= 90 &&
    Math.abs(item.lon) <= 180
  )
}

// В координатах ссылки 2ГИС сначала идёт долгота, затем широта.
// Пустая начальная точка позволяет самому 2ГИС выбрать начало маршрута.
export function twoGisRouteUrl(pharmacy, origin, mode = 'pedestrian') {
  if (!hasCoordinates(pharmacy) || (origin && !hasCoordinates(origin))) {
    throw new Error('Для маршрута нужны корректные координаты.')
  }
  const from = origin ? `${origin.lon},${origin.lat}` : ''
  return `https://2gis.kz/directions/tab/${mode}/points/${from}|${pharmacy.lon},${pharmacy.lat}`
}

export function twoGisSearchUrl(city) {
  return `https://2gis.kz/search/${encodeURIComponent(`Аптеки ${city}`)}`
}
