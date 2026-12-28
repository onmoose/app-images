// Adds one OpenAI-compatible provider to OpenCode, from three variables:
// - OPENCODE_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
// - OPENCODE_CUSTOM_MODEL: the model id to send to it
// - OPENCODE_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.
//
// Usage: node custom-provider.js <file>. start.sh runs it at each start and
// points OPENCODE_CONFIG at <file>. With no base URL or no model it writes
// nothing, and OpenCode starts as if this script did not exist.
//
// Why a file of our own: OpenCode merges it with the user's config, so nothing
// in ~/.config/opencode is ever written. OpenCode 2.3.0 reads, from the weakest
// to the strongest: ~/.config/opencode, OPENCODE_CONFIG, the project's
// opencode.json, OPENCODE_CONFIG_CONTENT. The last one needs no file, but it
// would also win over a model that a project sets, so it is not used.
//
// The key is not in the file. `env` names the variable, and OpenCode reads the
// key from its own environment. With an empty key it sends no Authorization
// header.
'use strict';

const fs = require('fs');
const path = require('path');

const file = process.argv[2];
const value = (name) => (process.env[name] || '').trim();
const baseURL = value('OPENCODE_CUSTOM_BASE_URL').replace(/\/+$/, '');
const model = value('OPENCODE_CUSTOM_MODEL');

if (!baseURL || !model) {
  if (baseURL || model) console.log('OpenAI-compatible provider: off, it needs both a base URL and a model');
  process.exit(0);
}

// JSONC to JSON: drop comments and trailing commas, and leave strings alone.
function parseJsonc(text) {
  const string = '"(?:\\\\.|[^"\\\\])*"';
  const bare = text
    .replace(/^\uFEFF/, '')
    .replace(new RegExp(`(${string})|//[^\\n]*|/\\*[\\s\\S]*?\\*/`, 'g'), (_, s) => s || ' ');
  return JSON.parse(bare.replace(new RegExp(`(${string})|,(?=\\s*[}\\]])`, 'g'), (_, s) => s || ''));
}

// Our file is stronger than ~/.config/opencode, so a default model there would
// lose. Set ours only when the user has none. A file we cannot read counts as a
// choice: better no default than the wrong one.
function userHasModel() {
  const dir = path.join(process.env.XDG_CONFIG_HOME || path.join(process.env.HOME, '.config'), 'opencode');
  return ['opencode.json', 'opencode.jsonc'].some((name) => {
    let text;
    try {
      text = fs.readFileSync(path.join(dir, name), 'utf8');
    } catch (err) {
      return err.code !== 'ENOENT';
    }
    if (!text.trim()) return false;
    try {
      return Boolean(parseJsonc(text)?.model);
    } catch {
      return true;
    }
  });
}

// The names the page shows. A model id that starts with "moose-" is Antler,
// moose's AI service, and the rest of the id is the size: moose-medium is
// "Medium". The id decides and not the address, since Antler can be reached at
// more than one. Any other server is named by its host. An address with no
// scheme has no host for URL, so take the part before the first slash.
function names() {
  const size = /^moose-(.+)$/.exec(model)?.[1];
  if (size) {
    const words = size.split('-').filter(Boolean).map((w) => w[0].toUpperCase() + w.slice(1));
    return { provider: 'Antler', model: words.join(' ') || model };
  }
  let host = '';
  try {
    host = new URL(baseURL).hostname;
  } catch {}
  return { provider: host || baseURL.replace(/^[a-z]+:\/\//i, '').split('/')[0], model };
}

// The model's id in OpenCode is always "default", and modelID is the real one.
// A session remembers the id, so an old session still works after the model
// changes. The page shows `name`.
const provider = 'moose-custom';
const name = names();
const config = {
  providers: {
    [provider]: {
      name: name.provider,
      env: ['OPENCODE_CUSTOM_API_KEY'],
      package: '@opencode/ai/providers/openai-compatible',
      settings: { baseURL },
      models: { default: { modelID: model, name: name.model } },
    },
  },
};
const isDefault = !userHasModel();
if (isDefault) config.model = `${provider}/default`;

fs.writeFileSync(file, JSON.stringify(config, null, 2) + '\n', { mode: 0o600 });
console.log(`OpenAI-compatible provider: on${isDefault ? ', and the default model' : ', the default model is left to your own config'}`);
