# ALT-01 — Native own-window authority LAB
08/12/2026. Owner GO HIGH. Baseline 798ec5599d87633ea00d89d690902042c8af1f77.
R2 browser diagnostic GREEN, opaque child cannot obtain qualified ScreenDetails; GATE04 HOLD.

## Scope and decision
Use standard Python 3.12 ctypes/Win32, no new package or framework. Separate laboratory module, two hidden windows owned by its own process only. No real clinician or browser PID binding, no clinical session, no route, IPC, database, patient media, physical equipment, actual projection, packaging or production changes. No general-purpose desktop bridge. No display driver installation.
Set per-monitor DPI awareness V2, enumerate monitors and work areas, read HWND ownership, actual rectangle, MonitorFromWindow without nearest fallback, DPI. Exact two nonoverlapping monitors and full recipient containment within other monitor work area, binding to both window identities and immutable observations. Explicit start, one-use state, bounded synthetic authority lifetime, reject before staging and clear on changed observation or exception. No automatic reopen. Native test marker constant and hidden.
The prototype deliberately does not implement real authorization or visible window lifecycle. A one-shot pre/post observation cannot guarantee zero-frame leakage, continuous message-loop monitoring, or OS compositor behavior. Closing the synthetic gate is not clinical clearance.

## Proof
23 policy cases on Windows CI use explicit synthetic observations, including negative coordinates and differing DPI, positive binding and no reopen, invalid topology, foreign identity, straddling, revocation, expiry, and changes before/after staging. Separate actual Win32 probe checks per-monitor awareness, native hidden HWND identity, unknown HWND refusal, same-monitor refusal, SetWindowPos and exact readback, cleanup. If runner has exactly two distinct monitors, optional actual hidden placement/move-back branch is required to pass when exercised; otherwise record UNTESTABLE_TOPOLOGY. A single-screen runner cannot establish actual dual-screen authority.
No rendered UI/UX certification. No hardware tests outside LOT10. No regression claim on 159 historical R6 tests because product files untouched; replay on convergence required.

## Remaining gates
Review report at exact HEAD, identify whether two-screen native branch ran. If it did not, design an isolated qualified virtual Windows multi-display harness or retain HOLD (no driver installs without explicit approval). Next separate scope: real local process identity/IPC authority and binding to verified practitioner session, live event/poll/expiry supervision and terminal clearing, visible rendering accessibility and privacy; physical placement/disconnect/DPI only LOT10. SEC01/02, D4 scientific and G6 remain blocking. No activation or merge.
