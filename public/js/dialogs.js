/*
 * Общие окна сайта: сведения, город и защищённое скачивание курсовой.
 * Используется встроенный HTML dialog: showModal управляет модальностью.
 * createDialogs возвращает понятные команды openMedicine/openInfo/close.
 */
import { escapeHtml as h, icon } from './utils.js'
import { t } from './i18n.js'
import { createDetails } from './details.js'

const tr = (key, ...values) => h(t(key, ...values))
const cities = ['Алматы', 'Астана', 'Шымкент', 'Кокшетау', 'Қызылорда']

function infoContent(kind) {
  let content
  if (kind === 'about')
    content = `<p class="dialog-intro">${tr('«Ирий» — курсовая работа Красько Павла: веб-приложение для поиска лекарств и аптек Казахстана.')}</p><p>${tr('Сейчас это некоммерческий учебный проект. Здесь можно изучить сведения о средстве, найти аптеку на карте и воспользоваться помощником.')}</p><p>${tr('Автор: Красько Павел.')} <a class="text-link" href="mailto:ubatora07@gmail.com">ubatora07@gmail.com</a></p>`
  else if (kind === 'help')
    content = `<ol><li><strong>${tr('Найдите средство.')}</strong><p>${tr('По названию, производителю или действующему веществу, если оно указано источником.')}</p></li><li><strong>${tr('Откройте карточку.')}</strong><p>${tr('Проверьте сведения о средстве, условия отпуска и инструкцию на сайте источника.')}</p></li><li><strong>${tr('Выберите аптеку.')}</strong><p>${tr('Посмотрите адрес аптеки на карте OpenStreetMap. Цену и наличие уточните у аптеки до поездки.')}</p></li></ol>`
  else
    content = `<p class="dialog-intro">${tr('Товары, фотографии и сведения о средствах взяты из публичного каталога Europharma. Карта работает на OpenStreetMap. Справочник аптек использует открытые данные OpenStreetMap и предоставленный список адресов Кокшетау.')}</p><p>${tr('Партнёрство с сетями не заявляется. Обновление каталога выполняется локальным импортом. Справочник карт может содержать пропуски и устаревшие сведения.')}</p><p><a class="text-link" href="https://europharma.kz/catalog" target="_blank" rel="noreferrer">${tr('Каталог Europharma ↗')}</a> · <a class="text-link" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">© OpenStreetMap ↗</a></p>`
  if (kind === 'about') content += `<p>${tr('Корзина и история заказов доступны в личном кабинете. Условные цены используются только для учебного оформления заказа.')}</p>`
  if (kind === 'help') content += `<p><a class="text-link" href="/catalog">${tr('Для заказа откройте каталог товаров.')}</a></p><p>${tr('В каталоге товаров выберите товар, войдите или зарегистрируйтесь, добавьте его в корзину и оформите заказ. История заказов находится в личном кабинете.')}</p>`
  return `<div class="info-content">${content}<p class="offer-demo">${icon('ShieldCheck', 18)}<span>${tr('Цены и остатки не подключены. Список аптек не подтверждает наличие выбранного товара. Описание не заменяет консультацию и полную инструкцию.')}</span></p></div>`
}

// В замыкании хранится только текущее окно и его запрос.
// callbacks позволяют менять избранное и переходить к аптекам из карточки.
export function createDialogs({ onFavorite, onFind, isFavorite, getCommerce }) {
  let dialog = null
  let content = null
  let previousFocus = null
  let oldOverflow = ''
  let view = null
  let details = null
  let downloadController = null
  let password = ''
  let busy = false
  let error = ''
  let done = false

  // Закрытие отменяет незавершённые действия, возвращает прокрутку страницы
  // и фокус кнопке, которая открыла окно. Пароль удаляется из памяти модуля.
  function close() {
    if (!dialog) return
    details?.dispose()
    details = null
    downloadController?.abort()
    downloadController = null
    dialog.close()
    dialog.remove()
    dialog = content = null
    view = null
    password = ''
    document.body.style.overflow = oldOverflow
    if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true })
    previousFocus = null
  }

  function title() {
    if (view.type === 'medicine') return t('О средстве')
    if (view.type === 'city') return t('В каком вы городе?')
    if (view.type === 'coursework') return t('Курсовая работа')
    return t(
      view.kind === 'about'
        ? 'О сервисе'
        : view.kind === 'help'
          ? 'Как это работает'
          : 'Источники данных',
    )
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

  // Форма отражает password/busy/error/done. Пароль помещаем в input.value,
  // а не в HTML, localStorage или адрес URL. На вводе убираем старую ошибку.
  function renderCoursework() {
    content.innerHTML = `<div class="coursework-dialog"><span class="coursework-lock" aria-hidden="true">${icon('LockKeyhole', 25)}</span><p class="coursework-dialog-author">${tr('Красько Павел')}</p><p class="coursework-dialog-intro">${tr('Введите пароль, чтобы скачать полный текст работы.')}</p><div class="coursework-document">${icon('FileText', 25, 'aria-hidden="true"')}<div><strong>${tr('Курсовая работа')}</strong><span>DOCX · 4,1 MB</span></div>${icon('LockKeyhole', 15, 'aria-hidden="true"')}</div><form><label for="coursework-password">${tr('Пароль доступа')}</label><div class="coursework-password${error ? ' invalid' : ''}">${icon('LockKeyhole', 17, 'aria-hidden="true"')}<input id="coursework-password" type="password" autocomplete="off" maxlength="128" ${busy ? 'disabled' : ''} aria-invalid="${Boolean(error)}" ${error ? 'aria-describedby="coursework-error"' : ''} placeholder="${tr('Введите пароль')}" /></div>${error ? `<p id="coursework-error" class="coursework-error" role="alert">${tr(error)}</p>` : ''}${done ? `<p class="coursework-success" role="status">${icon('Check', 16)}${tr('Файл передан для скачивания.')}</p>` : ''}<button class="compare-button coursework-submit" type="submit" ${busy || !password ? 'disabled' : ''}>${busy ? icon('LoaderCircle', 17, 'class="coursework-spinner" aria-hidden="true"') : icon('Download', 17, 'aria-hidden="true"')}${tr(busy ? 'Подготавливаем файл…' : 'Скачать DOCX')}</button></form><p class="coursework-access-note">${tr('Пароль проверяется на сервере. Файл доступен только после проверки.')}</p></div>`
    const input = content.querySelector('input')
    input.value = password
    input.addEventListener('input', () => {
      password = input.value
      error = ''
      done = false
      content.querySelector('.coursework-submit').disabled = busy || !password
      content.querySelector('.coursework-password').classList.remove('invalid')
      input.setAttribute('aria-invalid', 'false')
      input.removeAttribute('aria-describedby')
      content.querySelector('.coursework-error')?.remove()
      content.querySelector('.coursework-success')?.remove()
    })
    content.querySelector('form').addEventListener('submit', download)
  }

  // Пароль уходит POST-запросом на сервер, где и проверяется доступ.
  // 401 — неверный пароль, 429 — слишком много попыток; файл приходит как Blob.
  // Object URL живёт временно и освобождается через revokeObjectURL.
  async function download(event) {
    event.preventDefault()
    if (busy || !password) return
    const current = new AbortController()
    downloadController = current
    busy = true
    error = ''
    done = false
    renderCoursework()
    try {
      const response = await fetch('/api/coursework', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ password }),
        signal: current.signal,
        cache: 'no-store',
      })
      if (!response.ok) {
        if (response.status === 401) throw new Error('Неверный пароль. Попробуйте ещё раз.')
        if (response.status === 429) throw new Error('Слишком много попыток. Подождите минуту.')
        throw new Error('Не удалось скачать файл. Попробуйте ещё раз.')
      }
      const file = await response.blob()
      if (current.signal.aborted || current !== downloadController) return
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url
      link.download = 'Курсовая — Красько Павел.docx'
      document.documentElement.append(link)
      link.click()
      link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 60000)
      done = true
      password = ''
    } catch (reason) {
      if (current.signal.aborted || current !== downloadController) return
      error =
        reason instanceof Error && reason.name !== 'TypeError'
          ? reason.message
          : 'Не удалось скачать файл. Попробуйте ещё раз.'
    } finally {
      if (!current.signal.aborted && current === downloadController) {
        busy = false
        renderCoursework()
      }
    }
  }

  // Обновляет переводы открытого окна или состояние сердечка без открытия
  // нового dialog. Данные загруженной карточки при этом сохраняются.
  function refresh() {
    if (!dialog || !view) return
    dialog.setAttribute('aria-label', title())
    dialog.querySelector('.dialog-header h2').textContent = title()
    dialog.querySelector('[data-dialog-close]').setAttribute('aria-label', t('Закрыть окно'))
    if (view.type === 'medicine') details?.refresh()
    else if (view.type === 'info') content.innerHTML = infoContent(view.kind)
    else if (view.type === 'coursework') renderCoursework()
    else if (view.type === 'city')
      content.innerHTML = `<p class="dialog-intro">${tr('Выберите город для поиска аптек. Каталог товаров общий для Казахстана.')}</p><div class="city-list">${cities.map((city) => `<button class="${city === view.city ? 'selected' : ''}" aria-pressed="${city === view.city}" data-select-city="${h(city)}">${icon('MapPin', 19)}<span>${tr(city)}</span>${icon(city === view.city ? 'Check' : 'ChevronRight', 19)}</button>`).join('')}</div><p class="demo-note">${tr('Геолокация помогает отсортировать аптеки по расстоянию. Точные координаты не сохраняются в браузере.')}</p>`
  }

  return {
    openMedicine(medicine) {
      open({ type: 'medicine', medicine })
    },
    openInfo(kind) {
      open({ type: 'info', kind })
    },
    openCity(city, onSelect) {
      open({ type: 'city', city, onSelect })
    },
    openCoursework() {
      password = ''
      busy = false
      error = ''
      done = false
      open({ type: 'coursework' })
    },
    close,
    refresh,
  }
}
