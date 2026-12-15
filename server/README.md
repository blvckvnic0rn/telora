# Modified scrcpy server

`scrcpy-server` is the part of [scrcpy](https://github.com/Genymobile/scrcpy) 5.1 that runs on the Streamer, modified by
Telora. Telora selects it through `SCRCPY_SERVER_PATH`; `vendor\scrcpy` stays the official release. scrcpy is under the
Apache License 2.0, see `LICENSE-scrcpy`.

## Why

On the Google TV Streamer (MediaTek MT8696) the encoder converts every RGB frame to YUV on the CPU, in a thread named
`encoder.preproc`. That takes about 140 ms per 1080p frame, whatever the encoder, codec or bit rate. `YuvFeeder.java`
converts on the GPU and gives the encoder YUV buffers instead. If it fails, the original path is used.

Frames per second with the home screen scrolling, while the TV itself draws 60:

| | scrcpy 5.1 | Modified | Capture to encoded |
|---|---|---|---|
| 1280x720 | 11 | 58 | about 40 ms |
| 1920x1080 | 7 | 43 | about 70 ms |

Tried without benefit: H.265, other bit rates, the software encoder, scrcpy's own OpenGL filter, `low-latency`.
`operating-rate` made it worse. A deeper queue (`MAX_IN_FLIGHT = 5`) reaches 49 fps at 1080p but adds 20 ms of delay.

## Rebuild

Two more entry points live in the same file: `TeloraApps.java` prints the apps of the TV home screen with their pictures,
`TeloraText.java` writes text on the TV (through the clipboard in a text field, otherwise one key at a time).

Only after changing the `.java` files or `scrcpy-5.1.patch`: `.\scripts\build_server.ps1` (git, a JDK and the Android SDK).
When updating scrcpy, change the version here, in both scripts and in the patch: client and server versions must match.
