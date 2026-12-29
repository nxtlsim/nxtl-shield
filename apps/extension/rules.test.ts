import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { afterAll, describe, expect, it } from "vitest";

const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
const generated = join(here, "generated");

function buildRules(env: Record<string, string> = {}) {
  execFileSync("python3", [join(root, "scripts/build_extension_rules.py")], {
    cwd: root,
    env: { ...process.env, ...env },
    stdio: "pipe",
  });
  return JSON.parse(readFileSync(join(generated, "meta.json"), "utf8")) as {
    threatRules: number;
    trackerRules: number;
    totalStaticRules: number;
    cap: number;
    staticRuleBudget: number;
    rulesetShardSize: number;
    threatRulesets: { id: string; chromium: string; firefox: string; packed: string; rules: number }[];
    packedThreatFiles: string[];
  };
}

describe("extension threat rules", () => {
  afterAll(() => {
    buildRules();
  });

  it("packs more than 20,000 threat rules inside the shared 30,000-rule budget", () => {
    const meta = buildRules();
    expect(meta.threatRules).toBeGreaterThan(20000);
    expect(meta.threatRules).toBeLessThanOrEqual(meta.cap);
    expect(meta.cap).toBe(24000);
    expect(meta.totalStaticRules).toBeLessThanOrEqual(30000);
    expect(meta.staticRuleBudget).toBe(30000);
    expect(meta.threatRulesets.length).toBeGreaterThan(1);
    expect(meta.threatRulesets[0]?.id).toBe("threats");
    for (const ruleset of meta.threatRulesets) {
      expect(ruleset.rules).toBeGreaterThan(0);
      expect(ruleset.rules).toBeLessThanOrEqual(meta.rulesetShardSize);
    }
    const chromium = meta.threatRulesets.reduce((sum, ruleset) => {
      return sum + (JSON.parse(readFileSync(join(generated, ruleset.chromium), "utf8")) as unknown[]).length;
    }, 0);
    const firefox = meta.threatRulesets.reduce((sum, ruleset) => {
      return sum + (JSON.parse(readFileSync(join(generated, ruleset.firefox), "utf8")) as unknown[]).length;
    }, 0);
    expect(chromium).toBe(meta.threatRules);
    expect(firefox).toBe(meta.threatRules);
  });

  it("caps overflow instead of failing the build", () => {
    const meta = buildRules({
      NXTL_THREAT_RULE_CAP: "80",
      NXTL_RULESET_SHARD_SIZE: "30",
      NXTL_STATIC_RULE_BUDGET: "120",
    });
    expect(meta.threatRules).toBeLessThanOrEqual(80);
    expect(meta.totalStaticRules).toBeLessThanOrEqual(120);
    expect(meta.threatRulesets.length).toBeGreaterThan(1);
  });
});
