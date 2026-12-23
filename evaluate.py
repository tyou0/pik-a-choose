"""Run bounded, deterministic subscription-only pilot checks; never invent evidence."""
import asyncio
import datetime
import hashlib
import json
import os
from pathlib import Path

import httpx

from policy import catalog

ROOT = Path(__file__).resolve().parent
CASES = {
    "extraction": [
        ("Return only the email in: Contact Ada at ada@example.com today.", "ada@example.com"),
        ("Return only the invoice ID in: Invoice INV-2048, total USD 54.", "INV-2048"),
        ("Return only the city in: Name: Mina. City: Seoul. Country: Korea.", "Seoul")],
    "routine": [
        ("Sort these words alphabetically. Return only comma-separated words with no spaces: pear,apple,banana", "apple,banana,pear"),
        ("Convert HELLO WORLD to lowercase. Return only the converted text.", "hello world"),
        ("Return only the plural of the English noun cat.", "cats")],
    "reasoning": [
        ("What is 13 multiplied by 19? Return only the integer.", "247"),
        ("A box has 7 red balls and 5 blue balls. Three red balls are removed. How many balls remain? Return only the integer.", "9"),
        ("What is the value of len(set([1, 2, 2, 3])) in Python? Return only the integer.", "3")]
}


async def main():
    runtime = Path(os.environ.get("PICKACHU_RUNTIME", ROOT / ".runtime"))
    secret = json.loads((runtime / "secrets.json").read_text())
    data, digest = catalog(ROOT / "catalog.json")
    if not secret.get("upstream_base_url"):
        raise SystemExit("Run deploy/setup_runtime.py with --base-url and --key-file first")
    if any(route["funding"] != "subscription" for route in data["routes"]):
        raise SystemExit("Pilot checks require a subscription-only catalog")
    suite = hashlib.sha256(json.dumps(CASES, sort_keys=True).encode()).hexdigest()
    result = {"created": datetime.datetime.now(datetime.timezone.utc).isoformat(), "catalog_sha256": digest,
              "suite_sha256": suite, "scope": "Small synthetic pilot; not general accuracy certification", "models": {}}
    async with httpx.AsyncClient(timeout=100) as client:
        for route in data["routes"]:
            reference = "claude-opus-5-5" if route["family"] == "claude" else "gpt-6.1-sol"
            categories = {}
            for category, cases in CASES.items():
                passed = 0
                failures = []
                for index, (prompt, expected) in enumerate(cases):
                    try:
                        response = await client.post(secret["upstream_base_url"] + "/chat/completions",
                            headers={"Authorization": "Bearer " + secret["upstream_key"]},
                            json={"model": route["id"], "messages": [{"role": "user", "content": prompt}],
                                  "max_tokens": 128, "stream": False})
                        response.raise_for_status()
                        value = response.json()["choices"][0]["message"].get("content", "").strip().strip('`').strip()
                        passed += value == expected
                        if value != expected:
                            failures.append({"case": index, "type": "wrong_answer"})
                    except (httpx.HTTPError, ValueError, KeyError, IndexError, AttributeError):
                        failures.append({"case": index, "type": "execution_error"})
                categories[category] = {"passed": passed, "total": len(cases), "reference": reference,
                                        "suite_sha256": suite, "failures": failures}
                print(json.dumps({"model": route["id"], "category": category, "passed": passed, "total": len(cases)}), flush=True)
            result["models"][route["id"]] = categories
            temp = runtime / "evidence.json.tmp"
            temp.write_text(json.dumps(result, indent=2))
            temp.chmod(0o600)
            temp.replace(runtime / "evidence.json")


if __name__ == "__main__":
    asyncio.run(main())
