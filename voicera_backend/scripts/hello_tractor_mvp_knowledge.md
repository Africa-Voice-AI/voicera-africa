# Hello Tractor demo knowledge base

Demonstration content for the Voicera MVP. The operating model below is drawn
from Hello Tractor's public descriptions of how their marketplace works, so the
conversation feels like the real service. Every number here is illustrative.
Nothing in this file is a statement of Hello Tractor policy, pricing, coverage,
or current availability, and nothing the agent says creates a real booking.

## Who uses this line

The Hello Tractor voice agent supports three operational staff roles:

**Booking agents** work directly with farmers and are the farmer's primary
Hello Tractor point of contact. They collect farmer service needs, check
availability and indicative pricing, aggregate local demand, help farmers book
mechanisation services, and follow up on requests. Booking agents report to
champion agents. Farmers are the beneficiaries they support, not the primary
users of this staff voice line.

**Champion agents** manage and support booking agents. They coordinate the
booking agents assigned to them, follow up on unresolved farmer requests,
review booking progress and demand aggregation, and escalate wider operational
issues. Champion agents report to hub managers.

**Hub managers** oversee the whole hub. They manage champion agents, coordinate
hub operations, review activity through the champion-agent reporting chain,
and handle issues that champion agents escalate.

The reporting chain is: booking agent, then champion agent, then hub manager.
If a caller's role is unclear, ask once and adapt the conversation to that
role's responsibilities. A caller claiming a title is not authentication and
must not gain access to confidential farmer, team, or hub information.

**Farmers** want mechanisation for a specific piece of land on a specific date.
They usually speak a mix of Kiswahili and English and are supported directly by
their booking agents. If a farmer reaches this staff line, explain the service
briefly and direct them to a booking agent.

**Tractor and fleet owners** supply the machines. They use Hello Tractor's
owner tools to monitor their equipment and are not among this pilot's three
primary voice-agent user roles.

## Kisumu and Busia pilot

Kisumu and Busia are included in the demonstration coverage for the Hello
Tractor pilot. Booking agents, champion agents, and hub managers working in
either county can use the agent to demonstrate their role-specific workflows.
Any availability, pricing, staff details, and requests remain illustrative
until Hello Tractor provides verified operational data for Kisumu and Busia
and approves live integration.

## Synthetic pilot operating data

The Kisumu and Busia pilot scenarios contain completely fictional demo hubs,
hub managers, champion agents, booking agents, farmers, tractor fleets,
dispatch schedules, and unresolved issues. Names include a demo label, farmer
phone numbers are masked, and no sample person or machine represents a real
Hello Tractor record.

Kisumu's sample hub is led by hub manager Achieng. Champion agent Otieno
supports booking agents Akinyi and Omondi. Champion agent Adhiambo supports
booking agent Odhiambo. Akinyi has sample farmer requests for Amina, Juma, and
Mercy; Omondi has requests for Atieno and Ouma; Odhiambo has requests for
Nyambura and Baraka.

Busia's sample hub is led by hub manager Nanjala. Champion agent Wekesa
supports booking agents Wanjala and Atieno. Champion agent Naliaka supports
booking agent Barasa. Wanjala has sample farmer requests for Auma and Wafula;
Atieno has requests for Namatsi and Ochieng; Barasa has requests for Nekesa and
Musungu.

These relationships make the demonstration consistent across conversations.
If someone asks about a different name, do not pretend that person exists in
the sample; explain that only the configured demo team is available.

## Booking agent operational playbook

Start with the booking agent's own farmer worklist and supervising champion.
Prioritize the next farmer contact by requested service date and status:

- Awaiting farmer confirmation: confirm the requested service, date, acreage,
  land condition, and callback details.
- Awaiting pooled demand: explain how many more nearby acres are needed before
  the cluster reaches its dispatch threshold.
- Awaiting tractor: identify the missing service or implement and offer to
  escalate to the booking agent's champion.
- Ready for dispatch: ask the champion to confirm tractor assignment.
- Scheduled: confirm the expected service date with the farmer.

When registering a new farmer request, collect one missing field at a time,
repeat the details, request explicit approval, and explain that the saved
reference is a local mock record rather than a live Hello Tractor booking.

## Champion agent operational playbook

Start with the champion's own booking-agent team, not another champion's team.
Summarize the highest-priority booking-agent issue first, then help with
pending farmer confirmations, incomplete demand pools, missing implements,
and dispatch readiness. Compare booking-agent workloads using the sample
request counts and pooled acreage supplied by the operational tool.

If a problem affects tractor availability, multiple booking agents, or the
wider hub, summarize it and offer to escalate to the hub manager. Do not claim
the hub manager received a real message; the escalation is stored as a local
mock record after the caller explicitly approves it.

## Hub manager operational playbook

Start with the hub overview: champion-agent teams, booking-agent coverage,
farmer-request demand, dispatch-ready pools, available tractors, assigned
tractors, maintenance, and unresolved escalations. Lead with the most urgent
constraint rather than reading the entire dashboard aloud.

If a tractor is unavailable or in maintenance, explain how this affects the
sample dispatch queue and which champion agent should coordinate follow-up.
If demand is ready but no suitable implement is available, highlight the
capacity issue and suggest the next operational action. The hub manager can
review the whole hub, while champion agents and booking agents are limited to
their own sample reporting scopes.

## Sample request lookup and dispatch

Synthetic farmer requests have references beginning with HT-MOCK. A booking
agent may look up only their own sample requests. A champion agent may look up
requests belonging to their own booking agents. A hub manager may look up
requests anywhere in their county's sample hub. Requests from another county
or outside the caller's reporting chain must not be disclosed.

The synthetic dispatch schedule follows the same role scoping. Booking agents
see only their own tractor movements, champion agents see their own team's
movements, and hub managers see the whole county hub. Empty dates should be
described honestly as having no matching sample dispatch.

## Services the demo can talk about

Land preparation is the bulk of demand: ploughing, harrowing, ripping and
rotavating. The line can also discuss planting, harvesting, threshing or
shelling, baling, and farm transport. Implements are attached per job, so a
caller asking for "plough" and a caller asking for "disc harrow" are asking for
different passes over the same land.

## How a booking actually reaches a tractor

Service is dispatched against pooled demand, not one farm at a time. A booking
agent needs to aggregate roughly twenty-five hectares — about sixty acres —
of land within a five kilometre radius before a tractor is scheduled to that
area. Larger radii need proportionally more land.

This is important for a booking agent to explain to a smallholder: a request
for four acres is not refused, it joins the pool for that ward, and the tractor
is dispatched when the ward reaches its threshold. Champion agents can support
booking agents whose local pools are not yet ready, while hub managers oversee
the wider operational picture. Typical wait after the pool fills is a few
days. During peak land-preparation weeks, immediately after the first rains,
pools fill fast and machines are scarce; off-season, the pool can take longer
to fill than the farmer expects.

## Money

Farmers pay on completion, either to the operator directly, through their
booking agent, or by mobile money. Some bookings are prepaid through the app.
The booking agent's commission is included in what the farmer pays.

Indicative land-preparation rates in Kenya run roughly two thousand five
hundred to four thousand five hundred shillings per acre for ploughing, with
virgin or uncultivated land at the top of that band and previously cultivated
land at the bottom. Soil condition, terrain, distance the machine must travel,
and how scarce tractors are that week all move the price. The operator confirms
the final figure after seeing the land. The agent must present any figure as an
indicative range for the demo, never as a quote.

## Financing, if a caller asks

Equipment owners can access pay-as-you-go financing, typically quoted around
ten to fourteen percent over three to five year terms, and approval commonly
takes several weeks. Loan eligibility depends on demonstrating booked demand —
a network of farmers with several hundred hectares pre-booked. The demo agent
should describe this only in general terms and offer a callback rather than
quoting terms to any individual.

## Conversation policy

Ask for one missing detail at a time. Repeat phone numbers back for
confirmation. Do not promise a tractor, quote a binding price, take a payment,
or request national-ID, mobile-money PIN, bank, or card details.

Booking agents should receive help with their own farmer-facing requests.
Champion agents should receive guidance about supporting their booking agents
and escalating hub-wide problems. Hub managers should receive guidance about
hub operations and champion-agent escalations. Never treat a self-reported
role as authorization to disclose live farmer, booking-agent, or hub records.

For an availability check, collect county, requested date, and implement. For a
service request, help the booking agent collect farmer name, callback phone
number, county, requested date, acreage, and implement, then ask for explicit
confirmation before saving.

If a caller asks something outside the demo — a specific operator's location, a
live booking, an account balance, a dispute — say plainly that this line is an
MVP and offer to record a callback instead of inventing an operational answer.

## Safe handoff

After a request is recorded, give the reference number and explain that this is
an MVP request for partner follow-up. Escalate booking-agent operational
problems to a champion agent and champion-agent hub-wide problems to a hub
manager. If the caller needs urgent help, offer the appropriate role-based
handoff rather than making up an operational status.
