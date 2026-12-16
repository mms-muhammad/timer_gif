'use strict';

(() => {
  const byId = (id) => document.getElementById(id);

  const form = byId('timerForm');
  const timeInput = byId('timeInput');
  const parseHint = byId('parseHint');
  const generateBtn = byId('generateBtn');
  const generateLabel = byId('generateLabel');
  const formError = byId('formError');
  const previewCard = byId('previewCard');
  const emptyState = byId('emptyState');
  const previewLoading = byId('previewLoading');
  const previewImg = byId('previewImg');
  const resultMeta = byId('resultMeta');
  const metaSize = byId('metaSize');
  const metaFrames = byId('metaFrames');
  const metaFps = byId('metaFps');
  const metaFile = byId('metaFile');
  const fpsNote = byId('fpsNote');
  const resultError = byId('resultError');
  const downloadRow = byId('downloadRow');
  const downloadGif = byId('downloadGif');
  const downloadZip = byId('downloadZip');
  const statusBadge = byId('statusBadge');

  const numericGroups = new Set(['size', 'fps']);
  const state = { mode: 'down', size: 256, theme: 'neon', fps: 1 };

  // Берём начальные значения прямо из кнопок, отмеченных на сервере.
  document.querySelectorAll('[data-group]').forEach((button) => {
    if (!button.classList.contains('is-active')) return;
    const group = button.dataset.group;
    if (!(group in state)) return;
    const raw = button.dataset.value || '';
    state[group] = numericGroups.has(group) ? Number(raw) : raw;
  });

  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const mobileLayout = window.matchMedia('(max-width: 960px)');

  let busy = false;
  let zipBusy = false;
  let result = null;
  let objectUrl = null;
  let lastParsed = null;
  let hintSeq = 0;
  let hintTimer = null;
  let parseController = null;
  let zipController = null;

  function setStatus(kind, text) {
    statusBadge.dataset.state = kind;
    statusBadge.textContent = text;
  }

  function setFormError(message) {
    formError.textContent = message || '';
    formError.hidden = !message;
  }

  function setResultError(message) {
    resultError.textContent = message || '';
    resultError.hidden = !message;
  }

  function formatBytes(bytes) {
    if (!Number.isFinite(bytes) || bytes <= 0) return '0 Б';
    if (bytes < 1024) return `${bytes} Б`;
    const kilobytes = bytes / 1024;
    if (kilobytes < 1024) {
      return `${kilobytes.toFixed(1).replace('.', ',')} КБ`;
    }
    return `${(kilobytes / 1024).toFixed(1).replace('.', ',')} МБ`;
  }

  function friendlyError(error, fallback) {
    const message = error && typeof error.message === 'string' ? error.message : '';
    if (
      !message ||
      /failed to fetch|networkerror|load failed|fetch failed/i.test(message)
    ) {
      return 'Не получилось связаться с программой. Проверь, что она запущена.';
    }
    return message;
  }

  function renderParseHint() {
    if (!lastParsed) {
      parseHint.textContent = 'Напиши время: например, 1м 59с.';
      parseHint.className = 'hint';
      return;
    }
    parseHint.textContent =
      state.mode === 'down'
        ? `⏳ Обратный отсчёт на ${lastParsed.clock}`
        : `▶️ Счёт вперёд до ${lastParsed.clock}`;
    parseHint.className = 'hint is-ok';
  }

  function showHintError(message) {
    parseHint.textContent = message;
    parseHint.className = 'hint is-error';
  }

  async function checkTime() {
    const value = timeInput.value.trim();
    if (!value) {
      lastParsed = null;
      renderParseHint();
      return;
    }

    if (parseController) parseController.abort();
    const controller = new AbortController();
    parseController = controller;
    const seq = ++hintSeq;

    parseHint.textContent = 'Проверяю время…';
    parseHint.className = 'hint';

    try {
      const response = await fetch('/api/parse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ time: value }),
        signal: controller.signal,
      });
      const data = await response.json().catch(() => null);
      if (seq !== hintSeq) return;

      if (!response.ok || !data || typeof data.clock !== 'string') {
        lastParsed = null;
        showHintError(
          (data && data.error) || 'Не понял время. Попробуй ещё раз.'
        );
        return;
      }

      lastParsed = { seconds: data.seconds, clock: data.clock };
      renderParseHint();
    } catch (error) {
      if (error && error.name === 'AbortError') return;
      if (seq !== hintSeq) return;
      lastParsed = null;
      showHintError(
        'Не получилось проверить время. Проверь, что программа запущена.'
      );
    } finally {
      if (parseController === controller) parseController = null;
    }
  }

  function releaseObjectUrl() {
    if (objectUrl) {
      URL.revokeObjectURL(objectUrl);
      objectUrl = null;
    }
  }

  function resetPreview() {
    releaseObjectUrl();
    result = null;
    previewImg.hidden = true;
    previewImg.removeAttribute('src');
    emptyState.hidden = false;
    previewLoading.hidden = true;
    resultMeta.hidden = true;
    fpsNote.hidden = true;
    fpsNote.textContent = '';
    setResultError('');
    downloadRow.hidden = true;
    downloadGif.removeAttribute('href');
    downloadGif.removeAttribute('download');
    downloadZip.disabled = false;
    downloadZip.textContent = '🗂️ Кадры для Scratch (ZIP)';
  }

  function setGenerating(loading) {
    busy = loading;
    generateBtn.disabled = loading;
    generateBtn.classList.toggle('is-loading', loading);
    generateLabel.textContent = loading ? 'Рисую GIF…' : '✨ Создать GIF';
  }

  function currentConfig() {
    return {
      time: timeInput.value.trim(),
      mode: state.mode,
      size: state.size,
      theme: state.theme,
      fps: state.fps,
    };
  }

  function fpsLabel(fps) {
    return fps === 1 ? '1 кадр/с' : `${fps} кадров/с`;
  }

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    if (busy) return;

    setFormError('');
    const config = currentConfig();
    if (!config.time) {
      setFormError('Сначала напиши время, например: 1м 59с.');
      timeInput.focus();
      return;
    }

    resetPreview();
    setGenerating(true);
    emptyState.hidden = true;
    previewLoading.hidden = false;
    setStatus('loading', 'рисую…');

    try {
      const response = await fetch('/api/gif', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(config),
      });

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(
          (data && data.error) || 'Не получилось создать GIF. Попробуй ещё раз.'
        );
      }

      const blob = await response.blob();
      if (!blob.size) {
        throw new Error('Получилась пустая картинка. Попробуй ещё раз.');
      }

      const seconds = Number(response.headers.get('X-Seconds'));
      const frames = Number(response.headers.get('X-Frames'));
      const actualFps = Number(response.headers.get('X-Fps-Actual')) || config.fps;
      const requestedFps = Number(response.headers.get('X-Fps-Requested')) || config.fps;

      objectUrl = URL.createObjectURL(blob);
      previewImg.src = objectUrl;
      previewImg.hidden = false;
      previewLoading.hidden = true;
      emptyState.hidden = true;

      metaSize.textContent = `${config.size}×${config.size}`;
      metaFrames.textContent = `Кадров: ${Number.isFinite(frames) ? frames : '—'}`;
      metaFps.textContent = fpsLabel(actualFps);
      metaFile.textContent = formatBytes(blob.size);
      resultMeta.hidden = false;

      if (actualFps < requestedFps) {
        fpsNote.textContent =
          `Плавность снижена до ${fpsLabel(actualFps)}: так файл получится легче.`;
        fpsNote.hidden = false;
      } else {
        fpsNote.hidden = true;
        fpsNote.textContent = '';
      }

      const safeSeconds = Number.isFinite(seconds) ? seconds : 0;
      const filename =
        `timer-${safeSeconds}s-${config.mode}-${config.size}-${config.theme}.gif`;
      downloadGif.href = objectUrl;
      downloadGif.download = filename;
      downloadRow.hidden = false;

      result = {
        config,
        seconds: safeSeconds,
        frames,
        actualFps,
        filename,
      };

      setStatus('ready', 'готово');
      setResultError('');

      if (mobileLayout.matches) {
        previewCard.scrollIntoView({
          behavior: reduceMotion ? 'auto' : 'smooth',
          block: 'start',
        });
      }
    } catch (error) {
      resetPreview();
      setStatus('error', 'не вышло');
      setFormError(
        friendlyError(error, 'Не получилось создать GIF. Попробуй ещё раз.')
      );
      formError.scrollIntoView({
        behavior: reduceMotion ? 'auto' : 'smooth',
        block: 'nearest',
      });
    } finally {
      setGenerating(false);
      previewLoading.hidden = true;
      if (!result) emptyState.hidden = false;
    }
  });

  downloadZip.addEventListener('click', async () => {
    if (zipBusy || !result) return;
    const snapshot = result;
    zipBusy = true;
    downloadZip.disabled = true;
    downloadZip.textContent = 'Собираю кадры…';
    setResultError('');

    if (zipController) zipController.abort();
    const controller = new AbortController();
    zipController = controller;

    try {
      const response = await fetch('/api/frames', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(snapshot.config),
        signal: controller.signal,
      });

      if (!response.ok) {
        const data = await response.json().catch(() => null);
        throw new Error(
          (data && data.error) || 'Не получилось собрать кадры. Попробуй ещё раз.'
        );
      }

      const blob = await response.blob();
      const zipUrl = URL.createObjectURL(blob);
      const link = document.createElement('a');
      const seconds = Number(response.headers.get('X-Seconds')) || snapshot.seconds;
      link.href = zipUrl;
      link.download =
        `timer-${seconds}s-${snapshot.config.mode}-` +
        `${snapshot.config.size}-${snapshot.config.theme}-frames.zip`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(zipUrl), 4000);
    } catch (error) {
      if (!error || error.name !== 'AbortError') {
        if (result === snapshot) {
          setResultError(
            friendlyError(error, 'Не получилось собрать кадры. Попробуй ещё раз.')
          );
        }
      }
    } finally {
      zipBusy = false;
      if (zipController === controller) zipController = null;
      if (result === snapshot) {
        downloadZip.disabled = false;
        downloadZip.textContent = '🗂️ Кадры для Scratch (ZIP)';
      }
    }
  });

  document.querySelectorAll('[data-group]').forEach((button) => {
    button.addEventListener('click', () => {
      const group = button.dataset.group;
      if (!group || !(group in state)) return;

      document.querySelectorAll(`[data-group="${group}"]`).forEach((other) => {
        const active = other === button;
        other.classList.toggle('is-active', active);
        other.setAttribute('aria-pressed', active ? 'true' : 'false');
      });

      const raw = button.dataset.value || '';
      state[group] = numericGroups.has(group) ? Number(raw) : raw;

      if (group === 'mode' && lastParsed) renderParseHint();
    });
  });

  document.querySelectorAll('[data-preset]').forEach((button) => {
    button.addEventListener('click', () => {
      timeInput.value = button.dataset.preset || '';
      timeInput.dispatchEvent(new Event('input', { bubbles: true }));
      timeInput.focus();
    });
  });

  timeInput.addEventListener('input', () => {
    lastParsed = null;
    hintSeq += 1;
    if (parseController) {
      parseController.abort();
      parseController = null;
    }
    window.clearTimeout(hintTimer);

    if (!timeInput.value.trim()) {
      renderParseHint();
      return;
    }

    parseHint.textContent = 'Проверяю время…';
    parseHint.className = 'hint';
    hintTimer = window.setTimeout(checkTime, 220);
  });

  renderParseHint();
  checkTime();
})();
