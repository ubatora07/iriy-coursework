/* Модальные окна карточки средства и выбора города. */
import { escapeHtml as h, icon } from './utils.js'
import { t } from './i18n.js'
import { createDetails } from './details.js'

const tr = (key, ...values) => h(t(key, ...values))
const cities = ['Алматы', 'Астана', 'Шымкент', 'Кокшетау', 'Қызылорда']

// В замыкании хранится только текущее окно и его запрос.
// callbacks позволяют менять избранное и переходить к аптекам из карточки.
export function createDialogs({ onFavorite, onFind, isFavorite, getCommerce }) {
  let dialog = null
  let content = null
  let previousFocus = null
  let oldOverflow = ''
  let view = null
  let details = null
  // Закрытие отменяет незавершённые действия, возвращает прокрутку страницы
  // и фокус кнопке, которая открыла окно.
  function close() {
    if (!dialog) return
    details?.dispose()
    details = null
    dialog.close()
    dialog.remove()
    dialog = content = null
    view = null
    document.body.style.overflow = oldOverflow
    if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true })
    previousFocus = null
  }

  function title() {
    return t(view.type === 'medicine' ? 'О средстве' : 'В каком вы городе?')
  }

  // Создаём оболочку один раз на открытие. Escape и клик по фону
  // вызывают тот же close, поэтому очистка одинакова для всех способов закрытия.
  function open(nextView) {
    close()
    view = nextView
    previousFocus = document.activeElement
    oldOverflow = document.body.style.overflow
    dialog = document.createElement('dialog')
    dialog.className = `dialog${view.type === 'medicine' ? ' dialog-wide' : ''}`
    dialog.setAttribute('aria-label', title())
    dialog.innerHTML = `<div class="dialog-surface"><header class="dialog-header"><h2>${h(title())}</h2><button class="icon-button" data-dialog-close aria-label="${tr('Закрыть окно')}">${icon('X', 22)}</button></header><div data-dialog-content></div></div>`
    content = dialog.querySelector('[data-dialog-content]')
    dialog.addEventListener('cancel', (event) => {
      event.preventDefault()
      close()
    })
    dialog.addEventListener('click', (event) => {
      if (event.target === dialog || event.target.closest('[data-dialog-close]')) {
        close()
        return
      }
      const city = event.target.closest('[data-select-city]')
      if (city && view.type === 'city') {
        const select = view.onSelect
        const value = city.dataset.selectCity
        close()
        select(value)
      }
    })
    document.body.append(dialog)
    document.body.style.overflow = 'hidden'
    if (view.type === 'medicine') {
      details = createDetails(content, view.medicine, {
        onFavorite,
        isFavorite,
        getCommerce,
        onFind: (medicine) => {
          close()
          onFind(medicine)
        },
      })
    } else refresh()
    dialog.showModal()
  }

  // Обновляет переводы открытого окна или состояние сердечка без открытия
  // нового dialog. Данные загруженной карточки при этом сохраняются.
  function refresh() {
    if (!dialog || !view) return
    dialog.setAttribute('aria-label', title())
    dialog.querySelector('.dialog-header h2').textContent = title()
    dialog.querySelector('[data-dialog-close]').setAttribute('aria-label', t('Закрыть окно'))
    if (view.type === 'medicine') details?.refresh()
    else if (view.type === 'city')
      content.innerHTML = `<p class="dialog-intro">${tr('Выберите город для поиска аптек. Каталог товаров общий для Казахстана.')}</p><div class="city-list">${cities.map((city) => `<button class="${city === view.city ? 'selected' : ''}" aria-pressed="${city === view.city}" data-select-city="${h(city)}">${icon('MapPin', 19)}<span>${tr(city)}</span>${icon(city === view.city ? 'Check' : 'ChevronRight', 19)}</button>`).join('')}</div><p class="demo-note">${tr('Геолокация помогает отсортировать аптеки по расстоянию. Точные координаты не сохраняются в браузере.')}</p>`
  }

  return {
    openMedicine(medicine) {
      open({ type: 'medicine', medicine })
    },
    openCity(city, onSelect) {
      open({ type: 'city', city, onSelect })
    },
    close,
    refresh,
  }
}
