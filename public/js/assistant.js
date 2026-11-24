/*
 * Чат ассистента. В браузере хранятся только состояние разговора и ввод.
 * Сообщения отправляются на /api/assistant; ключ находится на сервере.
 * createAssistant создаёт один чат, refresh обновляет его, destroy очищает ресурсы.
 */
import { escapeHtml as h, icon, medicineImage } from './utils.js'
import { t, getLocale } from './i18n.js'

// Короткие стартовые фразы. Это подсказки для вопроса, а не готовые диагнозы.
const topics = ['Болит голова', 'Простуда и ломота', 'Насморк', 'Знакомая сезонная аллергия']
const welcome = {
  id: 0,
  role: 'assistant',
  localized: true,
  text: 'Здравствуйте! Что вас беспокоит?',
}
const tr = (key, ...values) => h(t(key, ...values))

// История живёт в замыкании функции и не записывается в localStorage.
// Смена ширины или языка вызывает refresh, а не новый createAssistant.
export function createAssistant(
  container,
  { onFavorite, onOpen, onFind, onClose, isFavorite, getMedicines, getCatalogState },
) {
  let messages = [{ ...welcome }]
  let draft = ''
  let busy = false
  let enabled = null
  let error = ''
  let nextId = 1
  let generation = 0
  let controller = null
  let retryMessages = null
  let stickToBottom = true
  let destroyed = false
  const statusController = new AbortController()
  const desktop = window.matchMedia('(min-width: 561px)')

  // Узлы поля ввода и журнала остаются на месте: изменение ширины не сбрасывает чат.
  container.innerHTML = `<section class="chat-page" aria-labelledby="assistant-title">
    <header class="chat-toolbar"></header>
    <nav class="chat-starters"></nav>
    <div class="chat-log" role="log" aria-live="polite" aria-relevant="additions"><div class="chat-log-inner"></div></div>
    <div class="chat-compose-area"><form class="chat-composer"><label class="sr-only" for="assistant-message"></label><textarea id="assistant-message" rows="1" maxlength="1500"></textarea><div class="chat-composer-bottom"><span></span><button class="chat-send" type="submit"></button></div></form><p class="chat-footnote"></p><details class="chat-privacy"><summary></summary><p></p></details></div>
  </section>`
  const toolbar = container.querySelector('.chat-toolbar')
  const starters = container.querySelector('.chat-starters')
  const log = container.querySelector('.chat-log')
  const logInner = container.querySelector('.chat-log-inner')
  const input = container.querySelector('textarea')
  const form = container.querySelector('form')
  const sendButton = container.querySelector('.chat-send')

  // Поле растёт по содержимому до 136 px. Остальной интерфейс остаётся доступным.
  function resizeInput() {
    input.style.height = 'auto'
    input.style.height = `${Math.min(136, Math.max(48, input.scrollHeight))}px`
  }

  function renderSendButton() {
    sendButton.type = busy ? 'button' : 'submit'
    sendButton.disabled = !busy && !draft.trim()
    sendButton.dataset.chatAction = busy ? 'stop' : 'send'
    sendButton.setAttribute('aria-label', t(busy ? 'Остановить ответ' : 'Отправить сообщение'))
    sendButton.innerHTML = busy ? icon('Square', 15, 'fill="currentColor"') : icon('ArrowUp', 20)
  }

  // Сервер возвращает productIds. Карточки строим только для ID, найденных
  // в реальном загруженном каталоге, а не из произвольного HTML ответа.
  function productsHtml(reply) {
    if (!reply.productIds.length || reply.urgency === 'urgent') return ''
    const medicines = getMedicines()
    const products = reply.productIds.flatMap((id) => {
      const item = medicines.find((medicine) => medicine.id === id)
      return item ? [item] : []
    })
    return `<div class="assistant-products"><div class="assistant-products-heading"><h3>${tr(reply.purpose === 'information' ? 'Для изучения' : 'Варианты из каталога')}</h3></div>${products
      .map((medicine) => {
        const favorite = isFavorite(medicine)
        return `<article class="assistant-product"><button class="assistant-product-image" data-chat-product="${h(medicine.id)}" data-chat-action="open" aria-label="${tr('О средстве: {0}', medicine.name)}">${medicineImage(medicine)}</button><div class="assistant-product-info"><span class="assistant-otc">${tr(medicine.rx === true ? 'По рецепту' : medicine.rx === false ? 'Без рецепта' : 'Условия отпуска уточняйте')}</span><button class="assistant-product-name" translate="no" data-chat-product="${h(medicine.id)}" data-chat-action="open">${h(medicine.name)}</button><p>${h(medicine.ingredient || medicine.subtitle)}</p><span>${tr('Цену и наличие уточните в аптеке')}</span><div><button class="compare-button" data-chat-product="${h(medicine.id)}" data-chat-action="open">${tr('О средстве')}${icon('ArrowUpRight', 16)}</button><button class="assistant-save" data-chat-product="${h(medicine.id)}" data-chat-action="favorite" aria-label="${tr('{0}: {1}', t(favorite ? 'Удалить из избранного' : 'В избранное'), medicine.name)}" aria-pressed="${favorite}">${icon('Heart', 18, `fill="${favorite ? 'currentColor' : 'none'}"`)}</button></div></div><button class="assistant-find" data-chat-product="${h(medicine.id)}" data-chat-action="find">${icon('MapPin', 15)}${tr('Найти аптеку')}${icon('ArrowUpRight', 14)}</button></article>`
      })
      .join(
        '',
      )}${!products.length ? `<p class="question-hint">${tr(getCatalogState() === 'loading' ? 'Карточка появится после загрузки каталога.' : 'Подтверждённая карточка сейчас недоступна. Обсудите выбор с фармацевтом.')}</p>` : ''}</div>`
  }

  // Текст для программы чтения с экрана оставляем одним целым.
  // Декоративные анимированные слова скрываем от неё, чтобы ответ не звучал дважды.
  function answerHtml(text) {
    return `<span class="chat-answer"><span class="sr-only">${h(text)}</span><span aria-hidden="true">${text
      .split(/(\s+)/)
      .map(
        (word, index) =>
          `<span style="animation-delay:${Math.min(index * 8, 120)}ms">${h(word)}</span>`,
      )
      .join('')}</span></span>`
  }

  function messageHtml(message, lastAssistant) {
    const reply = message.reply
    return `${message.role === 'assistant' ? `<span class="chat-avatar" aria-hidden="true">${icon('Cross', 17)}</span>` : ''}<div class="chat-message-content">${message.role === 'assistant' ? `<span class="chat-author">${tr('Ирий')}</span>` : ''}<div class="chat-message-text">${message.localized ? tr(message.text) : message.role === 'assistant' ? answerHtml(message.text) : h(message.text)}</div>
      ${reply?.urgency === 'urgent' ? `<a class="emergency-call" href="tel:103">${icon('Phone', 18)}${tr('Позвонить 103')}</a>` : ''}
      ${reply ? productsHtml(reply) : ''}
      ${reply?.note ? `<p class="chat-message-hint">${h(reply.note)}</p>` : ''}
      ${message.id === lastAssistant && reply?.choices.length ? `<div class="chat-replies" role="group" aria-label="${tr('Варианты ответа')}">${reply.choices.map((choice, index) => `<button data-chat-action="choice" data-choice-index="${index}" ${busy ? 'disabled' : ''}>${h(choice)}</button>`).join('')}</div>` : ''}
    </div>`
  }

  // Сверяем сообщения по ID и не заменяем неизменившиеся узлы.
  // Если пользователь читает историю, сохраняем его прокрутку.
  function renderLog() {
    const scrollTop = log.scrollTop
    const last = messages.at(-1)
    const lastAssistant = last?.role === 'assistant' ? last.id : undefined
    const activeIds = new Set(messages.map((message) => String(message.id)))
    for (const article of logInner.querySelectorAll('[data-message-id]'))
      if (!activeIds.has(article.dataset.messageId)) article.remove()
    for (const message of messages) {
      let article = logInner.querySelector(`[data-message-id="${message.id}"]`)
      if (!article) {
        article = document.createElement('article')
        article.dataset.messageId = String(message.id)
        article.className = `chat-message chat-${message.role}${message.reply ? ' chat-arrival' : ''}`
        logInner.insertBefore(article, logInner.querySelector('[data-chat-status]'))
      }
      article.setAttribute('aria-label', t(message.role === 'user' ? 'Вы' : 'Ирий'))
      const html = messageHtml(message, lastAssistant)
      // Не заменяем прежние сообщения при каждом обновлении остального интерфейса.
      if (article.chatHtml !== html) {
        article.innerHTML = html
        article.chatHtml = html
      }
    }
    logInner.querySelectorAll('[data-chat-status]').forEach((node) => node.remove())
    if (busy)
      logInner.insertAdjacentHTML(
        'beforeend',
        `<div class="chat-thinking" data-chat-status role="status"><span class="chat-avatar" aria-hidden="true">${icon('Cross', 17)}</span><span class="chat-typing-dots" aria-hidden="true"><i></i><i></i><i></i></span><span>${tr('Ирий разбирается…')}</span></div>`,
      )
    if (error)
      logInner.insertAdjacentHTML(
        'beforeend',
        `<div class="chat-api-error" data-chat-status role="alert"><p>${tr(error)}</p><button class="text-link" data-chat-action="retry">${icon('RotateCcw', 14)}${tr('Повторить')}</button></div>`,
      )
    log.scrollTop = stickToBottom ? log.scrollHeight : scrollTop
  }

  // Обновляем подписи и состояния, сохраняя textarea, историю и фокус.
  // Это также вызывается при изменении избранного и ширины окна.
  function refresh() {
    if (destroyed) return
    const focused = container.contains(document.activeElement) ? document.activeElement : null
    const focusedAction = focused?.dataset.chatAction
    const focusedProduct = focused?.dataset.chatProduct
    const focusedMessage = focused?.closest('[data-message-id]')?.dataset.messageId
    toolbar.innerHTML = `<div class="chat-identity"><span class="chat-avatar" aria-hidden="true">${icon('Cross', 20)}</span><div><h1 id="assistant-title">${tr('Ассистент Ирий')}</h1><span>${tr('Рядом, чтобы разобраться')}</span></div>${enabled === false ? `<span class="chat-demo">${tr('Не подключён')}</span>` : ''}</div><div class="chat-header-actions"><button class="chat-new" data-chat-action="restart" aria-label="${tr('Начать новый разговор')}">${icon('Plus', 18)}<span>${tr('Новый разговор')}</span></button>${onClose && desktop.matches ? `<button class="chat-close" data-chat-action="close" aria-label="${tr('Свернуть чат')}">${icon('X', 19)}</button>` : ''}</div>`
    starters.setAttribute('aria-label', t('Подсказки для разговора'))
    starters.innerHTML = `<span>${tr(messages.length > 1 ? 'Начать с другой темы' : 'Можно начать так')}</span><div>${topics.map((topic, index) => `<button data-chat-action="topic" data-topic-index="${index}" ${busy ? 'disabled' : ''}>${tr(topic)}${icon('ArrowUpRight', 13)}</button>`).join('')}</div>`
    log.setAttribute('aria-label', t('Переписка с ассистентом'))
    form.querySelector('label').textContent = t('Ваше сообщение')
    input.placeholder = t('Напишите, что вас беспокоит…')
    form.querySelector('.chat-composer-bottom > span').innerHTML =
      `${icon('MessageCircle', 14)}${tr('Можно выбрать вариант или написать своё')}`
    container.querySelector('.chat-footnote').innerHTML =
      `${icon('ShieldCheck', 12)}<span>${tr('Ирий может ошибаться. Подбор уточните у врача или фармацевта.')}</span>`
    container.querySelector('.chat-privacy summary').textContent = t('О сообщениях')
    container.querySelector('.chat-privacy p').textContent = t(
      'Сообщения обрабатывает внешний сервис. Не указывайте ИИН и другие личные данные. Сайт не сохраняет переписку на сервере; после перезагрузки чат очистится.',
    )
    renderLog()
    renderSendButton()
    resizeInput()
    if (focusedAction && !focused.isConnected) {
      const scope = focusedMessage
        ? logInner.querySelector(`[data-message-id="${focusedMessage}"]`) || container
        : container
      const selector = `[data-chat-action="${CSS.escape(focusedAction)}"]${focusedProduct ? `[data-chat-product="${CSS.escape(focusedProduct)}"]` : ''}`
      scope.querySelector(selector)?.focus({ preventScroll: true })
    }
  }

  // Новый разговор увеличивает generation и отменяет fetch. Ответ старого
  // запроса не сможет попасть в уже очищенную историю.
  function restart() {
    generation++
    controller?.abort()
    controller = null
    messages = [{ ...welcome }]
    nextId = 1
    draft = ''
    input.value = ''
    busy = false
    error = ''
    retryMessages = null
    stickToBottom = true
    refresh()
  }

  // Сохраняем беседу для retry и отправляем её как JSON. Вместе с прошлым
  // ответом передаём productIds, чтобы ассистент понимал «покажи эти упаковки».
  // Номер ticket и AbortController защищают от поздних ответов после отмены.
  async function requestReply(conversation) {
    if (busy || destroyed) return
    const ticket = ++generation
    const abort = new AbortController()
    controller = abort
    retryMessages = conversation
    busy = true
    error = ''
    refresh()
    try {
      const response = await fetch('/api/assistant', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        signal: abort.signal,
        body: JSON.stringify({
          locale: getLocale(),
          messages: conversation.map((message) => ({
            role: message.role,
            content: message.localized ? t(message.text) : message.text,
            productIds: message.reply?.productIds || [],
          })),
        }),
      })
      const data = await response.json()
      if (!response.ok)
        throw new Error(
          typeof data.error === 'string'
            ? data.error
            : 'Не удалось получить ответ. Попробуйте ещё раз.',
        )
      if (
        typeof data.text !== 'string' ||
        !Array.isArray(data.choices) ||
        !Array.isArray(data.productIds)
      )
        throw new Error('Не удалось получить ответ. Попробуйте ещё раз.')
      if (abort.signal.aborted) throw new Error('Ответ остановлен. Можно повторить запрос.')
      if (destroyed || ticket !== generation) return
      const reply = {
        ...data,
        choices: data.choices.filter((choice) => typeof choice === 'string'),
        productIds: data.productIds.filter((id) => typeof id === 'string'),
        note: typeof data.note === 'string' ? data.note : '',
      }
      enabled = true
      retryMessages = null
      messages.push({ id: nextId++, role: 'assistant', text: data.text, reply })
    } catch (failure) {
      if (destroyed || ticket !== generation) return
      error = abort.signal.aborted
        ? 'Ответ остановлен. Можно повторить запрос.'
        : failure instanceof Error && failure.name !== 'TypeError'
          ? failure.message
          : 'Не удалось получить ответ. Попробуйте ещё раз.'
    } finally {
      if (!destroyed && ticket === generation) {
        busy = false
        controller = null
        refresh()
      }
    }
  }

  // Добавляем сообщение пользователя ровно один раз. Retry вызывает
  // requestReply с прежней беседой и не дублирует это сообщение.
  function sendText(text, startNew = false) {
    if (busy || !text.trim()) return
    messages = [
      ...(startNew ? [{ ...welcome }] : messages),
      { id: nextId++, role: 'user', text: text.trim().slice(0, 1500) },
    ]
    draft = ''
    input.value = ''
    stickToBottom = true
    void requestReply(messages)
  }

  // Один обработчик кнопок: тема, вариант ответа, остановка, повтор и карточки.
  function click(event) {
    const button = event.target.closest('button[data-chat-action]')
    if (!button || !container.contains(button)) return
    const action = button.dataset.chatAction
    if (action === 'restart') restart()
    if (action === 'close') onClose?.()
    if (action === 'stop') controller?.abort()
    if (action === 'retry' && retryMessages) void requestReply(retryMessages)
    if (action === 'topic') sendText(t(topics[Number(button.dataset.topicIndex)]), true)
    if (action === 'choice') {
      const reply = messages.at(-1)?.reply
      const choice = reply?.choices[Number(button.dataset.choiceIndex)]
      if (choice) sendText(choice)
    }
    if (button.dataset.chatProduct) {
      const medicine = getMedicines().find((item) => item.id === button.dataset.chatProduct)
      if (!medicine) return
      if (action === 'open') onOpen(medicine)
      if (action === 'find') onFind(medicine)
      if (action === 'favorite') {
        onFavorite(medicine)
        refresh()
      }
    }
  }

  function submit(event) {
    event.preventDefault()
    sendText(draft)
  }
  function inputChanged() {
    draft = input.value
    resizeInput()
    renderSendButton()
  }
  function keydown(event) {
    if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault()
      if (!busy) form.requestSubmit()
    }
  }
  function scroll() {
    stickToBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 80
  }
  container.addEventListener('click', click)
  form.addEventListener('submit', submit)
  input.addEventListener('input', inputChanged)
  input.addEventListener('keydown', keydown)
  log.addEventListener('scroll', scroll)
  const logResize = new ResizeObserver(() => {
    if (stickToBottom && log.clientHeight) log.scrollTop = log.scrollHeight
  })
  logResize.observe(log)
  desktop.addEventListener('change', refresh)
  refresh()
  // GET проверяет только доступность ассистента. Генерация начинается
  // отдельным POST после явной отправки пользователем.
  fetch('/api/assistant', { signal: statusController.signal, cache: 'no-store' })
    .then((response) => (response.ok ? response.json() : Promise.reject()))
    .then((data) => {
      if (!destroyed) {
        enabled = data.enabled === true
        refresh()
      }
    })
    .catch(() => {
      if (!destroyed && !statusController.signal.aborted) {
        enabled = false
        refresh()
      }
    })

  return {
    refresh,
    // При окончательном удалении чата отменяем запросы и снимаем слушатели.
    destroy() {
      destroyed = true
      generation++
      statusController.abort()
      controller?.abort()
      container.removeEventListener('click', click)
      form.removeEventListener('submit', submit)
      input.removeEventListener('input', inputChanged)
      input.removeEventListener('keydown', keydown)
      log.removeEventListener('scroll', scroll)
      logResize.disconnect()
      desktop.removeEventListener('change', refresh)
      container.replaceChildren()
    },
  }
}
