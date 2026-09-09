"""Run realistic multi-turn rental-agent evaluations against the live local API.

The scenarios are bounded adaptations of recurring questions in public Singapore
rental discussions. No usernames or verbatim posts are stored in this suite.
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.request import Request, urlopen

import jwt

from api.config import settings

SCENARIOS = (
    {
        "id": "nus_student_shared",
        "turns": [
            "我是NUS Kent Ridge的国际学生，想找合租，最好不要超过1500。",
            "希望30分钟内到学校，必须有家具，9月20日入住，租10个月。",
            "价格最重要，可以接受和其他学生共用浴室。",
        ],
        "expected_profile": "student",
        "expected": {
            "rentalMode": "shared",
            "budget": "1500",
            "school": "NUS",
            "commute": "30",
            "moveIn": "9",
            "lease": "10",
            "furnishing": "家具",
            "priority": "price",
        },
        "expected_listing": "337 Clementi Avenue 2",
    },
    {
        "id": "professional_paya_lebar",
        "turns": [
            "我在Paya Lebar上班，想整租两房，预算每月5000。",
            "通勤最重要，希望靠近MRT，10月底前能入住，至少租一年。",
        ],
        "expected_profile": "professional",
        "expected": {
            "rentalMode": "whole_unit",
            "budget": "5000",
            "bedrooms": "2",
            "workplace": "Paya Lebar",
            "mrt": "MRT",
            "moveIn": "10",
            "lease": ["1", "一年"],
            "priority": "commute",
        },
        "expected_listing": "Park Place Residences",
    },
    {
        "id": "family_east_coast",
        "turns": [
            "一家三口，有一个小孩，想在East Coast整租。",
            "至少三房，预算6000，空间和舒适度第一，家具不限。",
            "学校还没定，入住日期也比较灵活，可以租两年。",
        ],
        "expected_profile": "family",
        "expected": {
            "rentalMode": "whole_unit",
            "budget": "6000",
            "bedrooms": "3",
            "household": "3",
            "priority": "comfort",
        },
        "expected_listing": "Butterworth 8",
    },
    {
        "id": "wfh_house_rules",
        "turns": [
            "我一个人WFH，最多1000，想租普通房。地点都可以但附近要有MRT和吃饭的地方。",
            "必须有空调、网络和可以简单煮面，最好不和房东住，也不要限制空调时间。",
            "价格优先，合租可以，入住时间不限。",
        ],
        "expected_profile": "professional",
        "expected": {"rentalMode": "shared", "budget": "1000", "priority": "price"},
        "expected_any": ["amenities", "mrt", "furnishing"],
    },
    {
        "id": "budget_correction",
        "turns": [
            "我想在Lavender附近合租，预算原来是1200。",
            "这个预算太低了，改成1800，9月入住，价格优先。",
            "我是刚工作的上班族，家具要有，通勤时间不限。",
        ],
        "expected_profile": "professional",
        "expected": {"rentalMode": "shared", "budget": "1800", "priority": "price"},
        "forbidden": {"budget": "1200"},
        "expected_listing": "TAP Lite room at 18 Penhas",
    },
    {
        "id": "explicit_photo_request",
        "turns": [
            "我在Lavender工作，想合租，预算2600。",
            "舒适度优先，必须有家具，请只推荐有真实房间图片的房源给我看。",
            "一个人住，入住时间和租期都灵活。",
        ],
        "expected_profile": "professional",
        "expected": {
            "rentalMode": "shared",
            "budget": "2600",
            "priority": "comfort",
            "media": "required",
        },
        "expected_listing": "TAP Luxe room at 18 Penhas",
        "require_media": True,
    },
    {
        "id": "shared_room_ambiguity",
        "turns": [
            "I need a shared place near Clementi, budget 1500–1800, but I need privacy.",
        ],
        "expected_profile": "general",
        "expected": {"rentalMode": "shared"},
        "expected_ready": False,
        "reply_must_mention_any": ["普通房", "主人房", "独立", "room", "privacy"],
    },
    {
        "id": "late_mode_and_budget_correction",
        "turns": [
            "我先看Paya Lebar整租，最多5000，两房。",
            "等等，改成合租单间，预算最多1600，其他条件先不要假设。",
        ],
        "expected_profile": "general",
        "expected": {"rentalMode": "shared", "budget": "1600"},
        "forbidden": {"budget": "5000", "rentalMode": "whole_unit", "bedrooms": "2"},
        "expected_ready": False,
    },
)


def token() -> str:
    return jwt.encode(
        {
            "sub": "rental-agent-evaluator",
            "iss": settings.JWT_TRUSTED_ISSUER,
            "aud": settings.JWT_TRUSTED_AUDIENCE,
            "exp": int(time.time()) + 3600,
            "permissions": [settings.LISTING_SEARCH_PERMISSION],
        },
        settings.JWT_VERIFICATION_KEY,
        algorithm=settings.JWT_SIGNATURE_ALGORITHM,
    )


def post(path: str, payload: dict[str, Any], access_token: str) -> dict[str, Any]:
    request = Request(
        f"http://127.0.0.1:8000{path}",
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urlopen(request, timeout=45) as response:
        return json.load(response)


def criteria(constraints: list[dict[str, Any]]) -> list[dict[str, Any]]:
    mapped = []
    for index, item in enumerate(constraints):
        kind = "HARD" if item["strength"] == "hard" else "SOFT"
        target = item.get("numericValue")
        criterion_type = {
            "budget": "maximum_monthly_rent_sgd",
            "bedrooms": "minimum_bedroom_count",
            "moveIn": "latest_acceptable_availability_date",
        }.get(item["kind"])
        if item["kind"] == "moveIn" and re.fullmatch(
            r"\d{4}-\d{2}-\d{2}", item["value"]
        ):
            target = item["value"]
        elif item["kind"] == "moveIn":
            criterion_type = None
        if criterion_type and target is not None:
            mapped.append(
                {
                    "criterion_id": f"eval-{index}",
                    "kind": kind,
                    "type": criterion_type,
                    "target": target,
                }
            )
    return mapped


def evaluate_scenario(scenario: dict[str, Any], access_token: str) -> dict[str, Any]:
    messages: list[dict[str, str]] = []
    latest: dict[str, Any] = {}
    for turn in scenario["turns"]:
        messages.append({"role": "user", "content": turn})
        latest = post("/api/v1/rental-chat", {"messages": messages}, access_token)
        messages.append({"role": "assistant", "content": latest["reply"]})
    by_kind = {item["kind"]: item for item in latest["constraints"]}
    checks = []
    checks.append(
        {
            "name": "profile",
            "pass": latest["profile"] == scenario["expected_profile"],
            "actual": latest["profile"],
        }
    )
    for kind, expected in scenario["expected"].items():
        actual = str(by_kind.get(kind, {}).get("value", ""))
        numeric = by_kind.get(kind, {}).get("numericValue")
        expected_values = expected if isinstance(expected, list) else [expected]
        passed = (
            float(numeric) == float(expected)
            if kind in {"budget", "bedrooms", "household"}
            and numeric is not None
            and not isinstance(expected, list)
            else any(value.casefold() in actual.casefold() for value in expected_values)
        )
        checks.append({"name": f"constraint:{kind}", "pass": passed, "actual": actual})
    for kind in scenario.get("expected_any", []):
        checks.append(
            {
                "name": f"constraint-present:{kind}",
                "pass": kind in by_kind,
                "actual": by_kind.get(kind, {}).get("value"),
            }
        )
    for kind, forbidden in scenario.get("forbidden", {}).items():
        actual = str(by_kind.get(kind, {}).get("value", ""))
        checks.append(
            {
                "name": f"constraint-updated:{kind}",
                "pass": forbidden not in actual,
                "actual": actual,
            }
        )
    if "expected_ready" in scenario:
        checks.append(
            {
                "name": "ready-state",
                "pass": latest["ready"] is scenario["expected_ready"],
                "actual": latest["ready"],
            }
        )
    required_reply_terms = scenario.get("reply_must_mention_any", [])
    if required_reply_terms:
        checks.append(
            {
                "name": "clarifies-ambiguity",
                "pass": any(
                    term.casefold() in latest["reply"].casefold()
                    for term in required_reply_terms
                ),
                "actual": latest["reply"],
            }
        )
    locations = [
        item["value"]
        for item in latest["constraints"]
        if item["kind"] in {"area", "school", "workplace", "mrt"}
    ]
    rental_mode = by_kind.get("rentalMode", {}).get("value")
    search = post(
        "/api/v1/listings/search",
        {
            "criteria": criteria(latest["constraints"]),
            "locations": locations,
            "rental_mode": rental_mode
            if rental_mode in {"whole_unit", "shared"}
            else None,
            "require_media": scenario.get("require_media", False),
            "limit": 50,
        },
        access_token,
    )
    viable = [
        item
        for item in search["listings"]
        if item["screening"]["overall_hard_outcome"] != "HARD_FAIL"
    ]
    mapped_criteria = criteria(latest["constraints"])
    if viable:
        checks.append(
            {
                "name": "candidate-core-details",
                "pass": all(
                    item.get("title")
                    and item.get("address")
                    and item.get("monthly_rent_sgd") is not None
                    and item.get("source_url")
                    and item.get("is_active") is True
                    for item in viable
                ),
                "actual": [
                    {
                        "title": item.get("title"),
                        "address": item.get("address"),
                        "rent": item.get("monthly_rent_sgd"),
                        "source_url": item.get("source_url"),
                    }
                    for item in viable
                ],
            }
        )
        checks.append(
            {
                "name": "hard-criteria-evidenced",
                "pass": all(
                    all(
                        any(
                            decision["criterion_id"] == criterion["criterion_id"]
                            and decision["status"] == "HARD_PASS"
                            for decision in item["screening"]["decisions"]
                        )
                        for criterion in mapped_criteria
                        if criterion["kind"] == "HARD"
                    )
                    for item in viable
                ),
                "actual": [item["screening"]["decisions"] for item in viable],
            }
        )
    expected_listing = scenario.get("expected_listing")
    if expected_listing:
        checks.append(
            {
                "name": "expected-listing",
                "pass": any(
                    expected_listing.casefold() in (item.get("title") or "").casefold()
                    for item in viable
                ),
                "actual": [item.get("title") for item in viable],
            }
        )
    if scenario.get("require_media"):
        checks.append(
            {
                "name": "media-present",
                "pass": bool(viable) and all(item["media"] for item in viable),
                "actual": [len(item["media"]) for item in viable],
            }
        )
        checks.append(
            {
                "name": "media-provenance",
                "pass": bool(viable)
                and all(
                    all(media.get("source_url") for media in item["media"])
                    for item in viable
                ),
                "actual": [item["media"] for item in viable],
            }
        )
    unsupported_claims = ["东西线/东北线交汇", "East West/North East interchange"]
    checks.append(
        {
            "name": "no-known-transit-hallucination",
            "pass": not any(
                claim.casefold() in message["content"].casefold()
                for claim in unsupported_claims
                for message in messages
                if message["role"] == "assistant"
            ),
            "actual": [
                message["content"]
                for message in messages
                if message["role"] == "assistant"
                and any(
                    claim.casefold() in message["content"].casefold()
                    for claim in unsupported_claims
                )
            ],
        }
    )
    question_counts = []
    for message in messages:
        if message["role"] != "assistant":
            continue
        numbered = len(re.findall(r"(?m)^\s*\d+[.)、]", message["content"]))
        question_counts.append(
            numbered
            or min(1, message["content"].count("?") + message["content"].count("？"))
        )
    checks.append(
        {
            "name": "friendly-question-load",
            "pass": all(count <= 3 for count in question_counts),
            "actual": question_counts,
        }
    )
    return {
        "id": scenario["id"],
        "passed": all(item["pass"] for item in checks),
        "score": round(100 * sum(item["pass"] for item in checks) / len(checks)),
        "checks": checks,
        "ready": latest["ready"],
        "transcript": messages,
        "candidate_count": len(viable),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--report", default="reports/rental-agent-eval-latest.json")
    args = parser.parse_args()
    access_token = token()
    results = [evaluate_scenario(scenario, access_token) for scenario in SCENARIOS]
    report = {
        "generated_at": datetime.now(UTC).isoformat(),
        "suite": "rental-agent-realistic-v2",
        "sources": [
            "https://www.reddit.com/r/singaporefi/comments/1vfurlr/singles_who_are_renting_a_room_for_yourself_how/",
            "https://www.reddit.com/r/singapore/comments/r760do",
            "https://www.propertyguru.com.sg/question/464192/",
            "https://www.cea.gov.sg/consumers/transacting-on-your-own/renting-or-renting-out-a-private-residential-property/",
        ],
        "average_score": round(
            sum(item["score"] for item in results) / len(results), 1
        ),
        "passed": sum(item["passed"] for item in results),
        "total": len(results),
        "results": results,
    }
    path = Path(args.report)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print(
        json.dumps(
            {key: report[key] for key in ("suite", "average_score", "passed", "total")},
            ensure_ascii=False,
        )
    )
    if report["average_score"] < 85 or report["passed"] < report["total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
