/*
 * Карточка «О средстве»: описание, инструкция, источник и переход к аптекам.
 * createDetails отвечает только за содержимое; оболочку dialog создаёт dialogs.js.
 * Базовые данные каталога доступны даже при ошибке подробной инструкции.
 */
import { escapeHtml as h, icon, medicineImage } from './utils.js'
import { t } from './i18n.js'
import { purchasePanel } from './commerce.js'

const tabs = [
  { id: 'description', label: 'Описание' },
  { id: 'instruction', label: 'Инструкция' },
  { id: 'where', label: 'Где найти' },
]
const tr = (key, ...values) => h(t(key, ...values))

// Внешняя ссылка должна быть HTTP(S) без логина и пароля.
// Это отдельная проверка URL: HTML-экранирование само по себе недостаточно.
function externalUrl(value) {
  if (!value) return ''
  try {
    const url = new URL(value)
    return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password
      ? url.href
      : ''
  } catch {
    return ''
  }
}

function readText(value) {
  return typeof value === 'string' ? value.trim() : ''
}

// Проверяем данные API перед показом. HTML из инструкции никогда не выполняется.
function readDetails(value, fallbackUrl, fallbackName) {
  if (!value || typeof value !== 'object' || Array.isArray(value))
    throw new Error('Invalid details response')
  const details = {
    description: readText(value.description),
    ingredient: readText(value.ingredient),
    manufacturer: readText(value.manufacturer),
    instructionUrl: externalUrl(value.instructionUrl),
    sourceUrl: externalUrl(value.sourceUrl) || fallbackUrl,
    sourceName: readText(value.sourceName) || fallbackName,
    sections: Array.isArray(value.sections)
      ? value.sections
          .filter(
            (section) =>
              section &&
              typeof section === 'object' &&
              readText(section.title) &&
              readText(section.text),
          )
          .map((section) => ({ title: readText(section.title), text: readText(section.text) }))
      : [],
  }
  if (typeof value.rx === 'boolean' || value.rx === null) details.rx = value.rx
  return details
}

// Разбиваем обычный текст на абзацы. Каждый абзац экранируется;
// HTML или скрипты из внешней инструкции не исполняются.
function paragraphs(text) {
  return text
    .split(/\n\s*\n/)
    .filter(Boolean)
    .map((paragraph) => `<p translate="no">${h(paragraph)}</p>`)
    .join('')
}

// Состояние одной открытой карточки: вкладка, загрузка и запрос.
// Новая карточка создаёт новый экземпляр; dispose освобождает старый.
export function createDetails(container, medicine, { onFavorite, onFind, isFavorite, getCommerce = () => ({}) }) {
  let activeTab = 'description'
  let focusedTab = 'description'
  let status = 'idle'
  let details = null
  let controller = null
  let timeout = null
  let disposed = false
  const id = 'medicine-detail'
  const catalogSource = externalUrl(medicine.sourceUrl)
  const catalogDescription = readText(medicine.description)
  const sourceLabel =
    readText(medicine.sourceName) || (catalogSource ? new URL(catalogSource).hostname : 'источник')

  function favoriteButton() {
    const favorite = isFavorite(medicine)
    return `<button class="icon-button detail-favorite" data-detail-action="favorite" aria-label="${tr('{0} {1} {2}', t(favorite ? 'Убрать' : 'Добавить'), medicine.name, t(favorite ? 'из избранного' : 'в избранное'))}" aria-pressed="${favorite}">${icon('Heart', 22, `fill="${favorite ? 'currentColor' : 'none'}" aria-hidden="true"`)}</button>`
  }

  // Объединяем сведения API с исходной карточкой. Неизвестная рецептурность
  // остаётся неизвестной. При обновлении сохраняем прокрутку и фокус.
  function render() {
    if (disposed) return
    const dialog = container.closest('dialog')
    const scrollTop = dialog?.scrollTop || 0
    const focused = container.contains(document.activeElement) ? document.activeElement : null
    const focusedId = focused?.id
    const focusedAction = focused?.dataset.detailAction
    const description = details?.description || catalogDescription
    const ingredient = details?.ingredient || medicine.ingredient
    const manufacturer = details?.manufacturer || medicine.manufacturer
    const rx = details && Object.hasOwn(details, 'rx') ? details.rx : medicine.rx
    const rxText =
      rx === true ? 'По рецепту' : rx === false ? 'Без рецепта' : 'Рецептурность уточняется'
    const rxClass = rx === true ? 'prescription' : rx === false ? 'otc' : 'unknown'
    const sourceUrl = externalUrl(details?.sourceUrl) || catalogSource
    const sourceName = details?.sourceName || sourceLabel
    const instructionUrl =
      externalUrl(details?.instructionUrl) || externalUrl(medicine.instructionUrl)
    const sections = details?.sections || []

    container.innerHTML = `<div class="medicine-details">
      <div class="detail-product">
        <div class="detail-image tone-${h(medicine.tone)}">${medicineImage(medicine, '', true)}</div>
        <div class="detail-summary">
          <h3 class="detail-title" translate="no">${h(medicine.name)}</h3>
          ${medicine.subtitle ? `<p class="detail-subtitle">${h(medicine.subtitle)}</p>` : ''}
          ${manufacturer ? `<p class="detail-manufacturer">${h(manufacturer)}</p>` : ''}
          <span class="detail-rx detail-rx--${rxClass}">${tr(rxText)}</span>
        </div>
        ${favoriteButton()}
      </div>
      ${purchasePanel(medicine, getCommerce())}
      ${ingredient ? `<dl class="detail-meta"><div><dt>${tr('Действующее вещество')}</dt><dd>${h(ingredient)}</dd></div></dl>` : ''}
      <p class="source-language-note">${tr('Исходные названия и инструкции показаны на языке источника.')}</p>
      <div class="detail-tabs" role="tablist" aria-label="${tr('Информация о средстве')}">
        ${tabs.map((tab) => `<button id="${id}-tab-${tab.id}" type="button" class="detail-tab${activeTab === tab.id ? ' active' : ''}" role="tab" aria-selected="${activeTab === tab.id}" aria-controls="${id}-panel-${tab.id}" tabindex="${focusedTab === tab.id ? 0 : -1}" data-detail-tab="${tab.id}">${tr(tab.label)}</button>`).join('')}
      </div>
      ${status === 'loading' ? `<div class="detail-loading" role="status">${icon('LoaderCircle', 17, 'aria-hidden="true"')}<span>${tr('Загружаем сведения из источника…')}</span></div>` : ''}
      ${status === 'error' ? `<div class="detail-error" role="alert"><span>${tr('Не удалось загрузить сведения. Страница источника остаётся доступной.')}</span><button type="button" class="secondary-button" data-detail-action="retry">${icon('RotateCw', 15, 'aria-hidden="true"')}${tr('Повторить')}</button></div>` : ''}
      <div class="detail-panel" id="${id}-panel-description" role="tabpanel" aria-labelledby="${id}-tab-description" ${activeTab !== 'description' ? 'hidden' : ''} tabindex="0">
        <section class="detail-section" aria-label="${tr('Описание средства')}">${description ? paragraphs(description) : status !== 'loading' ? `<div class="detail-empty"><p>${tr('Подтверждённое описание в каталоге пока не добавлено.')}</p>${sourceUrl ? `<a class="secondary-button" href="${h(sourceUrl)}" target="_blank" rel="noopener noreferrer">${tr('Полная страница источника')}${icon('ExternalLink', 15, 'aria-hidden="true"')}</a>` : ''}</div>` : ''}</section>
      </div>
      <div class="detail-panel" id="${id}-panel-instruction" role="tabpanel" aria-labelledby="${id}-tab-instruction" ${activeTab !== 'instruction' ? 'hidden' : ''} tabindex="0">
        <section class="detail-section"><h3>${tr('Инструкция и сведения о применении')}</h3><p>${tr('Проверьте полную инструкцию для этой формы выпуска и дозировки на странице источника.')}</p>
          ${instructionUrl || sourceUrl ? `<a class="primary-button" href="${h(instructionUrl || sourceUrl)}" target="_blank" rel="noopener noreferrer">${icon('FileText', 17, 'aria-hidden="true"')}${tr(instructionUrl ? 'Открыть инструкцию' : 'Открыть страницу источника')}${icon('ExternalLink', 15, 'aria-hidden="true"')}</a>` : `<p class="detail-empty">${tr('Ссылка на подтверждённую инструкцию пока не указана.')}</p>`}
        </section>
        ${sections.map((section) => `<section class="detail-section"><h3>${h(section.title)}</h3>${paragraphs(section.text)}</section>`).join('')}
      </div>
      <div class="detail-panel" id="${id}-panel-where" role="tabpanel" aria-labelledby="${id}-tab-where" ${activeTab !== 'where' ? 'hidden' : ''} tabindex="0"><section class="detail-section"><h3>${tr('Аптеки вашего города')}</h3><p>${tr('Наличие выбранного средства не подтверждено. Цену и остатки уточните у аптеки.')}</p><button type="button" class="primary-button" data-detail-action="find">${icon('MapPin', 17, 'aria-hidden="true"')}${tr('Найти аптеку')}</button></section></div>
      ${sourceUrl ? `<p class="detail-source">${icon('ExternalLink', 15, 'aria-hidden="true"')}<span>${tr('Источник: ')}<a href="${h(sourceUrl)}" target="_blank" rel="noopener noreferrer">${h(sourceName)}</a></span></p>` : ''}
      <p class="detail-note">${icon('Info', 15, 'aria-hidden="true"')}<span>${tr('Информация о средстве не заменяет консультацию специалиста.')}</span></p>
      <div class="detail-actions"><button type="button" class="primary-button" data-detail-action="find">${icon('MapPin', 17, 'aria-hidden="true"')}${tr('Найти в аптеках')}</button></div>
    </div>`
    if (focusedId) container.querySelector(`#${focusedId}`)?.focus({ preventScroll: true })
    else if (focusedAction)
      container
        .querySelector(`[data-detail-action="${focusedAction}"]`)
        ?.focus({ preventScroll: true })
    if (dialog) dialog.scrollTop = scrollTop
  }

  // Если описания нет, читаем его через серверный API. AbortController
  // останавливает запрос при закрытии; таймаут 20 с показывает честную ошибку.
  // Проверка current !== controller отбрасывает ответы устаревшего запроса.
  async function load() {
    controller?.abort()
    clearTimeout(timeout)
    if (!catalogSource || catalogDescription) return
    const current = new AbortController()
    controller = current
    let timedOut = false
    timeout = setTimeout(() => {
      timedOut = true
      current.abort()
    }, 20000)
    status = 'loading'
    details = null
    render()
    try {
      const response = await fetch(
        `/api/medicine-details?url=${encodeURIComponent(catalogSource)}`,
        { signal: current.signal, headers: { Accept: 'application/json' } },
      )
      if (!response.ok) throw new Error('Details unavailable')
      const data = readDetails(await response.json(), catalogSource, sourceLabel)
      if (disposed || current !== controller || current.signal.aborted) return
      details = data
      status = 'loaded'
    } catch {
      if (disposed || current !== controller || (current.signal.aborted && !timedOut)) return
      status = 'error'
    } finally {
      if (current === controller) clearTimeout(timeout)
    }
    render()
  }

  // Кнопки определяются по data-атрибутам. Вкладка «Где найти» передаёт
  // тот же объект лекарства главной странице через onFind.
  function click(event) {
    const button = event.target.closest('button')
    if (!button || !container.contains(button)) return
    if (button.dataset.detailTab) {
      activeTab = focusedTab = button.dataset.detailTab
      if (activeTab === 'where') onFind(medicine)
      else render()
    }
    if (button.dataset.detailAction === 'find') onFind(medicine)
    if (button.dataset.detailAction === 'retry') void load()
    if (button.dataset.detailAction === 'favorite') {
      onFavorite(medicine)
      render()
    }
  }

  // Стрелки, Home и End перемещают фокус между вкладками.
  // Выбор вкладки мышью или Enter отдельно обновляет её содержимое.
  function keydown(event) {
    const button = event.target.closest('[data-detail-tab]')
    if (!button) return
    const index = tabs.findIndex((tab) => tab.id === button.dataset.detailTab)
    let next
    if (event.key === 'ArrowRight') next = (index + 1) % tabs.length
    if (event.key === 'ArrowLeft') next = (index + tabs.length - 1) % tabs.length
    if (event.key === 'Home') next = 0
    if (event.key === 'End') next = tabs.length - 1
    if (next === undefined) return
    event.preventDefault()
    focusedTab = tabs[next].id
    container.querySelectorAll('[data-detail-tab]').forEach((tab) => {
      tab.tabIndex = tab.dataset.detailTab === focusedTab ? 0 : -1
    })
    container.querySelector(`[data-detail-tab="${focusedTab}"]`).focus()
  }

  container.addEventListener('click', click)
  container.addEventListener('keydown', keydown)
  render()
  void load()
  return {
    refresh: render,
    // После закрытия окна удаляем слушатели и отменяем fetch/таймер.
    dispose() {
      disposed = true
      controller?.abort()
      clearTimeout(timeout)
      container.removeEventListener('click', click)
      container.removeEventListener('keydown', keydown)
    },
  }
}
