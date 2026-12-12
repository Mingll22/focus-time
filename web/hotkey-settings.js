'use strict';

const hotkeyText = typeof module !== 'undefined' ? require('./locale.js').focusText : focusText;

function mountHotkeySettings(form, {request, onUpdate}) {
  const capture = form.querySelector('#screenshot-hotkey');
  const label = form.querySelector('#hotkey-capture-label');
  const feedback = form.querySelector('#hotkey-feedback');
  let status, applyingHotkey;
  let recording = false;

  function paint() {
    capture.disabled = Boolean(applyingHotkey) || !status?.hotkey_configurable;
    capture.toggleAttribute('data-recording', recording);
    const registeredHotkey = status?.hotkey_registered ? status.hotkey : hotkeyText("无");
    label.textContent = recording ? hotkeyText("按下组合键…") : applyingHotkey || registeredHotkey;
  }

  function showStatus(nextStatus) {
    status = nextStatus;
    onUpdate(status);
  }

  function showFeedback(message, error = false) {
    feedback.textContent = feedback.title = message;
    feedback.classList.toggle('error', error);
  }

  function cancelRecording() {
    if (!recording) return;
    recording = false;
    showFeedback('');
    paint();
  }

  capture.addEventListener('click', () => {
    if (capture.disabled) return;
    if (recording) {
      cancelRecording();
      return;
    }
    recording = true;
    showFeedback('');
    paint();
  });

  capture.addEventListener('blur', cancelRecording);
  capture.addEventListener('keydown', event => {
    if (!recording) return;
    if (event.key === 'Tab' || event.key === 'Escape') {
      if (event.key === 'Escape') event.preventDefault();
      cancelRecording();
      return;
    }

    if (event.isComposing || ['Control', 'Alt', 'Shift', 'Meta', 'AltGraph'].includes(event.key)) return;
    event.preventDefault();
    if (event.repeat) return;
    if (!(event.ctrlKey || event.altKey) || event.metaKey || event.getModifierState('AltGraph')) {
      showFeedback(hotkeyText("请使用 Ctrl 或 Alt，可搭配 Shift"), true);
      return;
    }

    // Shift can change the reported key for a number-row digit to a symbol.
    const key = event.shiftKey && /^Digit[0-9]$/.test(event.code) && !/^[0-9]$/.test(event.key) ?
      event.code.at(-1) : event.key;
    if (key === 'F12') {
      showFeedback(hotkeyText("F12 是系统保留键，请换一个组合键"), true);
      return;
    }
    if (event.code.startsWith('Numpad') || !/^(?:[a-zA-Z0-9]|F(?:[1-9]|1[0-9]|2[0-4]))$/.test(key)) {
      showFeedback(hotkeyText("请使用字母、数字或 F1–F24 作为主键"), true);
      return;
    }

    const modifiers = [];
    if (event.ctrlKey) modifiers.push('Ctrl');
    if (event.altKey) modifiers.push('Alt');
    if (event.shiftKey) modifiers.push('Shift');
    const hotkey = [...modifiers, key.toUpperCase()].join('+');
    recording = false;
    if (status.hotkey_registered && status.hotkey === hotkey) {
      showFeedback(hotkeyText("与当前生效的快捷键相同"));
      paint();
      return;
    }
    void applyHotkey(hotkey);
  });

  async function applyHotkey(hotkey) {
    applyingHotkey = hotkey;
    paint();
    showFeedback(hotkeyText("正在应用…"));
    try {
      const nextStatus = await request('/api/draft/hotkey', {
        method:'POST', body:JSON.stringify({hotkey}),
      });
      showStatus(nextStatus);
      showFeedback(hotkeyText("快捷键已生效"));
    } catch (error) {
      showFeedback(error.message, true);
    } finally {
      applyingHotkey = undefined;
      paint();
    }
  }

  void request('/api/draft/hotkey').then(status => {
    showStatus(status);
    paint();
    if (status.error) showFeedback(status.error, true);
  }).catch(error => {
    label.textContent = hotkeyText("读取失败");
    showFeedback(error.message, true);
  });
}

if (typeof module !== 'undefined') module.exports = {mountHotkeySettings};
