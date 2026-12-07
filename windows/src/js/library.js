// Biblioteket: lista, lägg till (knapp eller dra in filer) och ta bort.
// Filerna kopieras in i appens egen mapp och heter efter SHA-256 av innehållet (gemener, 64 tecken), samma
// kontrollsumma som iPaden använder för synken. Varje bok har dessutom ett eget id som aldrig ändras (G3).
// Indelningssystemet (önskemål 2026-12-07): mappar läggs till i en sidopanel, och en bok kan flyttas till en
// mapp. Trädets logik ligger i foldertree.js.

import { deleteBookFile, storeBookFile } from './backend.js';
import { bookErrorMessage, isUnreadable, unreadable } from './bookerrors.js';
import { closePdf, openPdf } from './pdfjs.js';
import { matchFile, uniqueName } from './bookmatch.js';
import { makeSearchable } from './ocr.js';
import { addBook, addFolder, bookRegistry, contentId, deleteFolder, listBooks, listFolders,
  markBookMissing, moveBookToFolder, moveFolder, renameFolder, restoreBook, setBookFile } from './store.js';
import { htmlTitle } from './textbook.js';
import { allowedParents, booksInFolder, buildTree, cleanFolderName, countInFolder, folderPath } from './foldertree.js';
import { choiceDialog, confirmDialog, el, promptDialog, replace, statusBox, toast } from './ui.js';

// Samma filtyper som på iPaden: PDF, EPUB och text (txt, md, rtf, html).
export const ACCEPTED = ['pdf', 'epub', 'txt', 'md', 'rtf', 'html'];
export const ACCEPT_ATTRIBUTE = '.pdf,.epub,.txt,.md,.markdown,.rtf,.html,.htm';
const TEXT_FORMATS = ['txt', 'md', 'rtf', 'html'];

export function extensionOf(name) {
  const ext = String(name).split('.').pop().toLowerCase();
  if (ext === 'markdown') return 'md';
  if (ext === 'htm') return 'html';
  return ext;
}

export async function sha256(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

const stripExtension = (name) => String(name).replace(/\.[^.]+$/, '');

function textOf(value) {
  if (!value) return '';
  if (typeof value === 'string') return value;
  if (Array.isArray(value)) return value.map(textOf).filter((t) => t).join(', ');
  if (typeof value === 'object') {
    if ('name' in value) return textOf(value.name);
    const values = Object.values(value);
    return values.length ? textOf(values[0]) : '';
  }
  return String(value);
}

const COVER_WIDTH = 240;

/** En liten JPEG av en bild eller canvas, för omslaget i biblioteket. */
function thumbnail(source, width, height) {
  const scale = COVER_WIDTH / width;
  const canvas = document.createElement('canvas');
  canvas.width = COVER_WIDTH;
  canvas.height = Math.round(height * scale);
  const context = canvas.getContext('2d');
  context.fillStyle = '#ffffff';
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(source, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', 0.82);
}

async function pdfCover(pdf) {
  const page = await pdf.getPage(1);
  const base = page.getViewport({ scale: 1 });
  const viewport = page.getViewport({ scale: (COVER_WIDTH * 1.5) / base.width });
  const canvas = document.createElement('canvas');
  canvas.width = Math.floor(viewport.width);
  canvas.height = Math.floor(viewport.height);
  await page.render({ canvasContext: canvas.getContext('2d', { alpha: false }), viewport }).promise;
  return thumbnail(canvas, canvas.width, canvas.height);
}

async function blobCover(blob) {
  const url = URL.createObjectURL(blob);
  try {
    const image = new Image();
    image.src = url;
    await image.decode();
    if (!image.naturalWidth) return '';
    return thumbnail(image, image.naturalWidth, image.naturalHeight);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Titel, författare och omslag ur filen. Titeln blir filnamnet om filen inte har någon.
 *  En PDF tas över av pdf.js (bytes går inte att använda efteråt), så att boken inte kopieras.
 *  Kastar ett fel bara om filen aldrig kommer att gå att öppna (låst eller trasig, se bookerrors.js). */
async function readMetadata(bytes, ext, fileName) {
  const result = { title: stripExtension(fileName), author: '', cover: '' };
  try {
    if (ext === 'pdf') {
      const pdf = await openPdf(bytes);
      try {
        const { info } = await pdf.getMetadata();
        result.title = (info?.Title || '').trim() || result.title;
        result.author = (info?.Author || '').trim();
        result.cover = await pdfCover(pdf).catch(() => '');
      } finally {
        await closePdf(pdf);
      }
    } else if (ext === 'epub') {
      const { makeBook } = await import('../vendor/foliate-js/view.js');
      let book;
      try {
        book = await makeBook(new File([bytes], 'bok.epub', { type: 'application/epub+zip' }));
      } catch (error) {
        console.warn(error);
        throw unreadable('filen är trasig eller ingen riktig EPUB, så den går inte att öppna.');
      }
      result.title = textOf(book.metadata?.title).trim() || result.title;
      result.author = textOf(book.metadata?.author).trim();
      const cover = await Promise.resolve(book.getCover?.()).catch(() => null);
      if (cover) result.cover = await blobCover(cover).catch(() => '');
      book.destroy?.();
    } else if (ext === 'html') {
      result.title = htmlTitle(bytes) || result.title;
    }
  } catch (error) {
    if (isUnreadable(error)) throw error;
    console.warn('Kunde inte läsa bokens uppgifter', error);
  }
  return result;
}

const sameName = (a, b) => String(a).toLowerCase() === String(b).toLowerCase();

/** Frågan när en annan bok i biblioteket heter likadant (som på iPaden, BookImporter.swift). */
function askNameTaken(name) {
  return choiceDialog({
    title: `Det finns redan en bok som heter ${name}`,
    message: 'Ersätt den, eller behåll båda? Ersätter du den kan markeringar, anteckningar och läsposition följa med till den nya filen.',
    choices: [
      { label: 'Ersätt och behåll markeringarna', value: 'keep', kind: 'primary' },
      { label: 'Ersätt och börja om', value: 'startOver', kind: 'danger' },
      { label: 'Behåll båda', value: 'both' },
      { label: 'Avbryt', value: 'cancel' },
    ],
  });
}

/** Ny version av boken, behåll markeringarna? (som på iPaden, LibraryViewController.swift). Båda filnamnen
 *  visas (fynd 12): liknande namn räknar bort siffror, så "Föreläsning 3" och "Föreläsning 4" ger också
 *  frågan, och då ska det synas att det är två olika filer. */
function askNewVersion(name, old) {
  const message = sameName(name, old)
    ? 'Filen har samma namn som en bok som du tagit bort ur biblioteket. Är det en ny version av den, så kan markeringar, anteckningar och läsposition följa med.'
    : 'Filen har ett liknande namn som en bok som du tagit bort ur biblioteket. Är det en ny version av den, så kan markeringar, anteckningar och läsposition följa med. Är det en annan bok, välj Nej, börja om.';
  return choiceDialog({
    title: 'Ny version av boken',
    message,
    details: [{ label: 'Borttagen bok', value: old }, { label: 'Ny fil', value: name }],
    choices: [
      { label: 'Behåll markeringarna', value: 'keep', kind: 'primary' },
      { label: 'Nej, börja om', value: 'new' },
    ],
  });
}

/** Lägger till filer i biblioteket. Ger antalet nya (eller nya versioner av) böcker. Medan filerna läses in
 *  visas hur långt det har kommit ("Lägger till 3 av 7"). Varje fil jämförs med bokregistret (G3,
 *  bookmatch.js): samma innehåll läggs inte till igen, ett upptaget namn ger frågan Ersätt eller Behåll båda,
 *  och en bok som tagits bort kommer tillbaka med markeringar och läsposition. folder: om satt läggs nya
 *  böcker i den mappen (den valda mappen när du lägger till böcker från sidopanelen). */
export async function importFiles(files, { ids = null, folder = '' } = {}) {
  let added = 0;
  const list = [...files];
  const status = list.length ? statusBox() : null;
  for (const [index, file] of list.entries()) {
    status?.set(list.length > 1 ? `Lägger till ${index + 1} av ${list.length}: ${file.name}` : `Lägger till ${file.name} ...`);
    const ext = extensionOf(file.name);
    if (!ACCEPTED.includes(ext)) {
      toast(`${file.name} kan inte läsas. Sensus tar PDF, EPUB och text (txt, md, rtf, html).`);
      continue;
    }
    let stored = null;
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      const size = bytes.length;
      const hash = await sha256(bytes);
      const modified = Math.floor((file.lastModified || 0) / 1000);
      const records = await bookRegistry();
      const match = matchFile({ name: file.name, sha256: hash }, records);
      if (match.kind === 'exists') {
        if (ids) ids.push(match.book.id);
        else toast(sameName(match.book.fileName, file.name) ? `${file.name} finns redan i biblioteket.`
          : `${file.name} finns redan i biblioteket som ${match.book.fileName}.`);
        continue;
      }
      let action = match.kind === 'restore' ? 'restore' : 'new';
      // En bok som bara fanns kvar som markeringar (borttagen i version 0.7.0 eller äldre, fynd 5, se moves i
      // statements.json) har ingen filtyp, titel eller filnamn. Den kommer tillbaka med sitt id och får filens.
      if (action === 'restore' && !match.book.ext) action = 'keep';
      let fileName = file.name;
      if (match.kind === 'nameTaken') {
        action = await askNameTaken(file.name);
        if (!action || action === 'cancel') continue;
        if (action === 'both') fileName = uniqueName(file.name, records);
      } else if (match.kind === 'newVersion') {
        action = await askNewVersion(file.name, match.book.fileName);
        if (!action) continue;
      }
      // Filen sparas först, eftersom pdf.js tar över byten när titel och omslag läses. Den heter efter
      // kontrollsumman (<sha256>.<ext>), bokens id står bara i databasen.
      await storeBookFile(hash, ext, bytes);
      stored = { id: hash, ext };
      let id = match.book?.id;
      if (action === 'restore') {
        await restoreBook(id, file.name, modified);
      } else {
        const meta = await readMetadata(bytes, ext, fileName);
        const book = { title: meta.title, author: meta.author, format: TEXT_FORMATS.includes(ext) ? 'text' : ext, ext,
          fileName, size, cover: meta.cover, sha256: hash, modified };
        if (action === 'keep') {
          // Ny version med samma id: markeringar, anteckningar och läsposition följer med.
          await setBookFile(id, book);
          if (contentId(match.book) !== hash) await deleteBookFile(contentId(match.book), match.book.ext).catch(() => {});
        } else {
          id = crypto.randomUUID().toLowerCase();
          await addBook({ id, ...book });
          if (action === 'startOver') {
            // Ersätt och börja om: den gamla boken tas bort ur biblioteket (raden och markeringarna finns kvar).
            await markBookMissing(match.book.id);
            await deleteBookFile(contentId(match.book), match.book.ext).catch(() => {});
          }
        }
      }
      // Den valda mappen i sidopanelen: nya böcker läggs där direkt. Är det en bok som funnits förr
      // (restore eller keep) behålls dess egen mapp.
      if (folder && action === 'new') await moveBookToFolder(id, folder);
      stored = null;
      added += 1;
      ids?.push(id);
    } catch (error) {
      console.error(error);
      toast(isUnreadable(error) ? bookErrorMessage(error, file.name)
        : `${file.name} kunde inte läggas till (${error?.message ?? error}).`);
      if (stored) await deleteBookFile(stored.id, stored.ext).catch(() => {});
    }
  }
  status?.close();
  if (added) toast(added === 1 ? 'En bok lades till.' : `${added} böcker lades till.`);
  return added;
}

const FORMAT_NAMES = { pdf: 'PDF', epub: 'EPUB', text: 'Text' };

function progressText(book) {
  if (!book.opened) return 'Inte öppnad än';
  const percent = Math.round((book.progress || 0) * 100);
  return percent >= 100 ? 'Utläst' : `${percent} % läst`;
}

// Den mapp användaren senast tittade i. Sparas bara i minnet: en ny start öppnar Alla böcker.
let currentFolder = '';

/** Frågan Flytta boken till en mapp: öppnar en lista över alla mappar plus Alla böcker. */
async function chooseFolderForBook(folders, book) {
  if (!folders.length) {
    const create = await confirmDialog({ title: 'Inga mappar än',
      message: 'Lägg till en mapp först (knappen Ny mapp i sidopanelen), så kan boken flyttas dit.',
      confirm: 'Ny mapp', cancel: 'Avbryt' });
    if (!create) return null;
    const name = await promptDialog({ title: 'Ny mapp', message: 'Vad ska mappen heta?',
      placeholder: 'Reta30, Personligt ...', confirm: 'Skapa' });
    const cleaned = cleanFolderName(name);
    if (!cleaned) return null;
    const folder = await addFolder({ name: cleaned });
    return folder.id;
  }
  const rows = [];
  const walk = (list, depth) => {
    for (const folder of list) {
      rows.push({ id: folder.id, label: `${'   '.repeat(depth)}${folder.name}` });
      walk(folder.children, depth + 1);
    }
  };
  walk(buildTree(folders), 0);
  const choices = [
    { label: 'Alla böcker (ingen mapp)', value: '' },
    ...rows.map((row) => ({ label: row.label, value: row.id })),
    { label: 'Avbryt', value: null },
  ];
  // Markerar nuvarande val som primär, så att Enter behåller platsen.
  const current = book.folder || '';
  for (const choice of choices) if (choice.value === current) choice.kind = 'primary';
  const answer = await choiceDialog({ title: `Flytta ${book.title}`,
    message: 'Välj en mapp, eller Alla böcker för ingen mapp alls.', choices });
  return answer === null || answer === current ? null : answer;
}

/** Lägger till en ny mapp. parent: id för föräldramappen, eller '' för roten. */
async function promptNewFolder(parent = '') {
  const name = await promptDialog({ title: parent ? 'Ny undermapp' : 'Ny mapp',
    message: parent ? 'Vad ska undermappen heta? (till exempel DK1 eller Uppgift 1)' : 'Vad ska mappen heta? (till exempel Reta30 eller Personligt)',
    placeholder: parent ? 'DK1, Uppgift 1 ...' : 'Reta30, Personligt ...', confirm: 'Skapa' });
  const cleaned = cleanFolderName(name);
  if (!cleaned) return null;
  return addFolder({ parent, name: cleaned });
}

/** Byt namn på en mapp. */
async function promptRename(folder) {
  const name = await promptDialog({ title: `Byt namn på ${folder.name}`, value: folder.name, confirm: 'Spara' });
  const cleaned = cleanFolderName(name);
  if (!cleaned || cleaned === folder.name) return false;
  await renameFolder(folder.id, cleaned);
  return true;
}

/** Ta bort en mapp. Mappens innehåll flyttas till föräldern, så att inget försvinner. */
async function askDeleteFolder(folder, folders, books) {
  const total = countInFolder(folder.id, folders, books);
  const children = folders.filter((other) => other.parent === folder.id).length;
  const parts = [];
  if (total) parts.push(total === 1 ? '1 bok' : `${total} böcker`);
  if (children) parts.push(children === 1 ? '1 undermapp' : `${children} undermappar`);
  const where = folder.parent ? 'till föräldramappen' : 'till Alla böcker';
  const detail = parts.length ? `Innehållet (${parts.join(' och ')}) flyttas ${where}.` : 'Mappen är tom.';
  return confirmDialog({ title: `Ta bort ${folder.name}?`, message: detail, confirm: 'Ta bort', danger: true });
}

function folderCard(folder, folders, books, onSelect) {
  const count = countInFolder(folder.id, folders, books);
  return el('button', { class: 'folder-card', dataset: { testid: 'folder-card', folderId: folder.id },
    title: `Öppna ${folder.name}`, onclick: () => onSelect(folder.id) },
  el('span', { class: 'folder-card-icon', 'aria-hidden': 'true' }, '📁'),
  el('span', { class: 'folder-card-name' }, folder.name),
  el('span', { class: 'folder-card-count' }, count === 1 ? '1 bok' : `${count} böcker`));
}

function treeRow(node, selectedId, onSelect, expanded, toggleExpanded) {
  const hasChildren = node.children.length > 0;
  const isOpen = expanded.has(node.id);
  const classes = ['folder-tree-row'];
  if (node.id === selectedId) classes.push('selected');
  const twisty = el('button', { class: `tree-twisty${hasChildren ? '' : ' empty'}`,
    'aria-label': isOpen ? 'Fäll ihop' : 'Fäll ut', tabindex: hasChildren ? '0' : '-1',
    onclick: (event) => { event.stopPropagation(); if (hasChildren) toggleExpanded(node.id); } },
  hasChildren ? (isOpen ? '▾' : '▸') : '');
  const label = el('button', { class: 'tree-label', onclick: () => onSelect(node.id),
    dataset: { testid: 'folder-tree-row', folderId: node.id } },
  el('span', { class: 'folder-icon', 'aria-hidden': 'true' }, '📁'),
  el('span', { class: 'folder-name' }, node.name));
  const children = hasChildren && isOpen
    ? el('div', { class: 'folder-tree-children' },
      node.children.map((child) => treeRow(child, selectedId, onSelect, expanded, toggleExpanded)))
    : null;
  return el('div', { class: classes.join(' ') },
    el('div', { class: 'folder-tree-row-inner' }, twisty, label),
    children);
}

/** Sidopanelen med Alla böcker och mappträdet. */
function renderSidebar({ folders, books, selectedId, expanded, onSelect, onToggle, onNewFolder, onRename, onDelete, onMove }) {
  const tree = buildTree(folders);
  const allRow = el('button', { class: `tree-label tree-root${selectedId === '' ? ' selected' : ''}`,
    onclick: () => onSelect(''), dataset: { testid: 'folder-root' } },
  el('span', { class: 'folder-icon', 'aria-hidden': 'true' }, '📚'),
  el('span', { class: 'folder-name' }, 'Alla böcker'),
  el('span', { class: 'folder-count' }, String(books.length)));
  const selectedFolder = folders.find((folder) => folder.id === selectedId) || null;
  const actions = el('div', { class: 'sidebar-actions' },
    el('button', { class: 'button small', dataset: { testid: 'new-folder-root' },
      onclick: () => onNewFolder('') }, 'Ny mapp'),
    selectedFolder ? el('button', { class: 'button small', dataset: { testid: 'new-subfolder' },
      onclick: () => onNewFolder(selectedFolder.id) }, 'Ny undermapp') : null,
    selectedFolder ? el('button', { class: 'button small', dataset: { testid: 'rename-folder' },
      onclick: () => onRename(selectedFolder) }, 'Byt namn') : null,
    selectedFolder ? el('button', { class: 'button small', dataset: { testid: 'move-folder' },
      onclick: () => onMove(selectedFolder) }, 'Flytta mapp') : null,
    selectedFolder ? el('button', { class: 'button small danger', dataset: { testid: 'delete-folder' },
      onclick: () => onDelete(selectedFolder) }, 'Ta bort mapp') : null);
  return el('aside', { class: 'library-sidebar', dataset: { testid: 'library-sidebar' } },
    el('div', { class: 'sidebar-head' }, el('h2', {}, 'Mappar')),
    el('div', { class: 'folder-tree', dataset: { testid: 'folder-tree' } },
      el('div', { class: 'tree-root-row' }, allRow),
      tree.map((node) => treeRow(node, selectedId, onSelect, expanded, onToggle))),
    actions);
}

/** Välj en annan mapp att flytta mapp eller bok till. */
async function chooseFolderForFolder(folder, folders) {
  const allowed = allowedParents(folder.id, folders);
  const rows = [];
  const walk = (list, depth) => {
    for (const other of list) {
      if (allowed.has(other.id) && other.id !== folder.parent) {
        rows.push({ id: other.id, label: `${'   '.repeat(depth)}${other.name}` });
      }
      walk(other.children, depth + 1);
    }
  };
  walk(buildTree(folders), 0);
  const choices = [];
  if (folder.parent) choices.push({ label: 'Högst upp (Alla böcker)', value: '' });
  for (const row of rows) choices.push({ label: row.label, value: row.id });
  choices.push({ label: 'Avbryt', value: null });
  if (choices.length === 1) {
    toast('Det finns ingen annan mapp att flytta till.');
    return null;
  }
  const answer = await choiceDialog({ title: `Flytta ${folder.name}`,
    message: 'Välj en annan mapp, eller Högst upp för ingen mapp.', choices });
  return answer;
}

/** Ritar biblioteket i `container`. onOpen(id) öppnar en bok. */
export async function renderLibrary(container, { onOpen, onAdd }) {
  const books = await listBooks();
  const folders = await listFolders();
  const validFolderIds = new Set(folders.map((folder) => folder.id));
  if (currentFolder && !validFolderIds.has(currentFolder)) currentFolder = '';
  const expanded = window.__lasaFolderExpanded ?? (window.__lasaFolderExpanded = new Set());
  // Mappar som leder till den valda mappen hålls öppna, så att den syns.
  for (const folder of folderPath(currentFolder, folders)) expanded.add(folder.id);

  const rerender = () => renderLibrary(container, { onOpen, onAdd });

  const onSelect = (id) => { currentFolder = id || ''; rerender(); };
  const onToggle = (id) => {
    if (expanded.has(id)) expanded.delete(id);
    else expanded.add(id);
    rerender();
  };
  const onNewFolder = async (parent) => {
    const folder = await promptNewFolder(parent);
    if (!folder) return;
    if (parent) expanded.add(parent);
    currentFolder = folder.id;
    rerender();
  };
  const onRename = async (folder) => {
    if (await promptRename(folder)) rerender();
  };
  const onDelete = async (folder) => {
    if (!(await askDeleteFolder(folder, folders, books))) return;
    await deleteFolder(folder.id, folder.parent || '');
    if (currentFolder === folder.id) currentFolder = folder.parent || '';
    rerender();
  };
  const onMove = async (folder) => {
    const target = await chooseFolderForFolder(folder, folders);
    if (target === null || target === undefined) return;
    await moveFolder(folder.id, target, folder.position || 0);
    if (target) expanded.add(target);
    rerender();
  };
  const onMoveBook = async (book) => {
    const target = await chooseFolderForBook(folders, book);
    if (target === null) return;
    await moveBookToFolder(book.id, target);
    toast(target ? `Flyttade ${book.title} till ${folders.find((folder) => folder.id === target)?.name ?? 'mappen'}.`
      : `Flyttade ${book.title} till Alla böcker.`);
    rerender();
  };

  const sidebar = renderSidebar({ folders, books, selectedId: currentFolder, expanded,
    onSelect, onToggle, onNewFolder, onRename, onDelete, onMove });
  const main = el('div', { class: 'library-main', dataset: { testid: 'library-main' } });
  replace(container, el('div', { class: 'library-pane' }, sidebar, main));

  // Mappens sökväg som rubrik (Reta30 · DK1 · Uppgift 1), eller Alla böcker.
  const path = folderPath(currentFolder, folders);
  const title = currentFolder
    ? path.map((folder) => folder.name).join(' · ')
    : 'Alla böcker';
  // Visade böcker: Alla böcker visar varje bok. En mapp visar bara sina egna direkt.
  const shown = currentFolder ? booksInFolder(currentFolder, books) : books;
  // Undermappar i den valda mappen.
  const subFolders = folders.filter((folder) => (folder.parent || '') === (currentFolder || ''))
    .sort((a, b) => a.name.localeCompare(b.name, 'sv'));
  const header = el('div', { class: 'library-header' },
    el('h2', { dataset: { testid: 'library-title' } }, title),
    el('div', { class: 'muted', dataset: { testid: 'library-subtitle' } },
      shown.length === 1 ? '1 bok' : `${shown.length} böcker`));

  const folderRow = subFolders.length
    ? el('section', { class: 'folder-row', dataset: { testid: 'folder-row' } },
      el('h3', { class: 'section-head muted' }, 'Mappar'),
      el('div', { class: 'folder-card-grid' }, subFolders.map((folder) => folderCard(folder, folders, books, onSelect))))
    : null;

  const addHere = currentFolder
    ? el('button', { class: 'button primary', dataset: { testid: 'add-here' },
      onclick: () => onAdd(currentFolder),
      title: `Lägg till böcker i ${folders.find((folder) => folder.id === currentFolder)?.name ?? 'mappen'}` },
    'Lägg till i den här mappen')
    : null;

  if (!books.length && !folders.length) {
    main.append(header, el('div', { class: 'empty' },
      el('p', {}, 'Inga böcker än.'),
      el('p', {}, 'Klicka på Lägg till böcker (Ctrl och O), eller dra in PDF-, EPUB- eller textfiler (txt, md, rtf, html) i fönstret. '
        + 'Vill du dela upp böckerna efter kurs eller uppgift: tryck Ny mapp till vänster.')));
    return;
  }

  // Två böcker med samma titel (Behåll båda) visar filnamnet under titeln.
  const titles = shown.map((book) => book.title);
  const twice = new Set(titles.filter((title, index) => titles.indexOf(title) !== index));
  const cards = shown.map((book) => el('div', { class: 'book-card',
    dataset: { testid: 'book', id: book.id, sha256: contentId(book), folder: book.folder || '' } },
  el('button', { class: `book-cover format-${book.format}${book.cover ? ' has-image' : ''}`, onclick: () => onOpen(book.id),
    title: `Öppna ${book.title}` },
  book.cover ? el('img', { class: 'book-cover-image', src: book.cover, alt: '' }) : null,
  el('span', { class: 'book-format' }, FORMAT_NAMES[book.format] ?? book.format),
  book.cover ? null : el('span', { class: 'book-cover-title' }, book.title)),
  el('div', { class: 'book-info' },
    el('button', { class: 'book-title', onclick: () => onOpen(book.id) }, book.title),
    book.author ? el('div', { class: 'book-author' }, book.author) : null,
    twice.has(book.title) ? el('div', { class: 'book-file', dataset: { testid: 'book-file' } }, book.fileName) : null,
    el('div', { class: 'book-progress' },
      el('div', { class: 'progress-bar' }, el('div', { class: 'progress-fill', style: `width: ${Math.round((book.progress || 0) * 100)}%` })),
      el('span', {}, progressText(book))),
    el('button', { class: 'link-button', dataset: { testid: 'move-book' },
      title: 'Flytta boken till en mapp', onclick: () => onMoveBook(book) }, 'Flytta...'),
    book.format === 'pdf' ? el('button', { class: 'link-button', dataset: { testid: 'make-searchable' },
      title: 'Läs sidorna med datorns OCR och lägg en sökbar kopia i biblioteket', onclick: () => makeSearchable(book) },
    'Gör sökbar') : null,
    el('button', { class: 'link-button danger', onclick: async () => {
      const ok = await confirmDialog({ title: `Ta bort ${book.title}?`,
        message: 'Boken tas bort ur Sensus. Originalfilen där du hämtade den finns kvar, och sparade ord ligger kvar. '
          + 'Lägger du till samma bok igen, eller en ny version av den, kommer markeringar och läsposition tillbaka.',
        confirm: 'Ta bort', danger: true });
      if (!ok) return;
      await deleteBookFile(contentId(book), book.ext);
      await markBookMissing(book.id);
      rerender();
    } }, 'Ta bort'))));

  const grid = shown.length
    ? el('div', { class: 'book-grid' }, cards)
    : el('div', { class: 'empty inline' },
      el('p', {}, currentFolder ? 'Inga böcker i den här mappen än.' : 'Inga böcker än.'),
      addHere ? el('p', {}, 'Tryck på Lägg till i den här mappen, eller dra in en fil.') : null);

  main.append(
    el('div', { class: 'library-toolbar' }, header, addHere),
    folderRow,
    grid);
}

/** Används av main.js för att skicka med den valda mappen till Lägg till böcker. */
export function selectedFolder() {
  return currentFolder;
}
