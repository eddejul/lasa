// Önskemål till Claude (Edvin 7 dec 2026): en anteckningsruta för ändringar han vill ha i Sensus, så att han
// kan skriva ner en idé utan att lämna appen. Skicka sparar önskemålet som en fil i Dokument\Sensus önskemål
// (Rust-delens wish_send) och startar Claude i bakgrunden på datorn (tools/onskemal/kor.py, kopplingen i
// koppling.json i samma mapp). Claude gör ändringen, provkör den, lägger in den och lägger en ny
// installationsfil i Hämtade filer. Rutan visar läget för varje önskemål och svaret, och en fråga från Claude
// besvaras i rutan. Knappen får en prick när något är klart eller Claude frågar något.

import { invoke } from './backend.js';
import { setSetting, settings } from './store.js';
import { el, replace, toast } from './ui.js';

const STATUS = {
  skickad: 'Skickat',
  'pågår': 'Claude arbetar',
  klar: 'Klart',
  'fråga': 'Fråga till dig',
  fel: 'Gick inte',
  besvarad: 'Besvarad',
};
// Lägen där Claude har lämnat ett svar som Edvin inte har sett.
const NEWS = new Set(['klar', 'fråga', 'fel']);
const buttons = new Set();
let watching = null;

/** Önskemålen, nyaste först: { kopplad, mapp, onskemal: [{ id, skapad, text, status, svar, svar_pa, uppdaterad }] }. */
async function listWishes() {
  const answer = await invoke('wish_list', {});
  const wishes = Array.isArray(answer?.onskemal) ? answer.onskemal.filter((wish) => wish && wish.id) : [];
  wishes.sort((a, b) => Number(b.skapad ?? 0) - Number(a.skapad ?? 0));
  return { connected: Boolean(answer?.kopplad), folder: answer?.mapp ?? '', wishes };
}

const seenUntil = () => Number(settings.wishesSeen ?? 0);
const hasNews = (wishes) => wishes.some((wish) => NEWS.has(wish.status) && Number(wish.uppdaterad ?? 0) > seenUntil());

/** Knappen Önskemål i verktygsraden (biblioteket och läsaren). */
export function wishButton() {
  const button = el('button', { class: 'toolbar-button wish-button', onclick: () => openWishes(),
    title: 'Skriv ett önskemål om Sensus till Claude (Ö)', dataset: { testid: 'wish-button' } }, 'Önskemål');
  buttons.add(button);
  refreshDots();
  if (!watching) watching = setInterval(refreshDots, 30000);
  return button;
}

// Knappar som inte längre finns på sidan släpps först efter läsningen: en ny knapp läggs in på sidan först
// efter att wishButton har gett den.
async function refreshDots() {
  if (!buttons.size) return;
  let news = false;
  try {
    news = hasNews((await listWishes()).wishes);
  } catch {
    return;
  }
  for (const button of [...buttons]) {
    if (button.isConnected) button.classList.toggle('has-news', news);
    else buttons.delete(button);
  }
}

const when = (millis) => {
  const date = new Date(Number(millis));
  if (Number.isNaN(date.getTime())) return '';
  const today = new Date();
  const time = date.toLocaleTimeString('sv-SE', { hour: '2-digit', minute: '2-digit' });
  if (date.toDateString() === today.toDateString()) return `i dag ${time}`;
  return `${date.toLocaleDateString('sv-SE', { day: 'numeric', month: 'short' })} ${time}`;
};

/** Skickar ett önskemål (eller ett svar på Claudes fråga) och säger hur det gick. Ger true när det sparades. */
async function send(text, replyTo = null) {
  let answer;
  try {
    answer = await invoke('wish_send', { text, replyTo });
  } catch (error) {
    toast(`Önskemålet kunde inte sparas (${error?.message ?? error}).`);
    return false;
  }
  if (answer?.startad) toast(replyTo ? 'Svaret är skickat till Claude.' : 'Skickat till Claude. Läs vidare, svaret kommer under Önskemål.', 5);
  else if (answer?.fel) toast(`Önskemålet är sparat, men Claude kunde inte startas: ${answer.fel}`);
  else toast('Önskemålet är sparat, men Sensus är inte kopplat till Claude på den här datorn än.');
  refreshDots();
  return true;
}

/** Rutan: textfältet överst, sedan tidigare önskemål med läge och svar. */
export function openWishes() {
  if (document.querySelector('[data-testid="wish-dialog"]')) return;
  const layer = document.getElementById('modal-layer');
  const input = el('textarea', { class: 'wish-input', rows: '5', 'aria-label': 'Önskemål',
    placeholder: 'Vad vill du ändra i Sensus? Till exempel: gör sidnumret nere till höger större.', dataset: { testid: 'wish-input' } });
  const sendButton = el('button', { class: 'button primary', disabled: true, dataset: { testid: 'wish-send' },
    title: 'Skicka (Ctrl och Enter)' }, 'Skicka till Claude');
  const note = el('p', { class: 'muted wish-note', dataset: { testid: 'wish-note' } });
  const list = el('div', { class: 'wish-list', dataset: { testid: 'wish-list' } });
  let timer = null;
  let latest = 0;

  const close = () => {
    clearInterval(timer);
    backdrop.remove();
    document.removeEventListener('keydown', onKey, true);
    if (latest > seenUntil()) setSetting('wishesSeen', latest).then(refreshDots, refreshDots);
  };
  const onKey = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  };
  const submit = async () => {
    const text = input.value.trim();
    if (!text) return;
    sendButton.disabled = true;
    if (await send(text)) {
      input.value = '';
      close();
    } else {
      sendButton.disabled = false;
    }
  };
  input.addEventListener('input', () => { sendButton.disabled = !input.value.trim(); });
  input.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      submit();
    }
  });
  sendButton.addEventListener('click', submit);

  const render = async () => {
    let state;
    try {
      state = await listWishes();
    } catch (error) {
      replace(note, `Önskemålen kunde inte läsas (${error?.message ?? error}).`);
      return;
    }
    latest = Math.max(latest, ...state.wishes.map((wish) => Number(wish.uppdaterad ?? 0)));
    replace(note, state.connected
      ? 'Claude börjar direkt i bakgrunden på datorn. När ändringen är klar ligger en ny installationsfil i Hämtade filer, och svaret står här.'
      : 'Sensus är inte kopplat till Claude på den här datorn än. Önskemålen sparas ändå i Dokument, i mappen Sensus önskemål.');
    // Ett svarsfält som Edvin skriver i ritas inte om.
    if (list.contains(document.activeElement) && document.activeElement.tagName === 'TEXTAREA') return;
    const byId = new Map(state.wishes.map((wish) => [String(wish.id), wish]));
    replace(list, state.wishes.length ? state.wishes.map((wish) => renderWish(wish, byId))
      : el('p', { class: 'muted' }, 'Inga önskemål än.'));
  };

  const renderWish = (wish, byId) => {
    const status = STATUS[wish.status] ? wish.status : 'skickad';
    const original = wish.svar_pa ? byId.get(String(wish.svar_pa)) : null;
    const isNew = NEWS.has(status) && Number(wish.uppdaterad ?? 0) > seenUntil();
    let reply = null;
    if (status === 'fråga') {
      const field = el('textarea', { class: 'wish-input small', rows: '2', 'aria-label': 'Ditt svar till Claude',
        placeholder: 'Ditt svar', dataset: { testid: 'wish-reply-input' } });
      const button = el('button', { class: 'button primary', dataset: { testid: 'wish-reply' } }, 'Svara');
      const answer = async () => {
        const text = field.value.trim();
        if (!text) return;
        button.disabled = true;
        if (await send(text, String(wish.id))) await render();
        else button.disabled = false;
      };
      button.addEventListener('click', answer);
      field.addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && (event.ctrlKey || event.metaKey)) {
          event.preventDefault();
          answer();
        }
      });
      reply = el('div', { class: 'wish-reply' }, field, button);
    }
    const retry = status === 'fel' ? el('button', { class: 'link-button', dataset: { testid: 'wish-retry' }, onclick: async () => {
      try {
        const answer = await invoke('wish_retry', { id: String(wish.id) });
        toast(answer?.startad ? 'Claude försöker igen.' : 'Önskemålet ligger kvar, men Claude kunde inte startas.');
      } catch (error) {
        toast(`Det gick inte att försöka igen (${error?.message ?? error}).`);
      }
      render();
    } }, 'Försök igen') : null;
    return el('article', { class: `wish status-${status}${isNew ? ' is-new' : ''}`, dataset: { testid: 'wish', status } },
      el('div', { class: 'wish-head' },
        el('span', { class: 'wish-status' }, STATUS[status]),
        el('span', { class: 'muted' }, when(wish.skapad)),
        original ? el('span', { class: 'muted' }, `svar på önskemålet ${when(original.skapad)}`) : null),
      el('p', { class: 'wish-text' }, String(wish.text ?? '')),
      wish.svar ? el('div', { class: 'wish-answer', dataset: { testid: 'wish-answer' } },
        el('span', { class: 'wish-from' }, status === 'fråga' ? 'Claude frågar' : 'Claude'),
        el('p', {}, String(wish.svar))) : null,
      reply,
      retry);
  };

  const backdrop = el('div', { class: 'modal-backdrop', onclick: (event) => { if (event.target === backdrop) close(); } },
    el('div', { class: 'modal-panel wish-panel', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Önskemål till Claude',
      dataset: { testid: 'wish-dialog' } },
    el('div', { class: 'panel-head' }, el('h2', {}, 'Önskemål till Claude'),
      el('button', { class: 'popup-close', onclick: close, 'aria-label': 'Stäng' }, '×')),
    el('div', { class: 'modal-content' },
      input,
      el('div', { class: 'wish-actions' }, note, sendButton),
      el('h3', { class: 'panel-subhead' }, 'Tidigare önskemål'),
      list)));
  layer.append(backdrop);
  document.addEventListener('keydown', onKey, true);
  input.focus();
  render();
  timer = setInterval(render, 4000);
}
