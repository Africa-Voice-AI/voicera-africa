from __future__ import annotations

import argparse
import json

from app.services import hello_tractor_mock


def _resolve_staff_ref(county: str, role: str, staff_name: str) -> str:
    """Pick whose view to preview.

    The tools take this from the caller's resolved session identity. This script
    has no caller - it is an offline look at the data - so it stands in for the
    directory and picks the first staff member of the role when none is named.
    """
    hub = hello_tractor_mock.pilot_hub(county)
    if hub is None:
        return staff_name
    pool = {
        "booking_agent": hello_tractor_mock._all_booking_agents(hub),
        "champion_agent": hub["champions"],
        "hub_manager": [hub["manager"]],
    }[role]
    match = next(
        (staff for staff in pool if not staff_name or staff_name.casefold() in staff["name"].casefold()),
        None,
    )
    return match["staff_id"] if match else staff_name


def build_preview(
    county: str,
    role: str,
    staff_name: str = "",
    request_reference: str = "",
    service_date: str = "",
) -> dict:
    if role not in ("booking_agent", "champion_agent", "hub_manager"):
        raise hello_tractor_mock.MockOperationError(
            "role must be booking_agent, champion_agent, or hub_manager"
        )
    staff_ref = _resolve_staff_ref(county, role, staff_name)
    if role == "booking_agent":
        briefing = hello_tractor_mock.booking_agent_briefing(county, staff_ref)
    elif role == "champion_agent":
        briefing = hello_tractor_mock.champion_agent_briefing(county, staff_ref)
    else:
        briefing = hello_tractor_mock.hub_manager_briefing(county, staff_ref)

    schedule = hello_tractor_mock.dispatch_schedule(county, role, staff_ref, service_date)
    preview = {
        "mode": "synthetic_demo",
        "county": county,
        "role": role,
        "briefing": briefing,
        "dispatch_schedule": schedule,
    }
    if request_reference:
        preview["farmer_request"] = hello_tractor_mock.farmer_request_details(
            county, role, request_reference, staff_ref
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
