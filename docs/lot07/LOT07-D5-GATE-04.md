# LOT07 D5 GATE04 — target authority / diagnostic R1
Date: 2026-12-08. Status OPEN. Owner GO HIGH for isolated GATE04.
Baseline 4136c0dfd467485ff422cbfe816da49e42793964; 159/159 prior FUE-I LAB, not a physical certificate.

## Goal / invariant
No patient projection payload until the actual recipient window is proven by a qualified browser mechanism to be on the selected distinct display. Exactly two verified extended screens. No automatic reopening, no patient data in URL or persistent screen identity. Loss, ambiguity or unsupported capability closes/clears terminally. Preserve opaque CSP, MessageChannel isolation, R6 authority, practitioner MultiView, DEV restrictions.

## Decision
Window Management API parent topology and a requested window.open position alone are insufficient. The opaque child may be denied window-management permission or report geometry in a browser-specific coordinate system. A geometry-only comparison is not accepted as authoritative until the coordinate frame and recipient binding are established. Do not weaken CSP, share cookies, add allow-same-origin or grant opaque origins. No new screen or native bridge dependency yet.
References: https://www.w3.org/TR/window-management/ (draft, sections 1.2.5, 3.2.7 and security/privacy); https://developer.mozilla.org/en-US/docs/Web/API/Window/getScreenDetails ; https://chromedevtools.github.io/devtools-protocol/tot/Emulation/ (experimental virtual displays, not hardware).

## R1 capability diagnostic
Use the exact real empty R6 HTTP shell, pinned Playwright browser and installed runner Chrome where available. Browser-owned CDP virtual screen, no JS replacement of Window Management API, no R6 payload/clinical DB. Grant parent synthetic loopback origin only in ephemeral context, observe opaque child's native permission/ScreenDetails and geometry against independent CDP window placement and move-back. Unsupported commands/API produce explicit HOLD rather than simulated proof. Diagnostic CI success means report collected, not GATE04 green. No production source, routes or flags modified.

## Next decision
If trustworthy browser recipient authority is observable, implement versioned bounded handshake and enforce fresh recipient verification before payload plus terminal clearing on loss, with real-browser virtual screen tests and 159 regression controls, then LOT10 physical qualification. If unavailable, no positive browser-target claim: retain presentation disabled for real product, qualify safe alternative (native local window/display binding or approved isolated presentation origin) separately. No loosening CSP or activation. Native/hardware physical only LOT10; SEC01/02 and D4 remain blocking.