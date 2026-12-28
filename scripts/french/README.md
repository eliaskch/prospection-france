# The French dashboard

`sellbird/web/app.fr.js` and `index.fr.html` are made from `app.js` and `index.html`
with the words in `fr.json` (English text -> French text). `dashboard.language: fr` serves them.

After an update of Sellbird, copy `sellbird/web/*` and the server modules here and run, in order:
`npm i acorn acorn-walk parse5`, `node ext.mjs`, `node seg.mjs`, `python3 py.py <modules>`, `node build.mjs <web> <out>`.
Text without a translation stays in English.
