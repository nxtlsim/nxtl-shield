#!/usr/bin/env python3
"""Build DNR rules from the committed host snapshots. No network."""
from __future__ import annotations

import json
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
DATA = ROOT / "packages" / "core" / "data"
OUT = pathlib.Path(__file__).resolve().parent.parent / "apps" / "extension" / "generated"
OUT.mkdir(parents=True, exist_ok=True)

CHROME_ID = "aihdikogmaekjmanjhdmeanhhfhiblmm"
TEST_HOST = "blocked.nxtl-shield-test.invalid"

# Firefox treats GUARANTEED_MINIMUM_STATIC_RULES (30,000) as a hard cap and
# silently drops any enabled ruleset that would exceed it. Chrome guarantees
# the same 30,000 rules per extension. Stay inside that shared budget so both
# browsers can enable threats, trackers, cleaning, and the DNS probe together.
STATIC_RULE_BUDGET = int(os.environ.get("NXTL_STATIC_RULE_BUDGET", "30000"))
# Leave room for tracker, cleaning, and probe rules while still running more
# threat rules than the previous 20,000 cap.
THREAT_RULE_CAP = int(os.environ.get("NXTL_THREAT_RULE_CAP", "24000"))
# Keep each static ruleset modest and well under enabled-ruleset limits
# (Firefox 115 allows 10 enabled rulesets; later Firefox allows 20; Chrome 50).
RULESET_SHARD_SIZE = int(os.environ.get("NXTL_RULESET_SHARD_SIZE", "10000"))
TRACKER_RULE_CAP = int(os.environ.get("NXTL_TRACKER_RULE_CAP", "12000"))

OTHER = [
    "script",
    "xmlhttprequest",
    "sub_frame",
    "image",
    "media",
    "font",
    "stylesheet",
    "ping",
    "websocket",
    "other",
    "object",
]
PARAMS = [
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "utm_name",
    "utm_cid",
    "utm_reader",
    "utm_referrer",
    "fbclid",
    "gclid",
    "gclsrc",
    "dclid",
    "gbraid",
    "wbraid",
    "msclkid",
    "twclid",
    "ttclid",
    "igshid",
    "igsh",
    "mc_cid",
    "mc_eid",
    "_hsenc",
    "_hsmi",
    "mkt_tok",
    "vero_id",
    "vero_conv",
    "oly_anon_id",
    "oly_enc_id",
    "_ga",
    "_gl",
    "yclid",
    "rb_clickid",
    "irclickid",
    "li_fat_id",
]


def redirect(rule_id: int, host: str, priority: int = 10, regex: str | None = None) -> dict:
    if regex:
        escaped_host = host.replace(".", r"\.")
        return {
            "id": rule_id,
            "priority": priority,
            "action": {"type": "redirect", "redirect": {"regexSubstitution": regex}},
            "condition": {
                "regexFilter": f"^https?://{escaped_host}(?::\\d+)?(?:[/?#]|$)",
                "resourceTypes": ["main_frame"],
            },
        }
    return {
        "id": rule_id,
        "priority": priority,
        "action": {"type": "redirect", "redirect": {"extensionPath": "/warning.html"}},
        "condition": {"urlFilter": f"||{host}^", "resourceTypes": ["main_frame"]},
    }


def block(rule_id: int, host: str, priority: int = 10) -> dict:
    return {
        "id": rule_id,
        "priority": priority,
        "action": {"type": "block"},
        "condition": {"urlFilter": f"||{host}^", "resourceTypes": OTHER},
    }


def load_badware() -> list[tuple[str, str]]:
    rows = []
    for line in (DATA / "badware-hosts.txt").read_text().splitlines():
        host, _, tag = line.partition("\t")
        if host:
            rows.append((host, tag or "all"))
    return rows


def shard_rules(rules: list[dict], size: int) -> list[list[dict]]:
    if size < 1:
        raise SystemExit("ruleset shard size must be at least 1")
    shards: list[list[dict]] = []
    for start in range(0, len(rules), size):
        chunk = []
        for offset, rule in enumerate(rules[start : start + size], start=1):
            item = dict(rule)
            item["id"] = offset
            chunk.append(item)
        shards.append(chunk)
    return shards or [[]]


def ruleset_id(index: int) -> str:
    return "threats" if index == 0 else f"threats-{index + 1}"


def shard_filename(target: str, index: int) -> str:
    return f"threats.{target}.json" if index == 0 else f"threats.{target}.{index + 1}.json"


def packed_filename(index: int) -> str:
    return "threats.json" if index == 0 else f"threats-{index + 1}.json"


def clear_previous_threat_shards() -> None:
    for path in OUT.glob("threats.*.json"):
        path.unlink()


def append_host_rules(
    rules: list[dict],
    host: str,
    *,
    cap: int,
    redirect_only: bool,
) -> bool:
    needed = 1 if redirect_only else 2
    if len(rules) + needed > cap:
        return False
    next_id = len(rules) + 1
    rules.append(redirect(next_id, host))
    if not redirect_only:
        rules.append(block(next_id + 1, host))
    return True


def main() -> None:
    threat_cap = min(THREAT_RULE_CAP, STATIC_RULE_BUDGET)
    chrome_rules: list[dict] = []
    firefox_rules: list[dict] = []

    chrome_rules.append(
        redirect(
            1,
            TEST_HOST,
            15,
            f"chrome-extension://{CHROME_ID}/warning.html#\\0",
        )
    )
    firefox_rules.append(redirect(1, TEST_HOST, 15))
    chrome_rules.append(block(2, TEST_HOST, 15))
    firefox_rules.append(block(2, TEST_HOST, 15))

    included = {"badware_doc": 0, "badware_all": 0, "tif": 0}
    skipped = {"badware_doc": 0, "badware_all": 0, "tif": 0}

    for host, tag in load_badware():
        redirect_only = tag == "doc"
        added = append_host_rules(chrome_rules, host, cap=threat_cap, redirect_only=redirect_only)
        if not added:
            skipped["badware_doc" if redirect_only else "badware_all"] += 1
            continue
        append_host_rules(firefox_rules, host, cap=threat_cap, redirect_only=redirect_only)
        included["badware_doc" if redirect_only else "badware_all"] += 1

    for host in (DATA / "tif-hosts.txt").read_text().splitlines():
        if not host:
            continue
        added = append_host_rules(chrome_rules, host, cap=threat_cap, redirect_only=False)
        if not added:
            skipped["tif"] += 1
            break
        append_host_rules(firefox_rules, host, cap=threat_cap, redirect_only=False)
        included["tif"] += 1

    if len(chrome_rules) != len(firefox_rules):
        raise SystemExit("chromium and firefox threat rule counts diverged")

    trackers = []
    tid = 1
    major_ad_hosts = [
        "doubleclick.net",
        "googlesyndication.com",
        "pagead2.googlesyndication.com",
        "googleads.g.doubleclick.net",
        "adservice.google.com",
        "securepubads.g.doubleclick.net",
        "pubads.g.doubleclick.net",
        "ad.doubleclick.net",
        "static.doubleclick.net",
        "tpc.googlesyndication.com",
        "pagead2.googleadservices.com",
        "www.googleadservices.com",
        "googleadservices.com",
        "googletagmanager.com",
        "www.googletagmanager.com",
        "google-analytics.com",
        "www.google-analytics.com",
        "ssl.google-analytics.com",
        "facebook.net",
        "connect.facebook.net",
        "scorecardresearch.com",
        "adnxs.com",
        "amazon-adsystem.com",
        "hotjar.com",
        "pubmatic.com",
        "criteo.com",
        "static.criteo.net",
        "taboola.com",
        "outbrain.com",
        "2mdn.net",
        "googletagservices.com",
    ]
    seen_trackers: set[str] = set()
    for host in major_ad_hosts:
        host = host.strip().lower()
        if host and host not in seen_trackers:
            seen_trackers.add(host)
            trackers.append(block(tid, host, 8))
            tid += 1

    for host in (DATA / "tracker-hosts.txt").read_text().splitlines():
        host = host.strip().lower()
        if not host or host in seen_trackers:
            continue
        if len(trackers) >= TRACKER_RULE_CAP:
            break
        seen_trackers.add(host)
        trackers.append(block(tid, host, 8))
        tid += 1

    # Chrome DNR RE2 rejects complex/long alternations; keep one simple allow rule per token.
    signed_tokens = [
        "x-amz-signature",
        "x-amz-credential",
        "x-amz-security-token",
        "x-amz-algorithm",
        "payment_intent_client_secret",
        "payment_intent",
        "access_token",
        "id_token",
        "refresh_token",
        "signature",
        "token",
        "sig",
    ]
    cleaning = [
        {
            "id": index,
            "priority": 100,
            "action": {"type": "allow"},
            "condition": {
                "regexFilter": rf"[?&]{token}=",
                "resourceTypes": ["main_frame", "sub_frame", "xmlhttprequest"],
            },
        }
        for index, token in enumerate(signed_tokens, start=1)
    ]
    cleaning.append(
        {
            "id": len(signed_tokens) + 1,
            "priority": 2,
            "action": {"type": "redirect", "redirect": {"transform": {"queryTransform": {"removeParams": PARAMS}}}},
            "condition": {"resourceTypes": ["main_frame", "sub_frame", "xmlhttprequest"]},
        }
    )

    # Always-on allow so the Safe DNS probe is not treated as "On" when this
    # extension would itself block the advertising test URL. Keep host and path
    # in sync with packages/core/src/connection/probe.ts (DNS_PROBE_BLOCKED_URL).
    # Only the probe's fetch (XHR/other) is allowed; ad scripts stay blocked.
    dns_probe = [
        {
            "id": 1,
            "priority": 1000,
            "action": {"type": "allow"},
            "condition": {
                "urlFilter": "||pagead2.googlesyndication.com/pagead/show_ads.js",
                "resourceTypes": ["xmlhttprequest", "other"],
            },
        }
    ]

    reserved = len(cleaning) + len(dns_probe)
    tracker_budget = max(0, STATIC_RULE_BUDGET - len(chrome_rules) - reserved)
    if len(trackers) > tracker_budget:
        trackers = trackers[:tracker_budget]

    total_static = len(chrome_rules) + len(trackers) + reserved
    if total_static > STATIC_RULE_BUDGET:
        raise SystemExit(
            f"static rules {total_static} exceed shared budget {STATIC_RULE_BUDGET}"
        )

    chrome_shards = shard_rules(chrome_rules, RULESET_SHARD_SIZE)
    firefox_shards = shard_rules(firefox_rules, RULESET_SHARD_SIZE)
    threat_rulesets = [
        {
            "id": ruleset_id(index),
            "chromium": shard_filename("chromium", index),
            "firefox": shard_filename("firefox", index),
            "packed": packed_filename(index),
            "rules": len(shard),
        }
        for index, shard in enumerate(chrome_shards)
    ]

    clear_previous_threat_shards()
    for index, shard in enumerate(chrome_shards):
        (OUT / shard_filename("chromium", index)).write_text(json.dumps(shard, separators=(",", ":")))
    for index, shard in enumerate(firefox_shards):
        (OUT / shard_filename("firefox", index)).write_text(json.dumps(shard, separators=(",", ":")))
    (OUT / "trackers.json").write_text(json.dumps(trackers, separators=(",", ":")))
    (OUT / "cleaning.json").write_text(json.dumps(cleaning, indent=2))
    (OUT / "dns-probe.json").write_text(json.dumps(dns_probe, indent=2))
    meta = {
        "threatRules": len(chrome_rules),
        "trackerRules": len(trackers),
        "cleaningRules": len(cleaning),
        "dnsProbeRules": len(dns_probe),
        "totalStaticRules": total_static,
        "cap": threat_cap,
        "staticRuleBudget": STATIC_RULE_BUDGET,
        "rulesetShardSize": RULESET_SHARD_SIZE,
        "threatRulesets": threat_rulesets,
        "packedThreatFiles": [f"rules/{item['packed']}" for item in threat_rulesets],
        "testHost": TEST_HOST,
        "included": included,
        "skipped": skipped,
        "note": (
            "Threat rules are the full qualifying badware host list plus a code-point "
            f"prefix of HaGeZi TIF mini until {threat_cap} rules. Rules are split across "
            "enabled static rulesets. Tracker rules fill the remaining shared "
            f"{STATIC_RULE_BUDGET}-rule budget used by Chromium and Firefox. The manual "
            "checker uses the full TIF snapshot. Tracker rules are not malware verdicts."
        ),
    }
    (OUT / "meta.json").write_text(json.dumps(meta, indent=2))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
