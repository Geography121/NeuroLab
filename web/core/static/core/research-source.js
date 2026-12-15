// 在离开示波器的瞬间取值，避免读取另一个标签页的继续位置。
(() => {
  const form = document.querySelector('#ask-source')
  const clock = document.querySelector('#clock')
  if (!clock || clock.disabled) return
  form.addEventListener('submit', () => {
    form.elements.pa.value = document.querySelector('#currents button[aria-pressed="true"]').value
    form.elements.sample.value = clock.value
    form.elements.ref.value = document.querySelector('#compare').checked
      ? document.querySelector('#reference').value : ''
  })
  form.querySelector('button').disabled = false
})()
