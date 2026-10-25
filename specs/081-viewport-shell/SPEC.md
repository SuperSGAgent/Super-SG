# SPEC081 — Fluid viewport application shell

User4556 reports the current site does not fill the window and has black borders.
Read-only Chromium measurement confirms the shared centered1600px frame leaves
480px on each side at2560px; the fresh public page does not reproduce literal
black canvas, so distinguish confirmed frame gutters from browser/OS framing.

Use existing Next/React/Tailwind. Make both user/admin application frames full
viewport width, edge-aligned sidebar and minimum dynamic viewport height; provide
a consistent opaque root/shell canvas. Let short mobile pages keep navigation at
the bottom. Preserve local readable card/text constraints, all navigation, keyboard
access, auth/AdminBoundary, state and business behavior. No body overflow clipping
to disguise layout errors, no forced browser fullscreen/zoom or dark-theme removal.

Verify390/1440/1920/2560px widths with real Chromium geometry/screenshots and fresh
console checks. Old user-profile confirmation dialogs stay untouched. An isolated
unauthenticated browser blocks all writes/auth creation; candidate production HTML
and assets may be intercepted locally on the existing origin, without new serving
ports. These layout fixtures do not establish real login or privileged workflows.
Run existing Web regressions/lint/production build and repository CI commands,
exact-head protected delivery; only verified3300 Web needs restart, not API/workers.
No database/model/config changes or UAT fixtures copied into main.

## Diagnosis and acceptance

User clarified the edge appears at the right and bottom after enlarging the
browser. The existing tab had inner1280x900 while its native window was1563x960
(browser content height873). This is a leftover test device-metrics override, not
a black CSS color. A fresh CDP session's clearDeviceMetricsOverride alone did not
remove the existing metrics; setting width/height/deviceScaleFactor to zero did.
After detaching, native-window shrink/grow produced1483x793 then1563x873 page
viewports. Original window bounds, page/session/history and unrelated pending
publication confirmations were preserved. No browser process restart, page reload,
forced zoom/fullscreen, or dialog acceptance was used.

Separately remove centered shared-shell width caps and supply an opaque minimum
viewport-height flex canvas. This prevents confirmed large-screen gutters and
keeps short-page mobile navigation at the bottom, without widening local prose.
Production candidate HTML/assets were tested on the existing origin in an isolated
read-only browser: rental, travel and secondhand at390/1440/1920/2560px, including
shrinking back to mobile. Geometry asserts full-width frame, no document overflow,
opaque root and viewport-filling shell. Wait for repaint before resize screenshots.
These public-layout fixtures do not establish signed-in or privileged workflows.

Local gates:1723 backend,7 contacts and162 Web checks; Ruff from apps/api,
Web ESLint and isolated production build passed. Only the shared layout files and
this SPEC change. Final exact-head CI and serving-main verification recorded in
the delivery report; API/workers/database/model configuration must remain unchanged.
