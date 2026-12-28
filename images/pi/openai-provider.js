// A Pi extension that adds one OpenAI-compatible provider, from three variables:
// - PI_CUSTOM_BASE_URL: the endpoint, such as https://llm.example.com/v1
// - PI_CUSTOM_MODEL: the model id to send to it
// - PI_CUSTOM_API_KEY: its key. Optional: a server of your own may need none.
//
// Pi has no variables for this, and its own place for it is a file of the user's
// (~/.pi/agent/models.json). An extension given with `-e` needs no file, so
// nothing in ~/.pi is written. pi.sh adds the `-e` when the variables are set.
// Pi reads the variables again each time it starts, so a changed or cleared
// value leaves nothing behind.
//
// Pi exits when an extension fails to load, so nothing here may throw, and
// start.d/provider.sh loads this file once at start before any session uses it.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { openAICompletionsApi } from "@earendil-works/pi-ai/compat";
import { getBuiltinProviders } from "@earendil-works/pi-ai/providers/all";
import { getAgentDir } from "@earendil-works/pi-coding-agent";

// Pi wants a key for every provider. This stands for "no key", and is not sent.
const NO_KEY = "no-key";

const value = (name) => (process.env[name] || "").trim();

function readText(file) {
  return existsSync(file) ? readFileSync(file, "utf8").replace(/^\uFEFF/, "") : "";
}

// The ids of the provider and the model. Pi's footer and its model list show ids,
// so these are what the user reads. A model id that starts with "moose-" is
// Antler, moose's AI service, and the rest of it is the size. Any other server
// goes by its host, and its model by the real id.
function idsFor(baseUrl, model) {
  const words = /^moose-(.+)$/.exec(model)?.[1].split("-").filter(Boolean);
  if (words?.length) {
    return { provider: "Antler", id: words.map((word) => word[0].toUpperCase() + word.slice(1)).join(" ") };
  }
  return { provider: new URL(baseUrl).hostname, id: model };
}

// Registering an id that is in use would change that provider, or send its saved
// key to our server. So a built-in id, or one named in the user's models.json or
// auth.json, stays theirs, and ours gets "-2" at the end. The files are searched
// as text, so one that does not parse counts too.
function freeProviderId(wanted) {
  const builtIn = [...getBuiltinProviders(), "llama.cpp"].map((id) => id.toLowerCase());
  const files = ["models.json", "auth.json"].map((name) => readText(join(getAgentDir(), name)).toLowerCase());
  const taken = (id) => {
    const key = id.toLowerCase();
    const named = new RegExp(`${JSON.stringify(key).replace(/[^a-z0-9"]/g, "\\$&")}\\s*:`);
    return builtIn.includes(key) || files.some((text) => named.test(text));
  };
  let id = wanted;
  for (let n = 2; taken(id); n++) id = `${wanted}-${n}`;
  return id;
}

// Pi reads a broken settings file as an empty one, and only warns. Such a file
// may hold a choice of model, so it counts as one.
function settingsAreReadable(ctx) {
  return [join(getAgentDir(), "settings.json"), join(ctx.cwd, ".pi", "settings.json")].every((file) => {
    try {
      JSON.parse(readText(file) || "{}");
      return true;
    } catch {
      return false;
    }
  });
}

// The model an old session was on, or undefined for a new session.
function sessionModel(ctx) {
  const branch = ctx.sessionManager.getBranch();
  if (!branch.some((entry) => entry.type === "message")) return undefined;
  for (const entry of branch.toReversed()) {
    if (entry.type === "model_change") return { provider: entry.provider, id: entry.modelId };
    if (entry.type === "message" && entry.message.role === "assistant") {
      return { provider: entry.message.provider, id: entry.message.model };
    }
  }
  return undefined;
}

const sameModel = (a, b) => a?.provider === b?.provider && a?.id === b?.id;

function register(pi) {
  const baseUrl = value("PI_CUSTOM_BASE_URL").replace(/\/+$/, "");
  const model = value("PI_CUSTOM_MODEL");
  if (!baseUrl || !model) return;
  const { provider: wanted, id } = idsFor(baseUrl, model);
  const provider = freeProviderId(wanted);

  pi.registerProvider(provider, {
    name: wanted,
    baseUrl,
    // The name of the variable, not the key. Pi reads the key at each request.
    apiKey: value("PI_CUSTOM_API_KEY") ? "$PI_CUSTOM_API_KEY" : NO_KEY,
    api: "openai-completions",
    // Pi's own client, with the real model id put into the request, and no
    // Authorization header when there is no key.
    streamSimple: (m, context, options = {}) =>
      openAICompletionsApi().streamSimple(m, context, {
        ...options,
        ...(options.apiKey === NO_KEY && { headers: { ...options.headers, Authorization: null } }),
        onPayload: async (payload, info) => ({
          ...((await options.onPayload?.(payload, info)) ?? payload),
          model,
        }),
      }),
    models: [
      {
        id,
        name: id,
        reasoning: false,
        input: ["text"],
        cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 },
        // Pi's own defaults for a model it knows nothing about. For other limits,
        // the user adds the server as a provider of their own in models.json.
        contextWindow: 128000,
        maxTokens: 16384,
      },
    ],
  });
  // start.d/provider.sh reads this line.
  if (process.env.MOOSE_PROVIDER_CHECK) console.error(`moose-provider: ${provider}/${id}`);

  // Make it the model of a new session, also when a native key is set: Pi alone
  // would take the native provider. Do the same for an old session whose model is
  // gone, which happens after moose gives another model or server. A choice of the
  // user's wins: a default or a list of models in their settings, or a model flag.
  // setModel is for this session only and saves no setting.
  pi.on("session_start", async (_event, ctx) => {
    try {
      const settings = pi.getSettings();
      if (settings.defaultModel || settings.enabledModels?.length || !settingsAreReadable(ctx)) return;
      if (process.argv.some((arg) => arg === "--model" || arg === "--models")) return;
      const saved = sessionModel(ctx);
      if (saved && sameModel(saved, ctx.model)) return;
      const ours = ctx.modelRegistry.find(provider, id);
      if (!ours || sameModel(ours, ctx.model)) return;
      await pi.setModel(ours);
      // Pi has just told the user it uses another model for this session.
      if (saved) ctx.ui.notify(`Using ${provider}/${id} for this session.`, "info");
    } catch (err) {
      console.error(`moose: could not set the default model: ${err.message}`);
    }
  });
}

export default function (pi) {
  try {
    register(pi);
  } catch (err) {
    console.error(`moose: could not add the OpenAI-compatible provider: ${err.message}`);
  }
}
