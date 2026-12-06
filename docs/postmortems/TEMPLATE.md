# Post-mortem — <incident id>: <one-line cause>

Status: draft | reviewed | published
Incident lead: <name>
Authors: <names>
Date of incident: <YYYY-MM-DD>
Date of publication: <YYYY-MM-DD>
Severity: <S1 loss of funds / S2 exposed credential / S3 control gap / S4 near miss>

## Summary

Two or three sentences a person who was not there can read: what was at risk, what
happened, what stopped it, and what the reader must do.

## Impact

- Funds: <amount and asset, or "none moved">
- Credentials: <which keys, whose, revoked at what time>
- Users: <how many, what they saw>
- Data: <what was read, exported or lost>
- Duration: <first bad event to last bad effect, in UTC>

## Timeline (UTC)

Every line is a fact with a source: a log line, a switch `updated_at`, a transaction
signature, a request id.

| Time | Event | Source |
|---|---|---|
|  |  |  |

Include detection, the kill switch, the executor stop, each revocation, the sweep, the
disclosure and the end of the incident.

## Root cause

The mechanism, not the person. Name the missing check, the wrong default or the unclear
procedure. If a second condition was needed, name it.

## Detection

- What noticed first: <alert, user report, review>
- Time from first bad event to detection: <seconds>
- Why it was not earlier: <the gap, honestly>

## Response

- Time to kill: <seconds, measured; link the drill transcript if one applies>
- Time to revoke each credential: <seconds>
- What the runbook said, and where the responder had to improvise

## What went well

Short list; no praise that is not a fact.

## The test that would have caught it

One test, the file and line it lands in, and the failure it reproduces without the fix.
It lands before the fix is announced (`SAFETY.md` §7).

## Action items

| Action | Owner | Due | Tracking |
|---|---|---|---|
|  |  |  |  |

## Disclosure

Link the advisory, the affected versions, the fixed version and the 90-day window from
[`SECURITY.md`](../SECURITY.md). Never include a working exploit or key material here.
