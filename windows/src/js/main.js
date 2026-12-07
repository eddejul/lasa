// Sensus (tidigare Läsa) för Windows: start, flikarna Bibliotek, Sparade ord och Om ordboken, och läsaren.

import { renderAbout } from './about.js';
import { checkDictionary, dictionary } from './context.js';
import { onOpenFiles, pendingRead, pendingTake } from './backend.js';
import { ACCEPT_ATTRIBUTE, importFiles, renderLibrary, selectedFolder } from './library.js';
import { setAboutHandler } from './popup.js';
import { closeReader, isReaderOpen, openReader } from './reader.js';
import { renderSavedWords } from './savedwords.js';
import { renderSettings } from './settings.js';
import { blockBrowserKeys, showShortcuts, toggleFullscreen } from './shortcuts.js';
import { getBook, openStore, settings } from './store.js';
import { syncSoon, syncState } from './sync.js';
import { applyTheme, cycleTheme } from './theme.js';
import { el, replace, toast } from './ui.js';
import { openWishes, wishButton } from './wishes.js';

const app = document.getElementById('app');
const TABS = [
  { id: 'library', title: 'Bibliotek' },
  { id: 'saved', title: 'Sparade ord' },
  { id: 'about', title: 'Om ordboken' },
  { id: 'settings', title: 'Inställningar' },
];
let currentTab = null;

// Ett enda filval för hela appen: knappen Lägg till böcker och Ctrl och O.
let pendingFolder = '';
const fileInput = el('input', { type: 'file', multiple: true, accept: ACCEPT_ATTRIBUTE, hidden: true, dataset: { testid: 'file-input' } });
fileInput.addEventListener('change', async () => {
  const files = [...fileInput.files];
  const folder = pendingFolder;
  pendingFolder = '';
  fileInput.value = '';
  if (await importFiles(files, { folder }) && currentTab === 'library') showTab('library');
});

function chooseFiles(folder = '') {
  pendingFolder = folder || '';
  fileInput.click();
}

async function showTab(tab) {
  await closeReader();
  currentTab = tab;
  document.title = 'Sensus';
  const content = el('main', { class: 'main-content', dataset: { view: tab } });
  const header = el('header', { class: 'toolbar main-toolbar' },
    el('div', { class: 'app-name' }, 'Sensus'),
    el('nav', { class: 'tabs' }, TABS.map((item) => el('button', {
      class: `tab${item.id === tab ? ' selected' : ''}`, onclick: () => showTab(item.id), dataset: { testid: `tab-${item.id}` },
    }, item.title))),
    el('div', { class: 'toolbar-spacer' }),
    wishButton(),
    el('button', { class: 'toolbar-button', onclick: () => showShortcuts(), title: 'Tangentbordsgenvägar (?)',
      'aria-label': 'Tangentbordsgenvägar', dataset: { testid: 'shortcuts-button' } }, '?'),
    tab === 'library' ? el('button', { class: 'button primary', onclick: () => chooseFiles(), title: 'Lägg till böcker (Ctrl och O)',
      dataset: { testid: 'add-books' } }, 'Lägg till böcker') : null);
  replace(app, header, content);
  if (tab === 'library') await renderLibrary(content, { onOpen: openBook, onAdd: (folder) => chooseFiles(folder) });
  else if (tab === 'saved') await renderSavedWords(content);
  else if (tab === 'settings') await renderSettings(content);
  else await renderAbout(content);
}

/** Sparade ord eller Om ordboken som en ruta över läsaren, så att man inte tappar sin plats. */
function openModal(title, render) {
  const layer = document.getElementById('modal-layer');
  const body = el('div', { class: 'modal-content' });
  const close = () => {
    backdrop.remove();
    document.removeEventListener('keydown', onKey, true);
  };
  const onKey = (event) => {
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      close();
    }
  };
  const backdrop = el('div', { class: 'modal-backdrop', onclick: (event) => { if (event.target === backdrop) close(); } },
    el('div', { class: 'modal-panel', role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
      el('div', { class: 'panel-head' }, el('h2', {}, title),
        el('button', { class: 'popup-close', onclick: close, 'aria-label': 'Stäng' }, '×')),
      body));
  layer.append(backdrop);
  document.addEventListener('keydown', onKey, true);
  render(body);
}

async function openBook(id) {
  const book = await getBook(id);
  if (!book) {
    toast('Boken finns inte längre i biblioteket.');
    showTab('library');
    return;
  }
  currentTab = null;
  document.title = `${book.title} · Sensus`;
  const container = el('div', { class: 'reader-container' });
  replace(app, container);
  await openReader(container, book, {
    onAppKey: handleAppKey,
    onBack: () => showTab('library'),
    onSavedWords: () => openModal('Sparade ord', renderSavedWords),
    onAbout: () => openModal('Om ordboken', renderAbout),
    onSettings: () => openModal('Inställningar', renderSettings),
  });
}

// Dra in filer var som helst i fönstret.
function setUpDrop() {
  const overlay = document.getElementById('drop-overlay');
  let depth = 0;
  const hasFiles = (event) => [...(event.dataTransfer?.types ?? [])].includes('Files');
  window.addEventListener('dragenter', (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    depth += 1;
    overlay.hidden = false;
  });
  window.addEventListener('dragover', (event) => {
    if (hasFiles(event)) event.preventDefault();
  });
  window.addEventListener('dragleave', (event) => {
    if (!hasFiles(event)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) overlay.hidden = true;
  });
  window.addEventListener('drop', async (event) => {
    if (!hasFiles(event)) return;
    event.preventDefault();
    depth = 0;
    overlay.hidden = true;
    // Drar man in filer i biblioteket när en mapp är vald, hamnar böckerna där.
    const folder = currentTab === 'library' ? selectedFolder() : '';
    const added = await importFiles([...event.dataTransfer.files], { folder });
    if (added && currentTab === 'library') showTab('library');
  });
}

/** Öppna med i Utforskaren: böckerna läggs till (om de inte redan finns) och den första öppnas. */
async function openPendingFiles() {
  let list = [];
  try {
    list = await pendingTake();
  } catch {
    return;
  }
  if (!list?.length) return;
  const files = [];
  for (const [index, item] of list.entries()) {
    try {
      files.push(new File([await pendingRead(index)], item.name));
    } catch (error) {
      toast(`${item.name} kunde inte läsas (${error?.message ?? error}).`);
    }
  }
  const ids = [];
  await importFiles(files, { ids });
  if (ids.length) await openBook(ids[0]);
  else if (currentTab === 'library') showTab('library');
}

/** Genvägar som gäller i hela appen. Läsaren skickar hit tangenter som trycks i ett EPUB-kapitel. */
export function handleAppKey(event) {
  if (event.defaultPrevented) return;
  const ctrl = event.ctrlKey || event.metaKey;
  const key = event.key ?? '';
  if (key === 'F11') {
    event.preventDefault();
    toggleFullscreen().catch((error) => toast(`Helskärm gick inte (${error?.message ?? error}).`));
    return;
  }
  if (ctrl && !event.altKey && key.toLowerCase() === 'o') {
    event.preventDefault();
    chooseFiles(currentTab === 'library' ? selectedFolder() : '');
    return;
  }
  // Ctrl och F och Ctrl och G sköts av läsaren. Utanför den gör de ingenting (inte webbvyns egen sökning).
  if (ctrl && !event.altKey && ['f', 'g'].includes(key.toLowerCase()) && !isReaderOpen()) {
    event.preventDefault();
    return;
  }
  if (ctrl || event.altKey) return;
  const target = event.target;
  if (/^(INPUT|TEXTAREA|SELECT)$/.test(target?.tagName ?? '') || target?.isContentEditable) return;
  if (document.querySelector('#modal-layer .modal-backdrop')) return;
  if (key === '?') {
    event.preventDefault();
    showShortcuts();
  } else if (key === 't' || key === 'T') {
    event.preventDefault();
    cycleTheme().then((title) => toast(`Tema: ${title}`, 2));
  } else if (key === 'ö' || key === 'Ö') {
    event.preventDefault();
    openWishes();
  }
}

/** Slår upp några ord i bakgrunden efter start, så att ordboksfilen och frågorna är varma och första
 *  dubbelklicket går lika fort som de följande. Inget sparas och inget visas. */
function warmDictionary() {
  setTimeout(async () => {
    for (const [word, language] of [['undersökningen', 'sv'], ['sprang', 'sv'], ['went', 'en'], ['libraries', 'en']]) {
      try {
        await dictionary.lookup(word, { language });
      } catch {
        return;
      }
    }
  }, 400);
}

async function start() {
  try {
    await openStore();
  } catch (error) {
    replace(app, el('div', { class: 'empty' }, el('p', {}, 'Sensus kunde inte öppna sina filer.'), el('p', { class: 'muted' }, String(error?.message ?? error))));
    return;
  }
  applyTheme(settings.theme);
  setAboutHandler(() => openModal('Om ordboken', renderAbout));
  setUpDrop();
  document.body.append(fileInput);
  blockBrowserKeys(window);
  document.addEventListener('keydown', handleAppKey);
  // Webbvyns egen högerklicksmeny (Uppdatera, Spara som och liknande) passar inte i appen.
  // Högerklick på ett ord i en bok slår upp ordet, det sköter läsarna själva.
  document.addEventListener('contextmenu', (event) => {
    if (!event.target.closest?.('input, textarea')) event.preventDefault();
  });
  const { error } = await checkDictionary();
  if (error) toast(error, 10);
  else warmDictionary();
  // Efter en synk visas hämtade ord direkt om Sparade ord är öppet.
  window.addEventListener('lasa-sync', () => {
    if (!syncState.running && currentTab === 'saved') {
      const content = app.querySelector('.main-content[data-view="saved"]');
      if (content) renderSavedWords(content);
    }
  });
  // Gör sökbar (P1): den nya filen syns direkt om biblioteket är framme, och rutan om något saknas kan öppna
  // Inställningar. En öppen bok stängs aldrig av det.
  window.addEventListener('lasa-library-changed', () => {
    if (currentTab === 'library' && !isReaderOpen()) showTab('library');
  });
  window.addEventListener('lasa-show-tab', (event) => {
    if (!isReaderOpen() && TABS.some((item) => item.id === event.detail)) showTab(event.detail);
  });
  await showTab('library');
  onOpenFiles(openPendingFiles);
  await openPendingFiles();
  syncSoon();
}

start();
