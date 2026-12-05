'use strict';

const captureDialog = document.querySelector('#capture-viewer');
const confirmation = document.querySelector('#capture-confirm');
const closeCapture = () => window.__TAURI__.core.invoke('close_capture');
const appearance = localStorage.getItem('focus-appearance');
if (appearance) {
  const settings = JSON.parse(appearance);
  document.documentElement.dataset.theme = settings.theme === 'system'
    ? (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light') : settings.theme;
  document.documentElement.dataset.palette = settings.palette;
}

async function captureRequest(path, options) {
  const response = await focusFetch(path, options);
  if (!response.ok) throw new Error((await response.json()).error || '截图请求失败');
  return response;
}
async function encodeCapture(blob) {
  if (!blob) return null;
  const reader = new FileReader();
  return new Promise((resolve, reject) => {
    reader.onerror = () => reject(reader.error);
    reader.onload = () => resolve(reader.result.split(',', 2)[1]);
    reader.readAsDataURL(blob);
  });
}
const captureViewer = mountScreenshotViewer(captureDialog, {
  allowUnchanged:true,
  onLoad:() => ({marks:null, mime:'image/png'}),
  confirmAction(title, label, accept) {
    confirmation.querySelector('h2').textContent = title;
    const discard = confirmation.querySelector('#capture-discard');
    discard.textContent = label;
    discard.onclick = () => { confirmation.close(); accept(); };
    confirmation.showModal();
  },
  async onSave(item, png, marks) {
    const choice = document.querySelector('#capture-tag').value;
    const pin = captureDialog.dataset.action === 'pin';
    const reply = await captureRequest('/capture/save', {
      method:'POST',
      body:JSON.stringify({
        note:document.querySelector('#capture-note').value, tag:choice && choice !== 'new' ? choice : null,
        new_tag:choice === 'new' ? document.querySelector('#capture-new-tag').value : null,
        png:await encodeCapture(marks.length ? png : null), marks, pin,
      }),
    });
    const outcome = await reply.json();
    if (outcome.warning) {
      captureDialog.addEventListener('close', event => event.stopImmediatePropagation(), {once:true, capture:true});
      document.querySelector('#capture-failure').textContent = `已保存 #${outcome.sequence}，复制失败。${outcome.warning}`;
      const close = document.createElement('button');
      close.textContent = '关闭';
      close.className = 'button primary';
      close.addEventListener('click', closeCapture);
      document.body.append(close);
    }
  },
});

const captureFields = document.createElement('div');
captureFields.className = 'capture-fields';
captureFields.innerHTML = `
  <label>备注<textarea id="capture-note" rows="2" maxlength="2000" placeholder="添加备注"></textarea></label>
  <label>标签<select id="capture-tag"><option value="">无标签</option><option value="new">新建标签</option></select></label>
  <label id="capture-new-tag-field" hidden>标签名称<input type="text" id="capture-new-tag" maxlength="64"></label>
  <button type="button" id="capture-pin" class="button outline">置顶</button>`;
captureDialog.querySelector('.screenshot-editor-error').before(captureFields);
captureFields.querySelector('#capture-tag').addEventListener('change', event => {
  captureFields.querySelector('#capture-new-tag-field').hidden = event.target.value !== 'new';
});
const save = captureDialog.querySelector('[data-viewer="save"]');
const pin = captureFields.querySelector('#capture-pin');
pin.disabled = true;
new MutationObserver(() => { pin.disabled = save.disabled; }).observe(save, {attributes:true, attributeFilter:['disabled']});
pin.addEventListener('click', () => { captureDialog.dataset.action = 'pin'; save.click(); });
save.addEventListener('click', event => { if (event.isTrusted) captureDialog.dataset.action = 'save'; });
save.title = '保存并复制';
save.setAttribute('aria-label', save.title);
captureDialog.addEventListener('close', closeCapture);
confirmation.querySelector('#capture-continue').addEventListener('click', () => confirmation.close());

async function openCapture() {
  const response = await captureRequest('/capture/preview');
  const url = URL.createObjectURL(await response.blob());
  captureDialog.addEventListener('close', () => URL.revokeObjectURL(url), {once:true});
  await captureViewer.open({url}, true, '截图标注');
  const select = captureFields.querySelector('#capture-tag');
  try {
    const {items} = await (await captureRequest('/capture/tags')).json();
    for (const tag of items) select.add(new Option(tag.name, tag.id), select.lastElementChild);
  } catch (error) {
    captureDialog.querySelector('.screenshot-editor-error').textContent = error.message;
  }
}
void openCapture().catch(error => {
  document.querySelector('#capture-failure').textContent = error.message;
});
