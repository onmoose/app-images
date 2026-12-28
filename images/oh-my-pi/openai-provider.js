// An oh-my-pi extension that adds one OpenAI-compatible provider, from three
// variables:
// - OMP_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
// - OMP_CUSTOM_MODEL: the model id to send to it
// - OMP_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.
//
// oh-my-pi has no variables for this, and its own place for it is a file of the
// user's (~/.omp/agent/models.yml). An extension given with `-e` needs no file,
// so nothing in ~/.omp is written. omp-wrapper.sh adds the `-e` when the
// variables are set. oh-my-pi reads the variables again each time it starts, so
// a changed or cleared value leaves nothing behind.
//
// A wrong registration can stop oh-my-pi, so start.d/provider.sh loads this file
// once at start before any session uses it.

import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

const value = (name) => (process.env[name] || "").trim();

// The ids of the provider and the model. oh-my-pi's model list shows ids, so
// these are what the user reads. A model id that starts with "moose-" is Antler,
// moose's AI service, and the rest of it is the size. Any other server goes by its
// host, and its model by the real id.
function idsFor(baseUrl, model) {
  const words = /^moose-(.+)$/.exec(model)?.[1].split("-").filter(Boolean);
  if (words?.length) {
    return { provider: "Antler", id: words.map((word) => word[0].toUpperCase() + word.slice(1)).join(" ") };
  }
  return { provider: new URL(baseUrl).hostname, id: model };
}

// Registering an id that is in use would change that provider. So a built-in id,
// or one named in the user's models file, stays theirs, and ours gets "-2" at the
// end. The file is searched as text, so one that does not parse counts too.
async function freeProviderId(pi, wanted) {
  let isBuiltIn = () => false;
  try {
    const { providerEntry } = await import("@oh-my-pi/pi-catalog/compat/providers");
    isBuiltIn = (id) => Boolean(providerEntry(id));
  } catch (err) {
    console.error(`moose: could not read the built-in providers: ${err.message}`);
  }
  const files = ["models.yml", "models.yaml", "models.json"]
    .map((name) => join(pi.pi.getAgentDir(), name))
    .filter((file) => existsSync(file))
    .map((file) => readFileSync(file, "utf8").toLowerCase());
  const taken = (id) => {
    const key = id.toLowerCase();
    const named = new RegExp(`(^|[\\s{,"'])${key.replace(/[^a-z0-9]/g, "\\$&")}["']?\\s*:`, "m");
    return isBuiltIn(key) || files.some((text) => named.test(text));
  };
  let id = wanted;
  for (let n = 2; taken(id); n++) id = `${wanted}-${n}`;
  return id;
}

async function register(pi) {
  const baseUrl = value("OMP_CUSTOM_BASE_URL").replace(/\/+$/, "");
  const model = value("OMP_CUSTOM_MODEL");
  if (!baseUrl || !model) return;
  const { provider: wanted, id } = idsFor(baseUrl, model);
  const provider = await freeProviderId(pi, wanted);

  pi.registerProvider(provider, {
    baseUrl,
    api: "openai-completions",
    // The name of the variable, not the key: oh-my-pi reads the key at each
    // request. "N/A" is its own word for "no key", and sends no Authorization
    // header.
    apiKey: value("OMP_CUSTOM_API_KEY") ? "OMP_CUSTOM_API_KEY" : "N/A",
    models: [
      {
        id,
        // The status line shows this name alone, so Antler's holds both words.
        name: wanted === "Antler" ? `${wanted} ${id}` : id,
        reasoning: false,
        input: ["text"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        // The size of a model nobody described. For other limits, the user adds
        // the server as a provider of their own in models.yml.
        contextWindow: 128000,
        maxTokens: 16384,
        // The real model id. These fields are written over the request's own.
        compat: { extraBody: { model } },
      },
    ],
  });

  // start.d/provider.sh reads this line.
  if (process.env.MOOSE_PROVIDER_CHECK) console.error(`moose-provider: ${provider}/${id}`);

  // The model of a new session, also when a native key is set, and of an old
  // session whose model is gone. The `default` role of the user's own config or of
  // the project wins. This is a setting of this run only, and is never saved.
  // These two methods are not in oh-my-pi's docs. Without them only the default is
  // lost, and the provider still works.
  try {
    const { settings } = pi.pi;
    if (!settings.getModelRole("default")) settings.overrideModelRoles({ default: `${provider}/${id}` });
  } catch (err) {
    console.error(`moose: could not set the default model: ${err.message}`);
  }
}

export default async function (pi) {
  // An error here must not stop oh-my-pi.
  try {
    await register(pi);
  } catch (err) {
    console.error(`moose: could not add the OpenAI-compatible provider: ${err.message}`);
  }
}
