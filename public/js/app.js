/*
 * Jinja2 уже прислал готовую страницу. Этот файл добавляет события браузера.
 * Поиск отправляет GET /ui/catalog: HTML карточек строит один серверный шаблон.
 * state хранит только состояние интерфейса, а не копию базы для фильтрации.
 */
import { cities, cityCenters, distanceKm, loadCatalog, parseCatalog } from './catalog.js'
import { keywordIntent } from './keywords.js'
import { t, getLocale, setLocale } from './i18n.js'
import { h, icon, medicineImage } from './utils.js'
import { createDialogs } from './dialogs.js'
import { createPharmacies } from './pharmacies.js'
import { createAssistant } from './assistant.js'
import { createCartActions } from './cart-actions.js'
import { enhanceForms } from './forms.js'
import { refreshCheckout, setCheckoutCity } from './checkout.js'

const $ = selector => document.querySelector(selector)
const languages = [{ id: 'ru', label: 'Русский', short: 'RU' }, { id: 'kk', label: 'Қазақша', short: 'ҚАЗ' }, { id: 'en', label: 'English', short: 'EN' }]
function saved(key, fallback) { try { return localStorage.getItem(key) ?? fallback } catch { return fallback } }
function save(key, value) { try { localStorage.setItem(key, value) } catch { /* Preferences are optional. */ } }
function readFavorites() { try { const items = JSON.parse(saved('iriy.favorites.v1', '[]')); return Array.isArray(items) ? [...new Set(items.filter(id => typeof id === 'string'))] : [] } catch { return [] } }
const initial = JSON.parse(document.querySelector('#iriy-state').textContent)
const state = {
  medicines: initial.items || [], catalogState: 'ready', query: initial.query || '', category: initial.category || 'all', sort: initial.sort || 'source', prescription: initial.prescription || 'all',
  photosOnly: initial.photosOnly || false, favoritesOnly: initial.favoritesOnly || false, favorites: readFavorites(), visible: 24, pageNumber: initial.pageNumber || 1,
  city: initial.city,
  location: null, geoState: 'Определяем местоположение…', pharmacyMedicine: initial.pharmacyMedicine,
  page: readPage(), chatOpen: location.hash === '#assistant'
}
const desktop = () => matchMedia('(min-width: 561px)').matches
const motion = () => matchMedia('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'
const text = (key, ...values) => h(t(key, ...values))
const medicineById = id => state.medicines.find(medicine => medicine.id === id)
const isFavorite = medicine => state.favorites.includes(medicine.id)
const commerce = { products: initial.shopProducts || {}, csrf: initial.csrf,
  userRole: initial.userRole, cartCount: initial.cartCount || 0,
  section: initial.commerceSection }
let commerceRevision = 0, latestCart = null
const dialogs = createDialogs({ onFavorite: toggleFavorite, onFind: openMap, isFavorite,
  getCommerce: () => commerce })
let pharmacies, assistant, toastTimer, searchActive = -1, searchFocused = false, shelfObserver

function updateCommerce(data) {
  if (Object.hasOwn(data, 'shopProducts')) commerce.products = data.shopProducts || {}
  if (Object.hasOwn(data, 'csrf')) commerce.csrf = data.csrf
  if (Object.hasOwn(data, 'userRole')) commerce.userRole = data.userRole
  if (Object.hasOwn(data, 'cartCount')) commerce.cartCount = data.cartCount || 0
  if (Object.hasOwn(data, 'commerceSection')) commerce.section = data.commerceSection
  document.querySelectorAll('form[data-cart-add] input[name="csrf"]').forEach(input => {
    input.value = commerce.csrf || ''
  })
}

function syncCartCount() {
  document.querySelectorAll('[data-cart-count]').forEach(node => {
    node.textContent = String(commerce.cartCount)
    node.hidden = !commerce.cartCount
  })
  document.querySelectorAll('[data-cart-summary]').forEach(node => {
    node.textContent = t('Товаров: {0}', commerce.cartCount)
  })
  document.querySelectorAll('.header-account-nav a[href="/cart"], .primary-site-nav a[href="/cart"], .commerce-cart-shortcut').forEach(link => {
    link.setAttribute('aria-label', t('Корзина, товаров: {0}', commerce.cartCount))
  })
}
const cartActions = createCartActions({
  getCommerce: () => commerce,
  onCartChanged: data => {
    commerceRevision += 1
    latestCart = data
    updateCommerce(data); renderNavigation(); syncCartCount()
  },
})
const forms = enhanceForms()

// Replacing an HTML template must not send keyboard focus back to the body.
function keepFocus(...roots) {
  const active = document.activeElement
  const root = roots.find(node => node?.contains(active))
  if (!root || active === root) return () => {}
  const attribute = ['id', 'data-prescription', 'data-favorite', 'data-open', 'data-find', 'data-action', 'data-category', 'data-scroll'].find(name => active.hasAttribute(name))
  if (!attribute) return () => {}
  const className = [...active.classList].find(name => !['active', 'selected', 'saved'].includes(name))
  const selector = `[${attribute}="${CSS.escape(active.getAttribute(attribute))}"]${className ? `.${CSS.escape(className)}` : ''}`
  const shelfLabel = active.closest('.category-shelf')?.getAttribute('aria-label')
  const oldCards = [...root.querySelectorAll('.medicine-card')]
  const cardIndex = active.dataset.action === 'more' ? oldCards.length : oldCards.indexOf(active.closest('.medicine-card'))
  return () => {
    if (active.isConnected) return
    const scope = shelfLabel ? root.querySelector(`.category-shelf[aria-label="${CSS.escape(shelfLabel)}"]`) || root : root
    let replacement = scope.querySelector(selector)
    if (!replacement && cardIndex >= 0) {
      const cards = [...root.querySelectorAll('.medicine-card')]
      replacement = cards[Math.min(cardIndex, cards.length - 1)]?.querySelector('button')
    }
    replacement ||= root.querySelector('button:not([disabled]), [tabindex="0"], input, select')
    replacement?.focus({ preventScroll: true })
  }
}

// Сохраняем только объекты, нужные открытым карточкам и чату.
function cacheMedicines(items) {
  const cache = new Map(state.medicines.map(item => [item.id, item]))
  // JSON из базы может содержать null: общая проверка приводит строки к "".
  for (const item of parseCatalog(items)) { cache.set(item.id, item); medicineImage(item) }
  state.medicines = [...cache.values()]
  document.querySelectorAll('[data-art]').forEach(node => {
    const medicine = cache.get(node.dataset.art)
    if (medicine) node.outerHTML = medicineImage(medicine)
  })
  // Ошибка фото могла произойти до запуска модуля.
  document.querySelectorAll('img[data-medicine-image]').forEach(image => {
    if (image.complete && !image.naturalWidth) image.dispatchEvent(new Event('error'))
  })
}
function queryParams() {
  const params = new URLSearchParams({ q: state.query, category: state.category,
    prescription: state.prescription, photos_only: state.photosOnly, sort: state.sort,
    page: state.pageNumber, city: state.city, lang: getLocale() })
  if (state.favoritesOnly) params.set('favorites', state.favorites.join(','))
  return params
}
let catalogRequest, suggestionRequest, searchTimer, suggestionItems = []
function watchShelves() {
  shelfObserver?.disconnect()
  shelfObserver = new ResizeObserver(syncShelves)
  document.querySelectorAll('.shelf-track').forEach(track => {
    track.addEventListener('scroll', syncShelves, { passive: true })
    shelfObserver.observe(track)
  })
  syncShelves()
}
async function renderCatalog(append = false) {
  if (!$('#results')) { location.href = '/?' + queryParams(); return }
  const requestCartRevision = commerceRevision
  catalogRequest?.abort()
  const controller = new AbortController()
  catalogRequest = controller
  const restoreFocus = keepFocus($('.categories'), $('#results'))
  $('#results').setAttribute('aria-busy', 'true')
  try {
    const response = await fetch('/ui/catalog?' + queryParams(), { signal: controller.signal })
    if (!response.ok) throw new Error('catalog')
    const documentFragment = new DOMParser().parseFromString(await response.text(), 'text/html')
    if (controller.signal.aborted) return
    const result = documentFragment.querySelector('#results')
    const data = JSON.parse(result.querySelector('.catalog-data').textContent)
    updateCommerce(requestCartRevision === commerceRevision ? data : { ...data, cartCount: commerce.cartCount })
    if (append && $('#results .medicine-grid')) {
      const grid = $('#results .medicine-grid')
      const nextGrid = result.querySelector('.medicine-grid')
      for (const card of [...nextGrid.children]) grid.append(card)
      const view = $('#results .catalog-grid-view')
      view.querySelector('.load-more')?.remove()
      view.querySelector('.catalog-total')?.remove()
      for (const node of result.querySelector('.catalog-grid-view').children) {
        if (!node.classList.contains('medicine-grid')) view.append(node.cloneNode(true))
      }
    } else {
      $('.categories').innerHTML = documentFragment.querySelector('.categories').innerHTML
      $('#results').innerHTML = result.innerHTML
    }
    cacheMedicines(data.items)
    syncFavorites(); watchShelves(); renderNavigation(); syncCartCount(); restoreFocus()
    if (requestCartRevision !== commerceRevision && latestCart) cartActions.reconcile(latestCart)
    if (state.page === 'home') history.replaceState({}, '', '/?' + queryParams() + '#results')
  } catch (error) {
    if (error.name !== 'AbortError') toast(t('Не удалось загрузить каталог'))
  } finally {
    if (catalogRequest === controller) $('#results')?.removeAttribute('aria-busy')
  }
}
function syncFavorites() {
  document.querySelectorAll('.favorite-button[data-favorite]').forEach(button => {
    const medicine = medicineById(button.dataset.favorite)
    if (!medicine) return
    const favorite = isFavorite(medicine)
    button.classList.toggle('saved', favorite)
    button.setAttribute('aria-pressed', String(favorite))
    button.setAttribute('aria-label', t('{0}: {1}', t(favorite ? 'Удалить из избранного' : 'В избранное'), medicine.name))
    button.innerHTML = icon('Heart', 19, `stroke-width="1.6" fill="${favorite ? 'currentColor' : 'none'}"`)
  })
}
async function fetchSuggestions() {
  suggestionRequest?.abort()
  suggestionItems = []
  if (!state.query.trim()) { renderSuggestions(); return }
  const controller = new AbortController()
  suggestionRequest = controller
  try {
    const response = await fetch('/ui/suggestions?q=' + encodeURIComponent(state.query), { signal: controller.signal })
    if (!response.ok) throw new Error('suggestions')
    const result = await response.json()
    if (controller.signal.aborted) return
    suggestionItems = result.items
    cacheMedicines(suggestionItems)
    renderSuggestions()
  } catch (error) { if (error.name !== 'AbortError') renderSuggestions() }
}
function syncShelves() {
  document.querySelectorAll('.category-shelf').forEach(shelf => {
    const track = shelf.querySelector('.shelf-track')
    shelf.querySelector('[data-scroll="-1"]').disabled = track.scrollLeft <= 2
    shelf.querySelector('[data-scroll="1"]').disabled = track.scrollLeft + track.clientWidth >= track.scrollWidth - 2
  })
}
function renderNavigation() {
  const restoreFocus = keepFocus($('.mobile-nav'))
  const homeActive = state.page === 'home' && !state.favoritesOnly
  const favorite = $('.favorite-nav')
  favorite.classList.toggle('active', state.favoritesOnly)
  favorite.setAttribute('aria-pressed', state.favoritesOnly)
  favorite.setAttribute('aria-label', t('Избранное: {0}', state.favorites.length))
  favorite.innerHTML = `${icon('Heart', 21)}<span>${text('Избранное')}</span>${state.favorites.length ? `<b>${state.favorites.length}</b>` : ''}`
  for (const link of document.querySelectorAll('.primary-site-nav > a')) {
    const href = link.getAttribute('href')
    const active = href === '/' ? homeActive
      : href === '/pharmacies' ? state.page === 'pharmacies'
      : link.dataset.action === 'favorites' ? state.favoritesOnly && state.page === 'home'
      : null
    if (active === null) continue
    link.classList.toggle('active', active)
    if (active) link.setAttribute('aria-current', 'page')
    else link.removeAttribute('aria-current')
  }
  const section = state.page === 'assistant' ? '' : commerce.section
  const catalogActive = ['catalog', 'product'].includes(section)
  const accountActive = ['account', 'orders', 'admin', 'login', 'register'].includes(section)
  $('.mobile-nav').innerHTML = [
    { action: 'home', glyph: 'Home', label: 'Главная', active: homeActive },
    { href: '/catalog', glyph: 'LayoutGrid', label: 'Каталог', active: catalogActive },
    { href: '/cart', glyph: 'ShoppingCart', label: 'Корзина', active: ['cart', 'checkout'].includes(section), badge: commerce.cartCount },
    { action: 'assistant-page', glyph: 'MessageCircle', label: 'Ассистент', active: state.page === 'assistant' },
    { href: '/account', glyph: 'UserRound', label: 'Кабинет', active: accountActive },
  ].map(({ action, href, glyph, label, active, badge }) => {
    const tag = href ? 'a' : 'button'
      return `<${tag} ${href ? `href="${href}"` : `type="button" data-action="${action}"`} class="${active ? 'active' : ''}" ${active ? 'aria-current="page"' : ''}><span>${icon(glyph, 21)}${badge ? `<b data-cart-count>${badge}</b>` : ''}</span>${text(label)}</${tag}>`
  }).join('')
  restoreFocus()
}
function fitChatViewport() {
  const viewport = window.visualViewport
  if (!viewport || desktop() || state.page !== 'assistant' || viewport.scale !== 1) return
  const style = $('.app-shell').style
  style.setProperty('--chat-viewport-height', viewport.height + 'px')
  style.setProperty('--chat-viewport-top', viewport.offsetTop + 'px')
}
function renderPage() {
  const page = desktop() && state.page === 'assistant' ? 'home' : state.page
  $('.app-shell').dataset.page = page
  if ($('#home-page')) $('#home-page').hidden = page !== 'home'
  if ($('#pharmacies-page')) $('#pharmacies-page').hidden = page !== 'pharmacies'
  $('main').classList.toggle('assistant-main', page === 'assistant')
  $('main').hidden = page === 'assistant'
  fitChatViewport()
  const skip = $('.skip-link')
  const inCatalog = page === 'home' && $('#results')
  skip.href = inCatalog ? '#results' : page === 'assistant' ? '#iriy-assistant-widget' : '#main-content'
  skip.textContent = t(inCatalog ? 'Перейти к лекарствам' : 'Перейти к содержимому')
  const surface = $('#iriy-assistant-widget')
  surface.hidden = desktop() ? !state.chatOpen : state.page !== 'assistant'
  if (desktop()) { surface.setAttribute('role', 'dialog'); surface.setAttribute('aria-modal', 'false'); surface.setAttribute('aria-label', t('Чат с ассистентом Ирий')) }
  else { surface.removeAttribute('role'); surface.removeAttribute('aria-modal'); surface.removeAttribute('aria-label') }
  $('.assistant-launcher').innerHTML = `${icon(state.chatOpen ? 'X' : 'MessageCircle', state.chatOpen ? 25 : 27, state.chatOpen ? '' : 'stroke-width="1.8"')}<span>${text('Ассистент Ирий')}</span>`
  $('.assistant-launcher').setAttribute('aria-expanded', state.chatOpen)
  renderNavigation()
  if (page === 'pharmacies') updatePharmacies()
}
function updatePharmacies() { pharmacies?.update({ city: state.city, location: state.location, geoState: state.geoState, medicine: state.pharmacyMedicine }) }
function readPage() { if (location.hash === '#assistant') return 'assistant'; if (location.hash === '#pharmacies' || location.pathname === '/pharmacies') return 'pharmacies'; return initial.page || 'home' }
function navigate(page) {
  if (!$('#home-page') && page !== 'assistant') { location.href = page === 'pharmacies' ? '/pharmacies' : '/?' + queryParams(); return }
  document.activeElement?.blur()
  dialogs.close()
  state.page = page
  if (page === 'assistant') state.chatOpen = true
  history.pushState({}, '', page === 'pharmacies' ? '/pharmacies' : page === 'assistant' ? '/#assistant' : '/?' + queryParams())
  renderPage()
  window.scrollTo({ top: 0, behavior: 'instant' })
}
function resultsScroll() { navigate('home'); requestAnimationFrame(() => $('#results')?.scrollIntoView({ behavior: motion(), block: 'start' })) }
function reset() { Object.assign(state, { query: '', category: 'all', prescription: 'all', photosOnly: false, favoritesOnly: false, sort: 'source', visible: 24, pageNumber: 1 }); $('#medicine-search').value = ''; renderCatalog(); renderSuggestions() }
function search(query) { if (query !== undefined) state.query = query; state.category = 'all'; state.favoritesOnly = false; state.visible = 24; state.pageNumber = 1; $('#medicine-search').value = state.query; searchFocused = false; renderCatalog(); renderSuggestions(); resultsScroll() }
function chooseCategory(category) { state.category = category; state.query = ''; state.favoritesOnly = false; state.visible = 24; state.pageNumber = 1; $('#medicine-search').value = ''; renderCatalog(); renderSuggestions(); resultsScroll() }
function openMap(medicine) { state.pharmacyMedicine = medicine; navigate('pharmacies') }
function closeChat() { state.chatOpen = false; renderPage(); $('.assistant-launcher').focus({ preventScroll: true }) }
function toggleFavorite(medicine) {
  if (!medicine) return
  const exists = isFavorite(medicine)
  state.favorites = exists ? state.favorites.filter(id => id !== medicine.id) : [...state.favorites, medicine.id]
  save('iriy.favorites.v1', JSON.stringify(state.favorites))
  if (state.favoritesOnly) renderCatalog(); else syncFavorites()
  renderNavigation()
  dialogs.refresh(); assistant?.refresh()
  toast(t(exists ? 'Удалено из избранного' : 'Сохранено в избранное'))
}
function toast(message) {
  clearTimeout(toastTimer)
  $('.toast-region').innerHTML = `<div class="toast">${icon('Check', 17)}${h(message)}<button data-action="hide-toast" aria-label="${text('Скрыть уведомление')}">${icon('X', 16)}</button></div>`
  if (motion() !== 'instant') $('.toast').animate([{ opacity: 0, transform: 'translateY(10px)' }, { opacity: 1, transform: 'translateY(0)' }], { duration: 180, easing: 'ease-out' })
  toastTimer = setTimeout(hideToast, 2400)
}
function hideToast() {
  const toast = $('.toast')
  if (!toast) return
  if (motion() === 'instant') toast.remove()
  else toast.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 180 }).finished.then(() => toast.remove())
}
function chooseCity() {
  dialogs.openCity(state.city, city => { state.city = city; save('iriy.city.v1', city); setCookie('iriy_city', city); $('.city-button span').textContent = t(city); updatePharmacies(); setCheckoutCity(city); toast(t('Город: {0}', t(city))) })
}
function locate() {
  if (!navigator.geolocation) { state.geoState = 'Выберите город вручную'; updatePharmacies(); return }
  state.geoState = 'Определяем местоположение…'; updatePharmacies()
  navigator.geolocation.getCurrentPosition(position => {
    state.location = [position.coords.latitude, position.coords.longitude]
    const closest = [...cities].sort((a, b) => distanceKm(state.location, cityCenters[a]) - distanceKm(state.location, cityCenters[b]))[0]
    if (distanceKm(state.location, cityCenters[closest]) < 70) { state.city = closest; state.geoState = 'Местоположение определено'; save('iriy.city.v1', closest); setCookie('iriy_city', closest); $('.city-button span').textContent = t(closest) }
    else state.geoState = 'Местоположение получено. Выберите нужный город'
    updatePharmacies()
  }, error => { state.geoState = error.code === 1 ? 'Доступ к геопозиции отключён — выбран город вручную' : 'Не удалось определить геопозицию — выберите город'; updatePharmacies() }, { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 })
}

function suggestions() { return state.query.trim() ? suggestionItems : [] }
function renderSuggestions() {
  const input = $('#medicine-search'), expanded = searchFocused && !!state.query.trim(), items = suggestions(), intent = keywordIntent(state.query)
  $('.suggestion-panel')?.remove()
  $('.search-clear').hidden = !state.query
  input.setAttribute('aria-expanded', expanded)
  if (expanded && searchActive >= 0) input.setAttribute('aria-activedescendant', `suggestion-${searchActive}`)
  else input.removeAttribute('aria-activedescendant')
  if (!expanded) return
  $('.search-box').insertAdjacentHTML('beforeend', `<div class="suggestion-panel"><div class="suggestion-label">${intent ? text('По теме: {0}', intent.labels.map(label => t(label)).join(', ')) : text('Найдено в каталоге')}</div><ul id="search-suggestions" role="listbox" aria-label="${text('Подсказки поиска')}">${items.map((medicine, index) => `<li id="suggestion-${index}" data-suggestion="${h(medicine.id)}" role="option" aria-selected="${index === searchActive}" class="${index === searchActive ? 'is-active' : ''}"><span><strong>${h(medicine.name)}</strong><small>${h(intent?.productIds.has(medicine.id) ? intent.labels.map(label => t(label)).join(' · ') : medicine.subtitle)}</small></span><span class="suggestion-price">${text('О средстве')}${icon('ArrowUpLeft', 16)}</span></li>`).join('')}</ul>${!items.length ? `<p class="search-no-results">${text('Ничего не нашли. Попробуйте другое название или действующее вещество.')}</p>` : ''}${intent && items.length ? `<p class="symptom-search-note">${text('Справочные совпадения, не назначение. Выбор и ограничения уточните у фармацевта.')}</p>` : ''}${items.length ? `<button class="suggestion-all" type="button" data-action="search-all">${text('Все результаты по запросу «')}${h(state.query.trim())}»${icon('ArrowUpLeft', 14)}</button>` : ''}<div class="suggestion-footer"><span>${text('↑ ↓ выбрать')}</span><span>${text('Enter открыть')}</span><span>${text('Esc закрыть')}</span></div></div>`)
}
function renderLanguage(open = false) {
  $('.language-picker').innerHTML = `<button type="button" class="language-trigger" data-action="language" aria-label="${text('Язык интерфейса')}: ${languages.find(language => language.id === getLocale()).short}" aria-haspopup="menu" aria-expanded="${open}" ${open ? 'aria-controls="language-menu"' : ''}>${icon('Globe2', 16)}<span>${languages.find(language => language.id === getLocale()).short}</span>${icon('ChevronDown', 11)}</button>${open ? `<div id="language-menu" class="language-menu" role="menu" aria-label="${text('Язык интерфейса')}">${languages.map(language => `<button type="button" role="menuitemradio" aria-checked="${getLocale() === language.id}" tabindex="-1" lang="${language.id}" data-locale="${language.id}"><span>${language.label}</span><small>${language.short}</small>${getLocale() === language.id ? icon('Check', 15) : ''}</button>`).join('')}</div>` : ''}`
  if (open) $(`[data-locale="${getLocale()}"]`).focus({ preventScroll: true })
}
function setCookie(name, value) {
  document.cookie = `${name}=${encodeURIComponent(value)}; Path=/; Max-Age=31536000; SameSite=Lax`
}
async function changeLanguage(locale) {
  try {
    if (await setLocale(locale) === false) return
    setCookie('iriy_locale', locale)
    const url = new URL(location.href)
    url.searchParams.set('lang', locale)
    const requestCartRevision = commerceRevision
    const response = await fetch(url)
    if (!response.ok) throw new Error('translation')
    const next = new DOMParser().parseFromString(await response.text(), 'text/html')
    if (getLocale() !== locale) return
    const nextState = JSON.parse(next.querySelector('#iriy-state').textContent)
    updateCommerce(requestCartRevision === commerceRevision ? nextState : { ...nextState, cartCount: commerce.cartCount })
    // Общий чат остаётся тем же DOM-узлом и сохраняет сообщения.
    $('.site-header').replaceWith(next.querySelector('.site-header'))
    if (state.page === 'study') {
      // Переводим и учебные страницы, сохраняя ещё не отправленный ввод.
      const drafts = [...$('main').querySelectorAll('form')].map(form => ({
        action: form.getAttribute('action'),
        fields: [...form.querySelectorAll('input:not([type="hidden"]), textarea, select')].map(field => ({
          key: field.id || field.name, value: field.value, checked: field.checked
        }))
      }))
      $('main').innerHTML = next.querySelector('main').innerHTML
      for (const form of $('main').querySelectorAll('form')) {
        const draft = drafts.find(item => item.action === form.getAttribute('action'))
        if (!draft) continue
        for (const field of form.querySelectorAll('input:not([type="hidden"]), textarea, select')) {
          const saved = draft.fields.find(item => item.key === (field.id || field.name))
          if (!saved) continue
          field.value = saved.value
          if (field.type === 'checkbox' || field.type === 'radio') field.checked = saved.checked
        }
      }
    } else {
      pharmacies?.destroy(); pharmacies = null
      $('main').innerHTML = next.querySelector('main').innerHTML
      cacheMedicines(nextState.items)
      mountPharmacies(); watchShelves()
    }
    bindSearch(); renderLanguage(); renderPage(); syncFavorites(); syncCartCount(); cartActions.refresh(); forms.refresh()
    if (requestCartRevision !== commerceRevision && latestCart) cartActions.reconcile(latestCart)
    assistant.refresh(); dialogs.refresh(); refreshCheckout()
    history.replaceState({}, '', url)
    $('.language-trigger').focus({ preventScroll: true })
  } catch { toast(t('Не удалось загрузить перевод')) }
}
function bindSearch() {
  const input = $('#medicine-search'), form = $('.search-box')
  input.value = state.query
  input.addEventListener('input', () => {
    state.query = input.value
    state.pageNumber = 1
    searchFocused = true
    searchActive = -1
    suggestionItems = []
    catalogRequest?.abort()
    suggestionRequest?.abort()
    clearTimeout(searchTimer)
    searchTimer = setTimeout(() => { if (state.page === 'home') renderCatalog(); fetchSuggestions() }, 180)
    renderSuggestions()
  })
  input.addEventListener('focus', () => { searchFocused = true; renderSuggestions() })
  form.addEventListener('focusout', event => { if (!form.contains(event.relatedTarget)) { searchFocused = false; searchActive = -1; renderSuggestions() } })
  form.addEventListener('mousedown', event => { if (event.target.closest('[data-suggestion]')) event.preventDefault() })
  input.addEventListener('keydown', event => {
    const items = suggestions()
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); searchFocused = false; searchActive = -1; renderSuggestions() }
    if (['ArrowDown', 'ArrowUp'].includes(event.key) && items.length) { event.preventDefault(); searchFocused = true; searchActive = event.key === 'ArrowDown' ? (searchActive + 1) % items.length : searchActive <= 0 ? items.length - 1 : searchActive - 1; renderSuggestions() }
  })
  form.addEventListener('submit', event => { event.preventDefault(); const item = suggestions()[searchActive]; if (searchFocused && item) dialogs.openMedicine(item); else search(); searchFocused = false; searchActive = -1; renderSuggestions() })
}
function mountPharmacies() {
  if (!$('#pharmacies-page')) return
  pharmacies = createPharmacies($('#pharmacies-page'), { onChooseCity: chooseCity, onLocate: locate, onClearLocation: () => { state.location = null; updatePharmacies() }, onBack: () => state.pharmacyMedicine && dialogs.openMedicine(state.pharmacyMedicine) })
}
async function fetchCatalog() {
  // Полный список нужен только для карточек ранее упомянутых в чате ID.
  // Поиск и фильтры основной страницы всегда выполняет SQLite на сервере.
  try { cacheMedicines(await loadCatalog()); state.catalogState = 'ready' }
  catch { if (!state.medicines.length) state.catalogState = 'error' }
  assistant.refresh()
}

document.addEventListener('click', event => {
  const button = event.target.closest('button, a[data-action], a[data-open], a[data-find], a[data-category], a[data-query], [data-suggestion], .skip-link')
  if (!button || button.closest('dialog, #iriy-assistant-widget, #pharmacies-page')) return
  if (button.matches('a') && (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)) return
  if (button.matches('a[data-action], a[data-open], a[data-find], a[data-category], a[data-query], [data-prescription]')) event.preventDefault()
  if (button.dataset.open) dialogs.openMedicine(medicineById(button.dataset.open))
  else if (button.dataset.favorite) toggleFavorite(medicineById(button.dataset.favorite))
  else if (button.dataset.find) openMap(medicineById(button.dataset.find))
  else if (button.dataset.suggestion) { dialogs.openMedicine(medicineById(button.dataset.suggestion)); searchFocused = false; renderSuggestions() }
  else if (button.dataset.category) chooseCategory(button.dataset.category)
  else if (button.dataset.query) search(button.dataset.query)
  else if (button.dataset.locale) void changeLanguage(button.dataset.locale)
  else if (button.dataset.prescription) { state.prescription = button.dataset.prescription; state.visible = 24; state.pageNumber = 1; renderCatalog() }
  else if (button.dataset.scroll) { const track = button.closest('.category-shelf').querySelector('.shelf-track'); track.scrollBy({ left: Number(button.dataset.scroll) * Math.max(240, track.clientWidth - 80), behavior: motion() }) }
  else switch (button.dataset.action) {
    case 'home': reset(); navigate('home'); break
    case 'all': reset(); resultsScroll(); break
    case 'skip': {
      const target = document.getElementById(button.hash.slice(1))
      target?.focus({ preventScroll: true })
      target?.scrollIntoView({ block: 'start', behavior: 'instant' })
      break
    }
    case 'map': openMap(); break
    case 'city': chooseCity(); break
    case 'photos': state.photosOnly = !state.photosOnly; state.visible = 24; state.pageNumber = 1; renderCatalog(); break
    case 'more': state.pageNumber += 1; renderCatalog(true); break
    case 'reset': reset(); break
    case 'reload-catalog': void renderCatalog(); break
    case 'clear-search': state.query = ''; state.pageNumber = 1; $('#medicine-search').value = ''; searchActive = -1; suggestionRequest?.abort(); suggestionItems = []; if (state.page === 'home') renderCatalog(); renderSuggestions(); $('#medicine-search').focus(); break
    case 'search-all': search(); $('#medicine-search').blur(); break
    case 'favorites': state.favoritesOnly = state.page === 'home' ? !state.favoritesOnly : true; Object.assign(state, { query: '', category: 'all', prescription: 'all', photosOnly: false, visible: 24, pageNumber: 1 }); $('#medicine-search').value = ''; renderCatalog(); resultsScroll(); break
    case 'chat': if (state.chatOpen) closeChat(); else { state.chatOpen = true; renderPage(); $('.chat-close')?.focus({ preventScroll: true }) }; break
    case 'assistant-page': navigate('assistant'); break
    case 'language': renderLanguage(button.getAttribute('aria-expanded') !== 'true'); break
    case 'hide-toast': hideToast(); break
  }
})
document.addEventListener('change', event => { if (event.target.id === 'catalog-sort') { state.sort = event.target.value; state.pageNumber = 1; renderCatalog() } })
document.addEventListener('pointerdown', event => {
  if (!event.target.closest('.language-picker') && $('.language-menu')) renderLanguage()
})
document.addEventListener('keydown', event => {
  if (event.key === '/' && !['INPUT', 'TEXTAREA', 'SELECT'].includes(event.target.tagName) && !$('dialog[open]')) { event.preventDefault(); $('#medicine-search').focus() }
  const menu = event.target.closest('.language-menu')
  if (menu) {
    const buttons = [...menu.querySelectorAll('button')], index = buttons.indexOf(event.target.closest('button'))
    const next = event.key === 'ArrowDown' ? (index + 1) % 3 : event.key === 'ArrowUp' ? (index + 2) % 3 : event.key === 'Home' ? 0 : event.key === 'End' ? 2 : null
    if (next !== null) { event.preventDefault(); buttons[next].focus() }
    if (event.key === 'Escape' || event.key === 'Tab') { renderLanguage(); $('.language-trigger').focus(); if (event.key === 'Escape') event.preventDefault() }
  } else if (event.target.closest('.language-trigger') && ['ArrowDown', 'ArrowUp'].includes(event.key)) { event.preventDefault(); renderLanguage(true) }
  else if (event.key === 'Escape' && desktop() && state.chatOpen && !$('dialog[open]')) closeChat()
})
window.addEventListener('hashchange', () => { state.page = readPage(); if (state.page === 'assistant') state.chatOpen = true; renderPage() })
matchMedia('(min-width: 561px)').addEventListener('change', () => { if (desktop() && state.page === 'assistant') state.chatOpen = true; renderPage(); assistant.refresh() })
matchMedia('(min-width: 769px)').addEventListener('change', syncShelves)

// SSR-cookie имеет приоритет. При первом открытии переносим старые настройки.
const oldLocale = saved('iriy.locale.v1', initial.locale)
const oldCity = saved('iriy.city.v1', initial.city)
const migrated = saved('iriy.ssr-preferences.v1', '')
try { await setLocale(initial.locale) } catch { await setLocale('ru') }
setCookie('iriy_locale', getLocale()); setCookie('iriy_city', state.city)
cacheMedicines(initial.items || [])
bindSearch(); renderLanguage(); mountPharmacies(); watchShelves(); syncFavorites(); refreshCheckout()
assistant = createAssistant($('#iriy-assistant-widget'), {
  onFavorite: toggleFavorite, onOpen: medicine => dialogs.openMedicine(medicine),
  onFind: medicine => { openMap(medicine); if (desktop()) closeChat() }, onClose: closeChat,
  isFavorite, getMedicines: () => state.medicines, getCatalogState: () => state.catalogState,
})
renderPage(); syncCartCount(); void fetchCatalog(); locate()
if (!migrated) {
  save('iriy.ssr-preferences.v1', '1')
  if (cities.includes(oldCity) && oldCity !== state.city) {
    state.city = oldCity; save('iriy.city.v1', oldCity); setCookie('iriy_city', oldCity)
    $('.city-button span').textContent = t(oldCity); updatePharmacies()
  }
  if (['ru', 'kk', 'en'].includes(oldLocale) && oldLocale !== initial.locale) void changeLanguage(oldLocale)
}
window.addEventListener('popstate', () => { state.page = readPage(); renderPage() })
window.visualViewport?.addEventListener('resize', fitChatViewport)
window.visualViewport?.addEventListener('scroll', fitChatViewport)
