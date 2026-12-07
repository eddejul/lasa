// Trädets rena logik (indelningssystemet, önskemål 2026-12-07): bygga trädet, hitta vägen, räkna böcker
// och hindra att en mapp flyttas in i sig själv.
//   node --test windows/tests/foldertree.test.mjs

import assert from 'node:assert/strict';
import test from 'node:test';

import {
  allowedParents, booksInFolder, buildTree, cleanFolderName, compareFolders, countInFolder, descendantIds, folderPath,
} from '../src/js/foldertree.js';

const FOLDERS = [
  { id: 'reta', parent: '', name: 'Reta30', position: 0, created: 1 },
  { id: 'dk1', parent: 'reta', name: 'DK1', position: 0, created: 2 },
  { id: 'dk2', parent: 'reta', name: 'DK2', position: 0, created: 3 },
  { id: 'u1', parent: 'dk1', name: 'Uppgift 1', position: 0, created: 4 },
  { id: 'u2', parent: 'dk1', name: 'Uppgift 2', position: 0, created: 5 },
  { id: 'pers', parent: '', name: 'Personligt', position: 0, created: 6 },
];
const BOOKS = [
  { id: 'b1', folder: 'u1' },
  { id: 'b2', folder: 'u1' },
  { id: 'b3', folder: 'dk2' },
  { id: 'b4', folder: 'pers' },
  { id: 'b5', folder: '' },
];

test('buildTree gör ett träd där föräldrarna har barnen', () => {
  const tree = buildTree(FOLDERS);
  assert.deepEqual(tree.map((node) => node.id), ['pers', 'reta']);  // bokstavsordning
  const reta = tree.find((node) => node.id === 'reta');
  assert.deepEqual(reta.children.map((node) => node.id), ['dk1', 'dk2']);
  const dk1 = reta.children.find((node) => node.id === 'dk1');
  assert.deepEqual(dk1.children.map((node) => node.id), ['u1', 'u2']);
});

test('compareFolders sorterar på svenska: å, ä och ö sist, siffror i rätt ordning', () => {
  const list = [
    { name: 'Övrigt', created: 1 }, { name: 'Älgstudier', created: 2 },
    { name: 'Historia 10', created: 3 }, { name: 'Historia 2', created: 4 }, { name: 'Allmänt', created: 5 },
  ].sort(compareFolders);
  assert.deepEqual(list.map((item) => item.name), ['Allmänt', 'Historia 2', 'Historia 10', 'Älgstudier', 'Övrigt']);
});

test('buildTree räddar en mapp med ogiltig förälder till roten', () => {
  const tree = buildTree([...FOLDERS, { id: 'lös', parent: 'saknas', name: 'Lös', position: 0, created: 7 }]);
  assert.ok(tree.find((node) => node.id === 'lös'), 'lös hamnar i roten när parent saknas');
});

test('buildTree hindrar en loop: båda mapparna hamnar i roten, ingen försvinner', () => {
  // En påhittad loop: a har b som förälder och b har a som förälder.
  const loop = [
    { id: 'a', parent: 'b', name: 'A', position: 0, created: 1 },
    { id: 'b', parent: 'a', name: 'B', position: 0, created: 2 },
  ];
  const tree = buildTree(loop);
  assert.equal(tree.length, 2, 'ingen mapp får försvinna i en loop');
  for (const node of tree) assert.equal(node.children.length, 0, 'loopen stängs av, inga barn');
});

test('folderPath ger vägen från roten', () => {
  assert.deepEqual(folderPath('u1', FOLDERS).map((folder) => folder.id), ['reta', 'dk1', 'u1']);
  assert.deepEqual(folderPath('', FOLDERS), []);
  assert.deepEqual(folderPath('okänd', FOLDERS), []);
});

test('descendantIds hittar barn, barnbarn och så vidare', () => {
  assert.deepEqual([...descendantIds('reta', FOLDERS)].sort(), ['dk1', 'dk2', 'u1', 'u2']);
  assert.deepEqual([...descendantIds('u1', FOLDERS)], []);
  assert.deepEqual([...descendantIds('', FOLDERS)].sort(), ['dk1', 'dk2', 'pers', 'reta', 'u1', 'u2']);
});

test('allowedParents hindrar flytt in i sig själv eller en undermapp', () => {
  const allowed = allowedParents('reta', FOLDERS);
  assert.ok(allowed.has(''), 'roten är tillåten');
  assert.ok(allowed.has('pers'), 'ett helt annat träd är tillåtet');
  assert.ok(!allowed.has('reta'), 'inte in i sig själv');
  assert.ok(!allowed.has('dk1'), 'inte in i ett barn');
  assert.ok(!allowed.has('u1'), 'inte in i ett barnbarn');
});

test('countInFolder räknar alla böcker under mappen', () => {
  assert.equal(countInFolder('reta', FOLDERS, BOOKS), 3);  // b1, b2, b3
  assert.equal(countInFolder('dk1', FOLDERS, BOOKS), 2);
  assert.equal(countInFolder('pers', FOLDERS, BOOKS), 1);
  assert.equal(countInFolder('', FOLDERS, BOOKS), BOOKS.length);
});

test('booksInFolder ger bara böckerna direkt i mappen, inte i undermappar', () => {
  assert.deepEqual(booksInFolder('u1', BOOKS).map((book) => book.id), ['b1', 'b2']);
  assert.deepEqual(booksInFolder('dk1', BOOKS), []);
  assert.deepEqual(booksInFolder('', BOOKS).map((book) => book.id), ['b5']);
});

test('cleanFolderName trimmar, krymper mellanslag och kapar långa namn', () => {
  assert.equal(cleanFolderName('  Reta  30  '), 'Reta 30');
  assert.equal(cleanFolderName(''), '');
  assert.equal(cleanFolderName('   '), '');
  assert.equal(cleanFolderName(null), '');
  const long = 'A'.repeat(200);
  assert.equal(cleanFolderName(long).length, 60);
});
