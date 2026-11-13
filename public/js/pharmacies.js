/*
 * Страница аптек: список, фильтры и карта. createPharmacies создаёт один
 * модуль для контейнера и возвращает update/destroy. Его переменные остаются
 * внутри функции, поэтому не конфликтуют с состоянием главной страницы.
 */
import { escapeHtml, icon } from './utils.js'
import { t, getLocale } from './i18n.js'
import { cityCenters, distanceKm, formatDistance, normalize } from './catalog.js'
import {
  fetchPharmacies,
  hasCoordinates,
  twoGisRouteUrl,
  twoGisSearchUrl,
} from './pharmacy-data.js'
import { pharmacyBrand } from './pharmacy-brands.js'

const text = (key, ...values) => escapeHtml(t(key, ...values))

// Проверяем протокол ссылок из источника: данные не должны запускать код.
function safeUrl(value) {
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) ? escapeHtml(url.href) : '#'
  } catch {
    return '#'
  }
}

// callbacks — функции главной страницы: выбрать город, запросить
// геопозицию и вернуться к описанию. Они связывают модули без общих переменных.
export function createPharmacies(container, callbacks = {}) {
  let city = null
  let position = null
  let geoState = ''
  let medicine = null
  let locale = getLocale()
  let data = null
  let error = ''
  let query = ''
  let only24 = false
  let nearby = false
  let visible = 30
  let selected = null
  let view = 'list'
  let request = null
  let requestKey = ''
  let map = null
  let destroyed = false
  const failedLogos = new Set()

  // Позицию далеко от выбранного города не используем как точку отсчёта.
  function hasLocalPosition() {
    return Boolean(position && distanceKm(position, cityCenters[city]) < 70)
  }

  function origin() {
    return hasLocalPosition() ? position : cityCenters[city]
  }

  // Поиск и переключатели отбирают уже загруженный список без нового fetch.
  function filteredItems() {
    return (data?.items || []).filter(
      (item) =>
        (!query || normalize(`${item.name} ${item.address}`).includes(normalize(query))) &&
        (!only24 || item.hours === '24/7') &&
        (!nearby || (item.distanceKm !== undefined && item.distanceKm <= 1)),
    )
  }

  function destroyMap() {
    map?.destroy()
    map = null
  }

  // HTML одной аптеки: адрес, телефон, реальный источник и ссылки на маршрут.
  // Внешние значения экранируются, URL отдельно проходят safeUrl.
  function row(item) {
    const brand = pharmacyBrand(item.name)
    const hasLogo = brand && !failedLogos.has(brand.logo)
    const located = hasCoordinates(item)
    const route = located
      ? twoGisRouteUrl(
          item,
          hasLocalPosition() ? { lat: position[0], lon: position[1] } : undefined,
        )
      : item.mapUrl
    return `<article class="real-pharmacy ${selected === item.id ? 'selected' : ''}" data-pharmacy-id="${escapeHtml(item.id)}">
      <button type="button" class="pharmacy-heading" data-pharmacy-action="select" data-id="${escapeHtml(item.id)}"><span class="pharmacy-letter ${hasLogo ? 'has-logo' : ''}" aria-hidden="true">${hasLogo ? `<img src="${escapeHtml(brand.logo)}" alt="" width="64" height="40" loading="lazy" data-pharmacy-logo="${escapeHtml(item.name[0] || '')}">` : escapeHtml(item.name[0] || '')}</span><span><strong>${escapeHtml(item.name)}</strong><span>${text(item.address)}</span></span>${icon('MapPin', 17)}</button>
      <div class="pharmacy-facts"><span>${item.hours ? text('Часы: {0}', item.hours) : text('Часы работы не указаны')}</span>${item.distanceKm !== undefined ? `<span>${escapeHtml(formatDistance(item.distanceKm, getLocale()))}</span>` : ''}${item.sourceKind === 'user-provided' ? `<span>${located ? text('Точка по адресу здания') : text('Точка пока не уточнена')}</span>` : ''}</div>
      <div class="pharmacy-row-actions">${item.phone ? `<a class="pharmacy-phone" href="tel:${escapeHtml(item.phone.split(/[;,]/)[0].replace(/[^+\d]/g, ''))}">${icon('Phone', 13)}${escapeHtml(item.phone)}</a>` : ''}<a href="${safeUrl(item.mapUrl)}" target="_blank" rel="noreferrer">${text('В 2ГИС')}${icon('ArrowUpRight', 14)}</a><a href="${safeUrl(route)}" target="_blank" rel="noreferrer">${located ? text('Маршрут') : text('Уточнить адрес')}${icon('ArrowUpRight', 14)}</a>${item.sourceKind === 'user-provided' ? `<span class="pharmacy-source">${text('Адрес из вашего списка')}</span>` : `<a class="pharmacy-source" href="${safeUrl(item.sourceUrl)}" target="_blank" rel="noreferrer">${text('Источник')}</a>`}</div>
    </article>`
  }

  // Постепенная выдача по 30 строк, чтобы большой справочник не перегружал DOM.
  function renderRows() {
    const items = filteredItems()
    const list = container.querySelector('.real-pharmacy-list')
    if (!list) return
    list.innerHTML = items.slice(0, visible).map(row).join('')
    let more = container.querySelector('[data-pharmacy-action="more"]')
    if (items.length > visible) {
      if (!more) {
        more = document.createElement('button')
        more.type = 'button'
        more.className = 'load-more'
        more.dataset.pharmacyAction = 'more'
        container.querySelector('.pharmacy-availability').before(more)
      }
      more.textContent = t('Показать ещё ') + Math.min(30, items.length - visible)
    } else more?.remove()
  }

  // Один ID связывает выбранную строку списка и маркер карты.
  // При необходимости раскрываем часть списка, в которой находится аптека.
  function selectPharmacy(id, scrollToMap = false) {
    selected = id
    const items = filteredItems()
    const index = items.findIndex((item) => item.id === id)
    if (index >= visible) {
      visible = index + 1
      renderRows()
    }
    for (const row of container.querySelectorAll('[data-pharmacy-id]')) {
      row.classList.toggle('selected', row.dataset.pharmacyId === id)
    }
    map?.select(id)
    if (scrollToMap && view === 'map') {
      container.querySelector('#real-pharmacy-map')?.scrollIntoView({ block: 'nearest' })
    }
  }

  // Обновляем результаты, оставляя поле поиска на месте: фокус и ввод
  // не теряются при наборе. Старая карта освобождается перед созданием новой.
  function renderResults() {
    destroyMap()
    const explorer = container.querySelector('.pharmacy-explorer')
    const marker = explorer?.querySelector('[data-pharmacy-results]')
    if (!marker) return
    while (marker.nextSibling) marker.nextSibling.remove()
    if (error) {
      explorer.insertAdjacentHTML(
        'beforeend',
        `<div class="detail-error" role="alert"><p>${text('Не удалось загрузить аптеки')}</p><button type="button" class="secondary-button" data-pharmacy-action="retry">${text('Повторить')}</button><a class="text-link" href="${twoGisSearchUrl(city)}" target="_blank" rel="noreferrer">${text('Поиск аптек в 2ГИС ↗')}</a></div>`,
      )
      return
    }
    if (!data) {
      explorer.insertAdjacentHTML(
        'beforeend',
        `<div class="catalog-message" role="status">${icon('LoaderCircle', 25)}<p>${text('Загружаем реальные аптеки города…')}</p></div>`,
      )
      return
    }
    const items = filteredItems()
    const localeTag = { ru: 'ru-RU', kk: 'kk-KZ', en: 'en-GB' }[getLocale()]
    const source =
      data.provider === 'mixed'
        ? text('Ваш список · координаты OpenStreetMap')
        : data.provider === '2gis'
          ? text('2ГИС')
          : 'OpenStreetMap'
    explorer.insertAdjacentHTML(
      'beforeend',
      `
      <div class="pharmacy-summary"><strong aria-live="polite">${items.length} ${items.length === data.total ? text('аптек в справочнике') : text('из {0} аптек', data.total)}</strong><a class="text-link" href="${twoGisSearchUrl(city)}" target="_blank" rel="noreferrer">${text('Проверить в 2ГИС')}${icon('ExternalLink', 13)}</a></div>
      <p class="pharmacy-coverage">${text('Источник: ')}${source}${text(' · снимок от ')}${escapeHtml(new Date(data.updatedAt).toLocaleDateString(localeTag))}${text('. Полнота списка действующих аптек не гарантируется.')}</p>
      <details class="pharmacy-provenance"><summary>${text('Подробнее о данных')}</summary><p>${data.provider === 'mixed' ? text('Названия и адреса добавлены из предоставленного списка. Точки соответствуют зданиям, вход и наличие аптеки уточняйте. Рейтинги и часы работы не переносились.') : text('Справочник из открытых данных. Данные могут быть неполными или устаревшими.')} ${text('Справочник не обновляется автоматически.')}${text(' Часы работы — по данным источника.')}</p></details>
      ${data.provider === 'mixed' ? `<p class="pharmacy-coverage">${text('На карте: {0}. Адресов без уточнённой точки: {1}.', items.filter(hasCoordinates).length, items.filter((item) => !hasCoordinates(item)).length)}</p>` : ''}
      ${view === 'map' ? `<div id="real-pharmacy-map" class="real-map" role="region" aria-label="${text('Карта аптек OpenStreetMap')}"></div>` : ''}
      <div class="real-pharmacy-list"></div>
      ${items.length ? '' : `<p class="detail-empty">${text('По этим фильтрам аптек нет. Попробуйте другой адрес или отключите фильтры.')}</p>`}
      <p class="pharmacy-availability">${text('Цены и наличие неизвестны — уточняйте в аптеке. Каталог товаров и справочник аптек загружаются из разных источников.')}</p>`,
    )
    renderRows()
    if (view === 'map') {
      map = createMap(
        container.querySelector('#real-pharmacy-map'),
        items,
        origin(),
        hasLocalPosition() ? position : null,
        (id) => selectPharmacy(id),
      )
      map?.select(selected)
    }
  }

  function render() {
    destroyMap()
    container.innerHTML = `<section class="pharmacies-page" aria-labelledby="pharmacies-title">
      <div class="page-heading"><div><span class="page-eyebrow">${text('Аптеки рядом')}</span><h1 id="pharmacies-title">${text('Ваш город. Ваша аптека.')}</h1><p>${text('Адреса, контакты и маршрут — в одном месте.')}</p></div><span class="page-city">${icon('MapPin', 18)}${text(city)}</span></div>
      <div class="pharmacy-explorer">
        ${medicine ? `<div class="pharmacy-context">${callbacks.onBack ? `<button type="button" class="text-link" data-pharmacy-action="back">${icon('ArrowLeft', 15)}${text('К описанию')}</button>` : ''}<strong>${escapeHtml(medicine.name)}</strong><span>${text('Наличие этого средства не подтверждено. Уточните его вместе с ценой в аптеке.')}</span></div>` : ''}
        <div class="location-strip"><div>${icon('MapPin', 17)}<button type="button" data-pharmacy-action="city">${text(city)}${text(' · сменить город')}</button></div><button type="button" data-pharmacy-action="locate">${icon('LocateFixed', 16)}${hasLocalPosition() ? text('Обновить геопозицию') : text('Определить геопозицию')}</button></div>
        <p class="geo-status" role="status">${text(geoState)}${text('. Расстояния по прямой ')}${hasLocalPosition() ? text('от вас') : text('от центра выбранного города')}.</p>
        <div class="pharmacy-search">${icon('Search', 17)}<input type="search" placeholder="${text('Название или адрес аптеки')}" aria-label="${text('Поиск аптеки по названию или адресу')}" value="${escapeHtml(query)}"></div>
        <div class="pharmacy-controls"><div class="filter-buttons"><button type="button" class="filter-chip ${only24 ? 'selected' : ''}" aria-pressed="${only24}" data-pharmacy-action="all-day">${text('Круглосуточно')}</button><button type="button" class="filter-chip ${nearby ? 'selected' : ''}" aria-pressed="${nearby}" data-pharmacy-action="nearby">${text('В пределах 1 км')}</button></div><div class="view-switch" role="group" aria-label="${text('Вид аптек')}"><button type="button" aria-pressed="${view === 'list'}" data-pharmacy-action="list">${text('Список')}</button><button type="button" aria-pressed="${view === 'map'}" data-pharmacy-action="map">${text('Карта')}</button></div></div>
        <template data-pharmacy-results></template>
      </div>
    </section>`
    renderResults()
  }

  // Новый запрос отменяет предыдущий. Проверка signal после await не даёт
  // позднему ответу старого города заменить актуальный список.
  async function load() {
    request?.abort()
    const controller = new AbortController()
    request = controller
    data = null
    error = ''
    renderResults()
    const [lat, lon] = origin()
    try {
      const result = await fetchPharmacies({ city, lat, lon }, controller.signal)
      if (controller.signal.aborted || destroyed) return
      data = result
    } catch (reason) {
      if (controller.signal.aborted || destroyed) return
      error = reason instanceof Error ? reason.message : 'Не удалось загрузить аптеки'
    }
    renderResults()
  }

  // Один обработчик читает data-pharmacy-action у нажатой кнопки.
  // Изменение фильтра обновляет состояние, затем результаты.
  function click(event) {
    const button = event.target.closest('[data-pharmacy-action]')
    if (!button || !container.contains(button)) return
    const action = button.dataset.pharmacyAction
    if (action === 'city') callbacks.onChooseCity?.()
    if (action === 'locate') callbacks.onLocate?.()
    if (action === 'back') callbacks.onBack?.(medicine)
    if (action === 'retry') load()
    if (action === 'select') selectPharmacy(button.dataset.id, true)
    if (action === 'more') {
      visible += 30
      renderRows()
    }
    if (action === 'all-day' || action === 'nearby') {
      if (action === 'all-day') only24 = !only24
      else nearby = !nearby
      const active = action === 'all-day' ? only24 : nearby
      button.classList.toggle('selected', active)
      button.setAttribute('aria-pressed', String(active))
      visible = 30
      renderResults()
    }
    if ((action === 'list' || action === 'map') && view !== action) {
      view = action
      for (const item of container.querySelectorAll('.view-switch button')) {
        item.setAttribute('aria-pressed', String(item.dataset.pharmacyAction === view))
      }
      renderResults()
    }
  }

  function input(event) {
    if (!event.target.matches('.pharmacy-search input')) return
    query = event.target.value
    visible = 30
    renderResults()
  }

  // Если логотип не загрузился, оставляем букву названия внутри той же рамки.
  function imageError(event) {
    const image = event.target
    if (!image.matches?.('[data-pharmacy-logo]')) return
    failedLogos.add(image.getAttribute('src'))
    const frame = image.parentElement
    frame.classList.remove('has-logo')
    frame.textContent = image.dataset.pharmacyLogo
  }

  container.addEventListener('click', click)
  container.addEventListener('input', input)
  container.addEventListener('error', imageError, true)

  return {
    // Главная страница передаёт новые город/координаты/товар. По requestKey
    // решаем, требуется ли новый запрос или достаточно обновить подписи.
    update(options) {
      if (destroyed) return
      const oldCity = city
      const oldPosition = position?.join(',')
      const oldGeoState = geoState
      const oldMedicine = medicine?.id
      const oldLocale = locale
      city = options.city ?? city ?? 'Кокшетау'
      if ('location' in options) position = options.location
      if ('geoState' in options) geoState = options.geoState
      if ('medicine' in options) medicine = options.medicine
      locale = getLocale()
      if (oldCity !== city) {
        selected = null
        if (city === 'Кокшетау') view = 'map'
      }
      const nextKey = `${city}:${origin().join(',')}`
      const reload = nextKey !== requestKey
      if (reload) {
        data = null
        error = ''
        requestKey = nextKey
      }
      if (
        oldCity !== city ||
        oldPosition !== position?.join(',') ||
        oldGeoState !== geoState ||
        oldMedicine !== medicine?.id ||
        oldLocale !== locale
      )
        render()
      if (reload) load()
      map?.resize()
    },
    // Снимаем слушатели, отменяем запрос и удаляем карту, чтобы они
    // не продолжали работу после удаления страницы.
    destroy() {
      destroyed = true
      request?.abort()
      destroyMap()
      container.removeEventListener('click', click)
      container.removeEventListener('input', input)
      container.removeEventListener('error', imageError, true)
      container.replaceChildren()
    },
  }
}

// Leaflet управляет только контейнером карты. Список аптек — обычный HTML.
function createMap(element, items, center, userLocation, onSelect) {
  const L = window.L
  if (!L) {
    element.textContent = t('Подготавливаем карту…')
    return null
  }
  const instance = L.map(element, {
    scrollWheelZoom: false,
    zoomAnimation: false,
    fadeAnimation: false,
    markerZoomAnimation: false,
  }).setView(center, 12)
  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  }).addTo(instance)
  const markers = new Map()
  // Группируем аптеки с одинаковыми координатами: одна точка может содержать
  // несколько организаций. В popup сохраняем каждую из них.
  const groups = new Map()
  const located = items.filter(hasCoordinates)
  let pendingFit = true
  let removed = false
  let selected = null
  for (const item of located) {
    const key = `${item.lat.toFixed(6)},${item.lon.toFixed(6)}`
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(item)
  }
  for (const entries of groups.values()) {
    const item = entries[0]
    const marker = L.circleMarker([item.lat, item.lon], {
      radius: entries.length > 1 ? 10 : 7,
      color: '#fff',
      weight: 2,
      fillColor: '#345fc7',
      fillOpacity: 0.9,
    }).addTo(instance)
    const label = document.createElement('span')
    label.textContent = entries.map((entry) => entry.name).join(' · ')
    const popup = document.createElement('div')
    popup.className = 'pharmacy-map-popup'
    for (const entry of entries) {
      const section = document.createElement('div')
      const button = document.createElement('button')
      button.type = 'button'
      button.textContent = entry.name
      button.addEventListener('click', () => onSelect(entry.id))
      const address = document.createElement('p')
      address.textContent = entry.address
      const link = document.createElement('a')
      const external = safeUrl(entry.mapUrl)
      // Для DOM-свойства href используем проверенный URL без HTML-экранирования.
      link.href = external === '#' ? '#' : entry.mapUrl
      link.target = '_blank'
      link.rel = 'noreferrer'
      link.textContent = t('В 2ГИС') + ' ↗'
      section.append(button, address, link)
      popup.append(section)
      markers.set(entry.id, marker)
    }
    marker
      .bindTooltip(label, { className: 'pharmacy-map-tooltip' })
      .bindPopup(popup, { maxWidth: 280 })
      .on('click', () => onSelect(entries[0].id))
  }
  if (userLocation) {
    L.circleMarker(userLocation, {
      radius: 9,
      color: '#fff',
      weight: 3,
      fillColor: '#e7804d',
      fillOpacity: 1,
    })
      .bindTooltip(t('Вы здесь'))
      .addTo(instance)
  }

  function select(id) {
    selected = id
    for (const marker of new Set(markers.values()))
      marker.setStyle({ fillColor: '#345fc7', radius: 7 })
    const marker = markers.get(id)
    if (!marker) return
    marker.setStyle({ fillColor: '#d36b37', radius: 10 })
    if (element.clientWidth && element.clientHeight) {
      instance.panTo(marker.getLatLng(), {
        animate: !window.matchMedia('(prefers-reduced-motion: reduce)').matches,
      })
      marker.openPopup()
    }
  }

  // Скрытая карта имеет нулевой размер. После появления просим Leaflet
  // пересчитать размер и только один раз подбираем охват всех точек.
  function resize() {
    if (removed || !element.clientWidth || !element.clientHeight) return
    instance.invalidateSize()
    if (pendingFit) {
      pendingFit = false
      if (located.length)
        instance.fitBounds(L.latLngBounds(located.map((item) => [item.lat, item.lon])), {
          padding: [25, 25],
          maxZoom: 14,
        })
      else instance.setView(center, 12)
      if (selected) select(selected)
    }
  }
  const observer = new ResizeObserver(resize)
  observer.observe(element)
  resize()
  return {
    select,
    resize,
    destroy() {
      removed = true
      observer.disconnect()
      instance.remove()
    },
  }
}
