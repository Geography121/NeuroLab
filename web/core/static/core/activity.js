// 仅向允许的站内工具传递归属，绝不从浏览器全局状态读取上次问题。
(() => {
  const bar = document.getElementById('activity-context')
  const {topic, ticket, endpoint} = bar.dataset
  const allowed = /^\/(courses|atlas|lab|lab\/scope|notes(?:\/\d+)?|papers(?:\/[A-Za-z0-9]+)?)\/$/
  const here = new URL(location.href)
  const free = bar.querySelector('[data-free]')
  if (allowed.test(here.pathname)) {
    here.searchParams.delete('research')
    here.searchParams.delete('visit')
    free.href = here.href
  }
  function prepare(link) {
    if (!link || !link.getAttribute('href') || link.getAttribute('href').startsWith('#') || link === free) return
    const target = new URL(link.href)
    if (target.origin !== location.origin) {
      link.referrerPolicy = 'no-referrer'
      return
    }
    if (!allowed.test(target.pathname) || target.pathname === '/papers/sync/') return
    if (target.searchParams.get('research') === topic && target.searchParams.get('visit')) return
    target.searchParams.set('research', topic)
    target.searchParams.set('visit', crypto.randomUUID())
    link.href = target.href
  }
  document.querySelectorAll('a[href]').forEach(prepare)
  // 图谱切换参考点时会重建查询链接，跟随真实点击再核对一次。
  for (const action of ['click', 'auxclick', 'contextmenu']) {
    document.addEventListener(action, event => prepare(event.target.closest('a[href]')), true)
  }
  for (const form of document.querySelectorAll('form')) {
    // 实验控制表单的按钮名为 action，会遮蔽 form.action 属性。
    if (form.method !== 'get') continue
    const target = new URL(form.getAttribute('action') || location.href, document.baseURI)
    if (target.origin !== location.origin || !allowed.test(target.pathname)) continue
    for (const [name, value] of [['research', topic], ['visit', crypto.randomUUID()]]) {
      const field = document.createElement('input')
      Object.assign(field, {type: 'hidden', name, value})
      form.append(field)
    }
  }
  if (!ticket) return
  async function record(external = '') {
    try {
      const response = await fetch(endpoint, {
        method: 'POST', keepalive: true, referrerPolicy: 'no-referrer',
        headers: {'X-CSRFToken': bar.querySelector('input').value},
        body: new URLSearchParams({ticket, external})
      })
      if (!response.ok) throw Error()
    } catch {
      bar.querySelector('[role=status]').textContent = '本次活动未能确认记录。'
    }
  }
  record()
  function opened(event) {
    if (event.defaultPrevented || event.button > 1) return
    const link = event.target.closest('a[href]')
    if (link && link.origin !== location.origin && ['https:', 'http:', 'zotero:'].includes(link.protocol)) {
      record(crypto.randomUUID())
    }
  }
  document.addEventListener('click', opened)
  document.addEventListener('auxclick', opened)
})()
