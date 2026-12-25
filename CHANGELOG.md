# Changelog

## Unreleased

- **Fixed: every detection counted twice with Yunkan 1.0 servers.** They follow
  an event with the notification sent for it, which was taken for a second event:
  device triggers fired twice and Last event lost its details.

## 0.8.1

Late details no longer look like new detections.

- **Fixed: Motion, Person, Vehicle and Animal turning on with nobody there.**
  Yunkan sends an event again when its AI description, licence plate or identity
  is ready, which can be minutes later and for several old events at once. Those
  were taken for new detections. They now only complete the event they belong to.
- **Fixed: Last event and the latest event image jumping back to an old event**
  for the same reason.
- **Someone leaving a zone no longer turns Motion on.** 0.8.0 fixed only part of
  this.
- **Device triggers fire once per event.** They used to fire again with every
  added detail, so the same person could be announced several times. Details that
  arrive later, licence plates and AI descriptions above all, are therefore not
  in the trigger data any more: to act on a plate, use the Recognised plate
  sensor as the trigger.

## 0.8.0

Presence by zone, without MQTT.

- **Every alert zone you draw on a camera is now an occupancy sensor**, named
  after the zone and attached to the camera's device. It changes the moment
  someone enters or leaves, so you can combine it with your other sensors in
  Home Assistant. Zones drawn, renamed or deleted in Yunkan are followed
  automatically. Limit the zone's target types to person for a presence sensor.
- **An unwatched zone reads as unknown, never as clear**, so an offline camera
  or a stopped detector does not switch your lights off.
- Needs the Pro tier and an admin account, and works with the servers already
  out there; no server update is required.
- **Fixed: someone leaving a zone no longer turns the Motion sensor on.** Zone
  changes were mistaken for detections, which held Motion on for 30 seconds and
  blanked the Last event sensor's details.

## 0.7.0

Connecting no longer asks for your Yunkan password.

- **You now sign in on the Yunkan server itself.** Adding the integration asks
  only for the server address; Home Assistant then opens the Yunkan sign-in page
  in a new window, and pressing Authorize there sends Home Assistant back a
  long-lived API token. Whatever way you normally sign in works — password,
  one-time code, passkey or single sign-on — and an account with two-step
  verification turned on can be used at last, which it could not be before. The
  password never reaches Home Assistant, and you can withdraw the integration's
  access at any time from the API Token page on the server.
- **Re-authenticating takes the same route.** An existing setup that still
  stores a password keeps working; the next time it asks you to re-authenticate
  against an updated server, it swaps the password for a token and forgets the
  password.
- **Older servers still ask for a username and password.** A Yunkan server
  without the authorization page falls back to the form the integration has
  always shown. Two-step verification needs a newer server.
- **A password is still an option when the authorization page will not open.**
  The address step and the re-authorization step both have a "Sign in with a
  username and password instead" box. It is there for what the authorization
  page cannot cover — a certificate your browser refuses, or a Yunkan server
  your browser cannot reach from where you are — which would otherwise leave
  you with a window that never comes back and no way past it. An account with
  two-step verification turned on still cannot sign in with a password, and now
  says so plainly instead of reporting an unexpected error.
- **The authorization page is no longer sent to an address you are not using.**
  When Home Assistant could not tell which of its own addresses your browser
  was on, it fell back to whichever one was configured — possibly one your
  browser cannot reach, which showed up much later as a window that never came
  back. It now uses a configured address only when that is the one you are on,
  and otherwise says it does not know its own address, which is something you
  can act on.
- **Withdrawn access now asks to be authorized again.** If the integration's
  token was revoked on the server, the event stream kept reconnecting and being
  refused, filling the log while everything looked fine. It stops and asks you
  to authorize again instead.
- **An authorization link is spent once it has been used.** Reopening or
  refreshing the "you can close this window" page no longer reaches the setup
  in progress.

## 0.6.2

Restores the camera entities that Home Assistant 2026.9 dropped.

- **All your cameras come back on Home Assistant 2026.9.** On 2026.9 only the
  first camera of a server kept a working live view; every other one turned
  into a leftover entity marked "no longer provided by the yunkan integration",
  and restarting either side did not bring it back. 2026.9 changed how a device
  says which hub it belongs to, and the warning about the old way was raised in
  a place that made Home Assistant abandon the camera it was in the middle of
  creating — which is every camera after the first, because those wait for the
  server for a moment as they are set up. The integration now uses the new way
  on cores that have it and the old one on cores that do not, so nothing
  changes for anyone on an earlier Home Assistant. If you already have leftover
  camera entities, they start working again on their own after the update; no
  dashboard changes are needed.

## 0.6.1

Corrects the declared Home Assistant minimum and closes a gap in the event
image proxy.

- **The minimum Home Assistant version is now 2024.12.** The options dialog
  (Configure) reads its settings from the config entry the base options flow
  class carries, and Home Assistant only moved that onto the base class in
  2024.12 — on 2024.11 exactly, opening Configure failed. Everything else the
  integration uses does exist in 2024.11, so this only corrects the version the
  integration declares; nothing changes for anyone already on 2024.12 or newer.
- **Event images are now checked against the cameras the integration exposes.**
  The proxy that serves event images to Home Assistant checked that the address
  looked like an event image, but not that the event belonged to a camera this
  integration shows — so a Home Assistant user who guessed an address could see
  a still from a camera that is switched off or archived on the server. It now
  looks the event up first and serves the image only when the event's own
  camera is one of yours, the same check the live snapshot and recording
  proxies have always done.
- **The password is masked in the setup and re-authentication forms.** It used
  to be typed in the clear.
- **README**: the per-camera buttons (refresh snapshot, PTZ directions and
  stop, voice broadcast), the preset dropdown, the broadcast text field, the
  five device actions and all five options are documented now.

## 0.6.0

Optional sidebar panel embedding the Yunkan web console.

- **The options flow can now add the full Yunkan web console to the Home
  Assistant sidebar** as an iframe panel, with a configurable title and an
  optional separate address for the browser (e.g. your HTTPS domain while the
  integration talks to the LAN address). Enabling the panel also switches on
  the server-side "Allow embedding in Home Assistant" setting automatically
  (admin account required; a repair issue explains what to do when the account
  cannot, or the server predates the setting). The panel points straight at
  your Yunkan server — the browser must reach that address directly, and an
  HTTPS Home Assistant needs an HTTPS panel URL (mixed content). See the
  README for the full checklist.

## 0.5.1

Fixes setup failing on Home Assistant 2026.8.

- **The integration loads again on Home Assistant 2026.8.** That release removed
  a helper the integration used to work out which cameras an action was aimed
  at, so the integration failed to load at startup and none of its entities
  appeared. It now uses whichever helper the running Home Assistant provides,
  so actions still resolve targets picked by entity, by device, by area, by
  floor or by label. Home Assistant 2024.11 and newer all keep working from the
  same release — there is nothing to change on your side.

## 0.5.0

Direct RTSP streaming for camera entities.

- **Cameras now stream over RTSP wherever it is reachable.** Live view used to
  go through the server's HLS playlist, which generic consumers — go2rtc behind
  the WebRTC Camera card, and its embedded player — play without any live-edge
  discipline: they start at the head of the playlist and read segments as fast
  as they download, race through the server's DVR window, then starve at the
  live edge in GOP-sized cycles. Measured against a live server, that meant
  57.8 fps delivered for a 25 fps stream while catching up. The camera entity
  now builds a direct RTSP URL from the same signed live grant it already used,
  which gives sub-second latency with no segmentation and no dependence on the
  camera's keyframe interval. There is nothing to configure.
- **Automatic fallback when RTSP cannot be reached.** The media engine serves
  RTSP on its own port, which an HTTP-only reverse proxy cannot carry. A cheap
  TCP-connect probe — cached for 10 minutes per host and port — decides at
  runtime: reachable means RTSP, unreachable means the signed HLS URL exactly
  as before. Yunkan 0.9.36 reports its RTSP port explicitly; older servers do
  not, so the default port is assumed and they keep working either way.
- **New `stream_transport` camera attribute** showing which path each camera
  actually resolved to (`rtsp` or `hls`). It is resolved when the entity is
  added, so you can see it without opening a stream, and refreshed every time
  a stream starts. The signed URL itself is deliberately kept out of the
  attributes: tokens are short-lived and attributes end up in recorder history.

## 0.4.0

Event snapshot rendering options (requests from the field — thanks Benjamin!)
and full gesture coverage.

- **Entities follow the features you enable.** Detection categories whose
  feature is switched off (per camera or server-wide) no longer create entities
  at all — no Face sensor / "latest face" image / "recognised face" sensor on a
  camera with face recognition off, and likewise for object, package, pose
  (fall), audio (baby-cry), plate and gesture. Turning a feature back on
  re-creates its entities within one poll; no reload needed — they come back
  with the same entity ids and your customisations (rename, area, icon, labels)
  intact. Motion, Online, the camera entity and every switch are always present.

  **Heads-up when upgrading:** entities for features you don't run will
  disappear on the first poll after the update. If a dashboard card or
  automation referenced one (say `image.<camera>_latest_face` on a server
  without face recognition), it will report a missing entity — turn that
  detection feature on and the entity returns, unchanged, within 30 seconds.
- **Per-camera detection switches no longer show a guessed state.** Resolving
  them needs the server-wide settings, which only an admin account can read;
  with a viewer account they used to fall back to the shipped defaults and show
  a confident "off" for features that were in fact running. They now report
  unavailable when that state is unknown — the same thing the server-wide
  switches already did. Turning one on no longer refuses based on that guess
  either: with the settings unreadable the request goes to the server and the
  server decides.
- **Gesture events**, end to end: a per-camera **Gesture** binary sensor
  (pulses on each gesture event, carrying the gesture label and the recognised
  person name as attributes), a **Latest gesture** snapshot image entity, and a
  **Recognised gesture** sensor holding the last gesture label ("like" /
  "palm" / ...) — same pattern as the recognised face / plate sensors. Gesture
  never latches from live tracks (it is momentary by nature).

- **Options flow** (Settings → Integrations → Yunkan → Configure): two new
  toggles for how event images are rendered, applied to all latest-event /
  per-category image entities and the snapshot proxy view.
  - **Draw detection boxes** (default on) — drawn server-side, same rendering
    as the event center.
  - **Crop around the detected object** (default off) — square crop centred on
    the detection with context margin, ideal for notification previews.
    Mirrors Frigate's `bounding_box` / `crop` snapshot options.
- The snapshot proxy view (`/api/yunkan/{entry_id}/event_snapshot`) accepts
  `crop=1` alongside the existing `event_id` / `w` parameters.

Note: bounding boxes on image entities require Yunkan server >= 0.9.32 — older
servers returned the plain thumbnail when a width cap was requested together
with box drawing (server-side ordering bug, fixed in 0.9.32). Crop also needs
>= 0.9.32; on older servers the parameter is ignored and the full frame is
served, nothing breaks.

## 0.3.0

Full parity pass against the Frigate integration.

- **Generic motion** binary sensor per camera (on while anything is tracked or a
  detection event fires).
- **Object-count** sensors per camera (person / vehicle / animal / package),
  live from the tracks stream.
- **Recognised face** and **recognised plate** sensors per camera.
- **Latest snapshot per category** image entities (person, vehicle, animal,
  package, face, fall, cry) alongside the "latest event" one.
- **Detection feature switches** per camera — object, audio, face, plate, pose,
  gesture, package — backed by `detection_overrides` — plus a **PTZ
  auto-tracking** switch (person/vehicle/pet together).
- **PTZ presets**: the `yunkan.ptz` service now takes a `preset` (name or token)
  in addition to `direction`.
- **Timelapse export**: `yunkan.export` gains a `playback_factor` (realtime or
  25x timelapse).
- Full 5-language translations for every new entity/field.

Note: Frigate's motion/snapshots/improve_contrast switches have no Yunkan backend
equivalent; the richer per-feature detection switches above replace them.

## 0.2.0

Feature additions (parity with common Frigate-integration capabilities) and a
deep review pass.

- **Device triggers** per camera ("person detected", "vehicle detected", …) for
  building automations from the UI, plus a notification blueprint (import by URL).
- **Live occupancy**: detection sensors now stay on while the object is present
  (driven by the per-camera live-tracks stream), not just a momentary pulse.
- **Recording switch** per camera (continuous/disabled).
- **Birdseye** overview camera when the server has it enabled.
- **Snapshot gallery** in the media browser.
- **`yunkan.export`** service to export a recording clip.
- Richer occupancy/event attributes carry the recognised name and licence plate.

Review fixes:

- Device triggers wrap the action in a `HassJob` (they previously raised at fire
  time and never ran).
- live-tracks stream authenticates with an sse-ticket (was returning 401/422).
- Background SSE/tracks loops use `async_create_background_task` and propagate
  cancellation, so they shut down cleanly (no "task could not be canceled").
- Live-tracks clients are reconciled when the camera set changes (no leaked
  task for a removed camera, occupancy for an added one).
- Bounded, lock-coalesced 401 re-auth in the snapshot paths (no recursion storm).
- WebRTC grant is warmed on add so the first session carries the server ICE
  servers; `verify_ssl` now defaults to on; proxy views verify the entry domain
  and the event-snapshot path; diagnostics redaction gained suffix patterns.
- Full 5-language translations for all new entities/services/triggers.

## 0.1.1

Real-world fixes from a live run against Home Assistant 2026.7 and a live server.

- Compatibility with newer cores: import `RTCIceServer` from `webrtc_models` and
  implement the WebRTC client configuration as the synchronous
  `_async_get_webrtc_client_configuration` hook (fixes live view failing with a
  "coroutine was never awaited" error).
- Fix the event stream returning 401 behind a reverse proxy by sending the bearer
  token on the SSE request (an aiohttp client, unlike a browser, can set headers).
- Only expose enabled, non-archived cameras, and prune devices for cameras that
  are no longer present.
- Register the server (hub) device so per-camera devices have a valid `via_device`.
- Pre-import platform modules off the event loop to avoid a blocking-import warning.
- Richer event attributes: recognised face name, licence plate (+ region/color),
  match similarity, detected objects, zone and VLM summary.
- Map `package_arrival` / `package_removal` to the package sensor.

## 0.1.0

Initial release. A thin Home Assistant client for a self-hosted Yunkan server.

- Config flow with login and re-authentication (single server).
- Camera entities: native WebRTC (WHEP) with HLS fallback and JPEG snapshots.
- Real-time detection binary sensors (person, vehicle, animal, package, face,
  fall, baby-cry) plus an online connectivity sensor, driven by the event
  stream — no MQTT broker required.
- Latest-event image and last-event timestamp sensor per camera.
- AI detection switch per camera (Pro).
- Media browser for recordings-by-day and recent events, proxied through Home
  Assistant authentication.
- Services: `yunkan.ptz`, `yunkan.tts_broadcast` (Pro) and `yunkan.snapshot`.
- Informational server update entity.
- Repair issue when a Pro-only action is used on a free-tier server.
- Translations: English, Simplified Chinese, Traditional Chinese, Japanese and
  French.
