# Security policy

## Supported versions

Only the latest release receives fixes.

## Reporting a vulnerability

Please **do not open a public issue**. Report it privately through
[GitHub private vulnerability reporting](https://github.com/Ibra47x/streamsight/security/advisories/new).
You will get an acknowledgement within 7 days and a fix or mitigation plan as soon as the issue is confirmed.

## Things to know

- The web UI and API have **no authentication**. By default StreamSight listens only on `127.0.0.1`. The `--network`
  mode exposes the monitor, the controls and the audio to everyone on the local network, so use it only on trusted
  production networks.
- Receive (listen) modes open the chosen port (RTMP 1935, SRT 9000 and so on) to the local network. The installer's
  optional firewall rule applies to private and domain networks only.
- The installer downloads components over HTTPS and verifies each one against a pinned SHA-256 before installing it.
