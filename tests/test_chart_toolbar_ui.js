const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const root = path.join(__dirname, '..');
const html = fs.readFileSync(path.join(root, 'app', 'static', 'index.html'), 'utf8');
const styles = fs.readFileSync(path.join(root, 'app', 'static', 'styles.css'), 'utf8');

test('candle timeframe and history duration controls share one toolbar', () => {
  assert.match(html, /href="\/styles\.css\?v=\d+"/);
  assert.match(html, /class="chart-toolbar chart-controls"[\s\S]*?id="timeframes"[\s\S]*?class="range-pills"[\s\S]*?id="resetChart"/);
  assert.doesNotMatch(html, /class="date-toolbar history-range-toolbar"/);
  assert.match(styles, /\.chart-controls\{display:flex;[^}]*align-items:center/);
  assert.match(styles, /@media\(max-width:600px\)\{[^}]*\.chart-controls\{[^}]*flex-wrap:wrap/);
});
