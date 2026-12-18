// CoreMediaIO camera: one source stream that apps (Zoom, FaceTime, browsers, OBS) read.
// Frames come from FrameFetcher; a 30 fps timer draws the newest frame letterboxed into
// 1280x720 BGRA (portrait frames turned upright and pillarboxed) or a "no live view" card.
// Structure after ldenoue/cameraextension (MIT), without its sink stream: the extension
// reads E-M1 Capture itself, so no feeder app has to run.
import AppKit
import CoreMediaIO
import Foundation
import IOKit.audio
import os.log

private let log = Logger(subsystem: "de.holmhaensel.omcap.webcam", category: "extension")

final class WebcamDeviceSource: NSObject, CMIOExtensionDeviceSource {
    private(set) var device: CMIOExtensionDevice!
    private var streamSource: WebcamStreamSource!
    private var streamingCount = 0
    private var timer: DispatchSourceTimer?
    private let timerQueue = DispatchQueue(label: "omcap.webcam.timer", qos: .userInteractive)
    private var videoDescription: CMFormatDescription!
    private var bufferPool: CVPixelBufferPool!
    private let auxAttributes: NSDictionary = [kCVPixelBufferPoolAllocationThresholdKey: 5]
    private let fetcher = FrameFetcher()

    init(localizedName: String) {
        super.init()
        let id = UUID(uuidString: "6B3C2E4A-0E1F-4C55-9B1D-0E1A2B3C4D5E")!  // stable: apps remember the camera
        device = CMIOExtensionDevice(localizedName: localizedName, deviceID: id, legacyDeviceID: id.uuidString, source: self)

        CMVideoFormatDescriptionCreate(allocator: kCFAllocatorDefault, codecType: kCVPixelFormatType_32BGRA,
                                       width: kWidth, height: kHeight, extensions: nil,
                                       formatDescriptionOut: &videoDescription)
        let attrs: NSDictionary = [
            kCVPixelBufferWidthKey: kWidth,
            kCVPixelBufferHeightKey: kHeight,
            kCVPixelBufferPixelFormatTypeKey: videoDescription.mediaSubType,
            kCVPixelBufferIOSurfacePropertiesKey: [:] as NSDictionary,
        ]
        CVPixelBufferPoolCreate(kCFAllocatorDefault, nil, attrs, &bufferPool)

        let frame = CMTime(value: 1, timescale: Int32(kFrameRate))
        let format = CMIOExtensionStreamFormat(formatDescription: videoDescription, maxFrameDuration: frame,
                                               minFrameDuration: frame, validFrameDurations: nil)
        let streamID = UUID(uuidString: "6B3C2E4A-0E1F-4C55-9B1D-0E1A2B3C4D5F")!
        streamSource = WebcamStreamSource(localizedName: "E-M1 Capture.Video", streamID: streamID,
                                          streamFormat: format, device: device)
        do {
            try device.addStream(streamSource.stream)
        } catch {
            fatalError("Failed to add stream: \(error.localizedDescription)")
        }
    }

    var availableProperties: Set<CMIOExtensionProperty> { [.deviceTransportType, .deviceModel] }

    func deviceProperties(forProperties properties: Set<CMIOExtensionProperty>) throws -> CMIOExtensionDeviceProperties {
        let p = CMIOExtensionDeviceProperties(dictionary: [:])
        if properties.contains(.deviceTransportType) { p.transportType = kIOAudioDeviceTransportTypeVirtual }
        if properties.contains(.deviceModel) { p.model = "Olympus E-M1 via E-M1 Capture" }
        return p
    }

    func setDeviceProperties(_ deviceProperties: CMIOExtensionDeviceProperties) throws {}

    func startStreaming() {
        streamingCount += 1
        guard timer == nil, bufferPool != nil else { return }
        fetcher.start()
        let t = DispatchSource.makeTimerSource(flags: .strict, queue: timerQueue)
        t.schedule(deadline: .now(), repeating: 1.0 / Double(kFrameRate), leeway: .milliseconds(2))
        t.setEventHandler { [weak self] in self?.tick() }
        t.resume()
        timer = t
    }

    func stopStreaming() {
        streamingCount = max(0, streamingCount - 1)
        guard streamingCount == 0 else { return }
        timer?.cancel()
        timer = nil
        fetcher.stop()  // no client: stop polling, the app's camera link stays untouched
    }

    private func tick() {
        var pb: CVPixelBuffer?
        let err = CVPixelBufferPoolCreatePixelBufferWithAuxAttributes(kCFAllocatorDefault, bufferPool, auxAttributes, &pb)
        guard err == kCVReturnSuccess, let pixelBuffer = pb else {
            log.error("out of pixel buffers: \(err)")
            return
        }
        draw(into: pixelBuffer)
        var timing = CMSampleTimingInfo()
        timing.presentationTimeStamp = CMClockGetTime(CMClockGetHostTimeClock())
        var sbuf: CMSampleBuffer?
        let st = CMSampleBufferCreateForImageBuffer(allocator: kCFAllocatorDefault, imageBuffer: pixelBuffer,
                                                    dataReady: true, makeDataReadyCallback: nil, refcon: nil,
                                                    formatDescription: videoDescription, sampleTiming: &timing,
                                                    sampleBufferOut: &sbuf)
        guard st == noErr, let sbuf else { return }
        streamSource.stream.send(sbuf, discontinuity: [],
                                 hostTimeInNanoseconds: UInt64(timing.presentationTimeStamp.seconds * Double(NSEC_PER_SEC)))
    }

    private func draw(into pixelBuffer: CVPixelBuffer) {
        CVPixelBufferLockBaseAddress(pixelBuffer, [])
        defer { CVPixelBufferUnlockBaseAddress(pixelBuffer, []) }
        let w = CVPixelBufferGetWidth(pixelBuffer), h = CVPixelBufferGetHeight(pixelBuffer)
        guard let ctx = CGContext(data: CVPixelBufferGetBaseAddress(pixelBuffer), width: w, height: h,
                                  bitsPerComponent: 8, bytesPerRow: CVPixelBufferGetBytesPerRow(pixelBuffer),
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGBitmapInfo.byteOrder32Little.rawValue
                                      | CGImageAlphaInfo.premultipliedFirst.rawValue) else { return }
        let out = CGRect(x: 0, y: 0, width: w, height: h)
        ctx.setFillColor(CGColor(gray: 0, alpha: 1))
        ctx.fill(out)
        if let f = fetcher.frame, Date().timeIntervalSince(f.at) < kStaleAfter {
            drawFrame(f, in: ctx, out: out)
        } else {
            drawCard(in: ctx, out: out)
        }
    }

    /// Aspect fit; a portrait camera (rotate ±90) is turned upright like the app's main view.
    private func drawFrame(_ f: FrameFetcher.Frame, in ctx: CGContext, out: CGRect) {
        let iw = CGFloat(f.image.width), ih = CGFloat(f.image.height)
        let turned = f.rotate == 90 || f.rotate == -90
        let (fw, fh) = turned ? (ih, iw) : (iw, ih)  // size after turning
        let s = min(out.width / fw, out.height / fh)
        ctx.interpolationQuality = .high
        ctx.saveGState()
        ctx.translateBy(x: out.midX, y: out.midY)
        // CoreGraphics turns counter-clockwise for positive angles; the app's value is clockwise (CSS rotate).
        ctx.rotate(by: -CGFloat(f.rotate) * .pi / 180)
        ctx.draw(f.image, in: CGRect(x: -iw * s / 2, y: -ih * s / 2, width: iw * s, height: ih * s))
        ctx.restoreGState()
    }

    private func drawCard(in ctx: CGContext, out: CGRect) {
        let g = NSGraphicsContext(cgContext: ctx, flipped: false)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = g
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let title: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 40, weight: .semibold),
            .foregroundColor: NSColor.white, .paragraphStyle: style,
        ]
        let sub: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: 24), .foregroundColor: NSColor(white: 0.7, alpha: 1), .paragraphStyle: style,
        ]
        "E-M1 Capture".draw(in: CGRect(x: 0, y: out.midY, width: out.width, height: 56), withAttributes: title)
        "No live view: start E-M1 Capture and connect the camera"
            .draw(in: CGRect(x: 0, y: out.midY - 48, width: out.width, height: 36), withAttributes: sub)
        NSGraphicsContext.restoreGraphicsState()
    }
}

final class WebcamStreamSource: NSObject, CMIOExtensionStreamSource {
    private(set) var stream: CMIOExtensionStream!
    let device: CMIOExtensionDevice
    private let streamFormat: CMIOExtensionStreamFormat

    init(localizedName: String, streamID: UUID, streamFormat: CMIOExtensionStreamFormat, device: CMIOExtensionDevice) {
        self.device = device
        self.streamFormat = streamFormat
        super.init()
        stream = CMIOExtensionStream(localizedName: localizedName, streamID: streamID, direction: .source,
                                     clockType: .hostTime, source: self)
    }

    var formats: [CMIOExtensionStreamFormat] { [streamFormat] }
    var activeFormatIndex: Int = 0
    var availableProperties: Set<CMIOExtensionProperty> { [.streamActiveFormatIndex, .streamFrameDuration] }

    func streamProperties(forProperties properties: Set<CMIOExtensionProperty>) throws -> CMIOExtensionStreamProperties {
        let p = CMIOExtensionStreamProperties(dictionary: [:])
        if properties.contains(.streamActiveFormatIndex) { p.activeFormatIndex = 0 }
        if properties.contains(.streamFrameDuration) { p.frameDuration = CMTime(value: 1, timescale: Int32(kFrameRate)) }
        return p
    }

    func setStreamProperties(_ streamProperties: CMIOExtensionStreamProperties) throws {
        if let i = streamProperties.activeFormatIndex { activeFormatIndex = i }
    }

    func authorizedToStartStream(for client: CMIOExtensionClient) -> Bool { true }

    func startStream() throws { (device.source as? WebcamDeviceSource)?.startStreaming() }

    func stopStream() throws { (device.source as? WebcamDeviceSource)?.stopStreaming() }
}

final class WebcamProviderSource: NSObject, CMIOExtensionProviderSource {
    private(set) var provider: CMIOExtensionProvider!
    private var deviceSource: WebcamDeviceSource!

    init(clientQueue: DispatchQueue?) {
        super.init()
        provider = CMIOExtensionProvider(source: self, clientQueue: clientQueue)
        deviceSource = WebcamDeviceSource(localizedName: kCameraName)
        do {
            try provider.addDevice(deviceSource.device)
        } catch {
            fatalError("Failed to add device: \(error.localizedDescription)")
        }
    }

    func connect(to client: CMIOExtensionClient) throws {}
    func disconnect(from client: CMIOExtensionClient) {}
    var availableProperties: Set<CMIOExtensionProperty> { [.providerManufacturer] }

    func providerProperties(forProperties properties: Set<CMIOExtensionProperty>) throws -> CMIOExtensionProviderProperties {
        let p = CMIOExtensionProviderProperties(dictionary: [:])
        if properties.contains(.providerManufacturer) { p.manufacturer = "E-M1 Capture" }
        return p
    }

    func setProviderProperties(_ providerProperties: CMIOExtensionProviderProperties) throws {}
}
