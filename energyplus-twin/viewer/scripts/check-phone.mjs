// Whether everything on the page can be seen, reached and pressed on a phone: 390, 360 and 320 px wide.
//   node scripts/check-phone.mjs <address of the page> [folder for pictures]
// It presses the tabs and nothing else, so it starts no run and sends no command.
//
// Do not judge the width from "msedge --headless --window-size=390,844 --screenshot": such a window is about 500 px wide inside, and the picture is
// cut at 390. Everything on the right then looks cut off, on any page. Here the screen of a phone is emulated.
import { mkdirSync } from 'node:fs';
import { chromium } from '@playwright/test';
import { checkPhones } from './layout.mjs';

const [address, shots] = process.argv.slice(2);
if (!address) throw new Error('usage: check-phone.mjs <address of the page> [folder for pictures]');
if (shots) mkdirSync(shots, { recursive: true });
const args = process.env.BROWSER_GPU ? [] : ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'];
const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || undefined, args });
let bad = 0;
const looked = await checkPhones(browser, address, (where, problem) => { bad++; console.log('PROBLEM', where, problem); }, { shots });
await browser.close();
console.log(`${looked} pages looked at, ${bad} problems`);
process.exit(bad || !looked ? 1 : 0);
