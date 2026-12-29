import { build } from "esbuild";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
execFileSync("python3", [join(root, "scripts/build_extension_rules.py")], { stdio: "inherit" });

const KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAmRqtjaSrhEHwJ6Y0LlFaA60ZpVaTj9zhmcYi8Gug9X3HqWiPdekliSQ9qkGdWHqe2VDQYaT6THrbknbMQVVGzu9vZr7mAtacR2Xpk/Cs26r8yv/EYhs60gmVQ2Y36phRUwg8h/X/pVlNtYMikmyEju1iBWWlQiCasXVOQCZn/aAbZjtWDcpjbdh3eXhiqeH0U3fagzqtDOm8VCHvGVb2fxScpcfIywUlc/pB+D1fuzvvq/jxU0GwmZZKPvmxejs1JAcrHDEbOwunf6nQcOnutb+WbBJkA9ezJy22CJDSNFe8qKQPwiJCAk5N+qgrTmpI/5jo4B6zKjugVfDW/H7CHwIDAQAB";

const shared = {
  manifest_version: 3,
  name: "NXTL Shield",
  version: "0.6.3",
  description: "Free tools to check a link or message, block ads and trackers, and send a note that opens only once.",
  action: { default_popup: "popup.html", default_title: "NXTL Shield" },
  icons: { 16: "icons/icon-16.png", 32: "icons/icon-32.png", 48: "icons/icon-48.png", 128: "icons/icon-128.png" },
  permissions: ["declarativeNetRequest", "storage", "alarms", "tabs", "webRequest", "webNavigation", "contextMenus"],
  host_permissions: ["<all_urls>"],
};

const APP_ORIGINS = [
  "https://nxtlsim.github.io/*",
  "https://nxtl-esim-nxtl-shield.static.hf.space/*",
  "https://huggingface.co/*",
  "http://localhost/*",
  "http://127.0.0.1/*",
];

function loadMeta() {
  return JSON.parse(readFileSync(join(here, "generated/meta.json"), "utf8"));
}

function manifest(target, meta) {
  const threatResources = meta.threatRulesets.map((ruleset) => ({
    id: ruleset.id,
    enabled: true,
    path: `rules/${ruleset.packed}`,
  }));
  const body = {
    ...shared,
    background:
      target === "chromium"
        ? { service_worker: "background.js", type: "module" }
        : { scripts: ["background.js"], type: "module" },
    permissions: target === "chromium" ? [...shared.permissions, "contentSettings"] : shared.permissions,
    declarative_net_request: {
      rule_resources: [
        ...threatResources,
        { id: "dns-probe", enabled: true, path: "rules/dns-probe.json" },
        { id: "cleaning", enabled: true, path: "rules/cleaning.json" },
        { id: "trackers", enabled: true, path: "rules/trackers.json" },
      ],
    },
    content_scripts: [
      {
        matches: APP_ORIGINS,
        js: ["bridge.js"],
        run_at: "document_start",
      },
      { matches: ["<all_urls>"], js: ["cosmetic.js"], run_at: "document_idle" },
    ],
  };
  // Chrome Web Store rejects a manifest "key" field on upload.
  // Keep it in the regular Chromium build so unpacked loads stay on the stable ID.
  // Pass --store (or CWS=1) to omit it from the package you upload.
  const storePackage = process.argv.includes("--store") || process.env.CWS === "1";
  if (target === "chromium") {
    if (!storePackage) body.key = KEY;
    body.externally_connectable = { matches: APP_ORIGINS };
  } else {
    body.browser_specific_settings = {
      gecko: {
        id: "shield@nxtlsim.com",
        strict_min_version: "115.0",
        data_collection_permissions: { required: ["none"] },
      },
      gecko_android: { strict_min_version: "115.0" },
    };
  }
  return body;
}

async function pack(target, meta) {
  const dist = join(here, target === "chromium" ? "dist-chromium" : "dist-firefox");
  rmSync(dist, { recursive: true, force: true });
  mkdirSync(join(dist, "rules"), { recursive: true });
  mkdirSync(join(dist, "icons"), { recursive: true });
  const entries = ["background.ts", "bridge.ts", "popup.ts", "warning.ts", "cosmetic.ts"];
  await Promise.all(
    entries.map((entry) =>
      build({
        entryPoints: [join(here, "src", entry)],
        bundle: true,
        format: "esm",
        outfile: join(dist, entry.replace(/\.ts$/, ".js")),
        platform: "browser",
        target: "es2022",
      }),
    ),
  );
  cpSync(join(here, "src/popup.html"), join(dist, "popup.html"));
  cpSync(join(here, "src/warning.html"), join(dist, "warning.html"));
  cpSync(join(here, "icons"), join(dist, "icons"), { recursive: true });
  const body = manifest(target, meta);
  writeFileSync(join(dist, "manifest.json"), JSON.stringify(body, null, 2));
  for (const ruleset of meta.threatRulesets) {
    const source = target === "chromium" ? ruleset.chromium : ruleset.firefox;
    cpSync(join(here, "generated", source), join(dist, "rules", ruleset.packed));
  }
  cpSync(join(here, "generated/trackers.json"), join(dist, "rules/trackers.json"));
  cpSync(join(here, "generated/cleaning.json"), join(dist, "rules/cleaning.json"));
  cpSync(join(here, "generated/dns-probe.json"), join(dist, "rules/dns-probe.json"));
  cpSync(join(here, "generated/meta.json"), join(dist, "rules/meta.json"));
  const artifactDir = join(root, "dist/artifacts");
  mkdirSync(artifactDir, { recursive: true });
  const zipName = target === "chromium" ? "nxtl-shield-chromium-mv3.zip" : "nxtl-shield-firefox-mv3.xpi";
  execFileSync("python3", ["-c", `import shutil,sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2])`, join(artifactDir, zipName.replace(/\.zip$|\.xpi$/, "")), dist]);
  const made = join(artifactDir, zipName.replace(/\.xpi$/, ".zip").replace(/\.zip$/, "") + ".zip");
  if (target === "firefox") {
    execFileSync("mv", [made, join(artifactDir, "nxtl-shield-firefox-mv3.xpi")]);
  }
  console.log("packed", target, dist);
}

const meta = loadMeta();
if (meta.threatRules > meta.cap) throw new Error("threat rule cap exceeded");
if (meta.totalStaticRules > meta.staticRuleBudget) throw new Error("static rule budget exceeded");
if (meta.threatRulesets.some((ruleset) => ruleset.rules > meta.rulesetShardSize)) {
  throw new Error("threat ruleset shard exceeded");
}

await pack("chromium", meta);
await pack("firefox", meta);
