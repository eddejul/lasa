// Mappträdet (önskemål 2026-12-07): ren logik för indelningssystemet, provad med node --test
// (windows/tests/foldertree.test.mjs). Mappar läses från store.js listFolders() och lämnas ur sync.

/** Ett jämförelsesnöre som sorterar svenska namn först i bokstavsordning, sedan på skapad.
 *  Collator släpper igenom tomma namn, som sorteras sist. */
const collator = new Intl.Collator('sv', { sensitivity: 'base', numeric: true });
export function compareFolders(a, b) {
  const byName = collator.compare((a.name || '').trim(), (b.name || '').trim());
  if (byName !== 0) return byName;
  return (a.created || 0) - (b.created || 0);
}

/** Bygger upp trädet av { ...folder, children } från den platta listan folders.
 *  En mapp med ogiltig förälder (saknas eller en loop med den själv) hamnar i roten, så att inget försvinner. */
export function buildTree(folders) {
  const map = new Map();
  for (const folder of folders) map.set(folder.id, { ...folder, children: [] });
  const roots = [];
  for (const folder of folders) {
    const node = map.get(folder.id);
    const parentId = folder.parent;
    const parent = parentId ? map.get(parentId) : null;
    if (parent && parent.id !== node.id && !isAncestor(node.id, parent, map)) parent.children.push(node);
    else roots.push(node);
  }
  const sort = (list) => {
    list.sort(compareFolders);
    for (const item of list) sort(item.children);
  };
  sort(roots);
  return roots;
}

/** Sant om kandidatId är förälder, mormor med flera till noden. Hindrar loopar i buildTree. */
function isAncestor(candidateId, node, map) {
  let current = node;
  const seen = new Set();
  while (current && !seen.has(current.id)) {
    if (current.id === candidateId) return true;
    seen.add(current.id);
    current = current.parent ? map.get(current.parent) : null;
  }
  return false;
}

/** Vägen från roten till mappen, som en lista av mappar. Tom lista för roten. */
export function folderPath(folderId, folders) {
  if (!folderId) return [];
  const byId = new Map(folders.map((folder) => [folder.id, folder]));
  const path = [];
  const seen = new Set();
  let current = byId.get(folderId);
  while (current && !seen.has(current.id)) {
    path.unshift(current);
    seen.add(current.id);
    current = current.parent ? byId.get(current.parent) : null;
  }
  return path;
}

/** Alla mappar i trädet under folderId (inte folderId själv). */
export function descendantIds(folderId, folders) {
  const byParent = new Map();
  for (const folder of folders) {
    const list = byParent.get(folder.parent || '') ?? [];
    list.push(folder);
    byParent.set(folder.parent || '', list);
  }
  const result = new Set();
  const walk = (id) => {
    for (const child of byParent.get(id) ?? []) {
      if (result.has(child.id)) continue;
      result.add(child.id);
      walk(child.id);
    }
  };
  walk(folderId);
  return result;
}

/** Vilka mappar en mapp får flyttas in i. En mapp får inte bli sitt eget barnbarn, inte heller stå kvar
 *  som sitt eget föräldrar. Ger en Set med id:n som är tillåtna föräldrar (tom sträng är roten). */
export function allowedParents(folderId, folders) {
  if (!folderId) return new Set(['', ...folders.map((folder) => folder.id)]);
  const forbidden = descendantIds(folderId, folders);
  forbidden.add(folderId);
  const allowed = new Set(['']);
  for (const folder of folders) if (!forbidden.has(folder.id)) allowed.add(folder.id);
  return allowed;
}

/** Räknar hur många böcker som ligger i mappen eller någon undermapp. */
export function countInFolder(folderId, folders, books) {
  if (!folderId) return books.length;
  const ids = descendantIds(folderId, folders);
  ids.add(folderId);
  return books.filter((book) => ids.has(book.folder || '')).length;
}

/** Böcker som ligger direkt i mappen (inte i undermappar). Sortering som i books_list behålls. */
export function booksInFolder(folderId, books) {
  return books.filter((book) => (book.folder || '') === (folderId || ''));
}

/** Rensar ett namn: trimmar, krymper mellanslag, kapar långa. Returnerar '' om inget användbart återstår. */
export function cleanFolderName(name, max = 60) {
  const cleaned = String(name ?? '').replace(/\s+/g, ' ').trim();
  return cleaned.slice(0, max);
}
