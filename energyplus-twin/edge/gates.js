// Small words that every part uses: an answer with its code, and an error as text.
'use strict';

const text = (e) => String((e && e.message) || e).slice(0, 300);
const ok = (code, t) => ({ ok: true, code, text: t });
const no = (code, t) => ({ ok: false, code, text: t });

module.exports = { text, ok, no };
