# Speed

All measured times. Highlights: [README](../README.md#speed).

Measured with the E-M1 Mark I (firmware 4.6), a Mac and about 2950 pictures on the card, 2026-11-12 to 2026-11-15.

| | Wi-Fi | USB (own USB layer, macOS) |
|---|---|---|
| Connect | about 1 s (card list follows in the background) | about 5 s; the card index follows in the background in short steps (before 2026-12-16 the connect waited for it: about 45 s the very first time, reported to take minutes with a full card, 2026-12-13) |
| Live view 640×480 | 30 fps | 30 fps |
| Live view 800×600 (Wi-Fi default) | about 21 fps | 30 fps |
| Live view 1024×768 (USB default) | about 12 fps | 30 fps |
| Live view 1280×960 | about 8 fps | 15 fps |
| Focus by tap | about 0.4 s | 0.4–0.6 s |
| Take picture | 1.2–1.5 s | about 4.5 s, new files in the list at once |
| Connect without a card | – (Wi-Fi needs a card) | up to 3 s longer, also after each session rebuild (the app checks for a card that is still waking up; 2026-11-22) |
| Shot without a card | – | 2.7 s, straight to the computer (2026-11-22) |
| Shot with card, copy to computer | – | 11.7 s (ORF + JPG, 2026-11-22) |

- **A card in the camera and the maker's OM Capture:** OM Capture took about 3 to 4 minutes until it could be used,
  with only 30 pictures (RAW+JPG) on the card, on both E-M1 bodies tested. E-M1 Capture read the same card in
  under 2 s on both. OM Capture spends that time waiting for answers that do not come, not reading files; with a
  freshly formatted card it connects in seconds (2026-12-16).
- 30 fps is the camera's own live view rate; at 1280×960 it sends half of that.
- Of the 5 s for a USB connect, about 4.7 s is the camera itself switching to computer control.
- With the libgphoto2 fallback USB is slower: 14–21 fps at 1024×768, focus 1.3–1.5 s, connect about 9 s
  (card index 51–72 s in the background).
