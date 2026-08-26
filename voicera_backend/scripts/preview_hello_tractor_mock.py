from __future__ import annotations

import argparse
import json

from app.services import hello_tractor_mock


def build_preview(
    county: str,
    role: str,
    staff_name: str = "",
    request_reference: str = "",
    service_date: str = "",
) -> dict:
    if role == "booking_agent":
        briefing = hello_tractor_mock.booking_agent_briefing(county, staff_name)
    elif role == "champion_agent":
        briefing = hello_tractor_mock.champion_agent_briefing(county, staff_name)
    elif role == "hub_manager":
        briefing = hello_tractor_mock.hub_manager_briefing(county)
    else:
        raise hello_tractor_mock.MockOperationError(
            "role must be booking_agent, champion_agent, or hub_manager"
        )

    schedule = hello_tractor_mock.dispatch_schedule(county, role, staff_name, service_date)
    preview = {
        "mode": "synthetic_demo",
        "county": county,
        "role": role,
        "briefing": briefing,
        "dispatch_schedule": schedule,
    }
    if request_reference:
        preview["farmer_request"] = hello_tractor_mock.farmer_request_details(
            county, role, request_reference, staff_name
        )
    return preview


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Preview fictional Hello Tractor pilot operations without partner API access."
    )
    parser.add_argument("--county", required=True, choices=("Kisumu", "Busia"))
    parser.add_argument(
        "--role", required=True, choices=("booking_agent", "champion_agent", "hub_manager")
    )
    parser.add_argument("--staff-name", default="")
    parser.add_argument("--request-reference", default="")
    parser.add_argument("--service-date", default="")
    args = parser.parse_args()
    print(
        json.dumps(
            build_preview(
                county=args.county,
                role=args.role,
                staff_name=args.staff_name,
                request_reference=args.request_reference,
                service_date=args.service_date,
            ),
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
