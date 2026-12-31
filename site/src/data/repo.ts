// The version comes from the plugin's manifest at build time, so that it can't get stale.
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

export const repo = 'https://github.com/DreKwasi/shipinetics';
export const version: string = JSON.parse(readFileSync(resolve(process.cwd(), '../plugin.json'), 'utf8')).version;
export const install = [
  'claude plugin marketplace add DreKwasi/shipinetics',
  'claude plugin install shipinetics@shipinetics',
];
