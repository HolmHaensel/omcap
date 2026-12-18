// Fixed output format and the E-M1 Capture address the extension reads from.
let kFrameRate = 30
let kCameraName = "E-M1 Capture"
let kWidth: Int32 = 1280
let kHeight: Int32 = 720
/// The live frame endpoint of omcap (server.py `/live.jpg`): returns the next frame after `seq`, waits up to 3 s.
let kLiveURL = "http://127.0.0.1:8765/live.jpg"
/// After this many seconds without a new frame the camera shows the "no live view" card.
let kStaleAfter = 3.0
