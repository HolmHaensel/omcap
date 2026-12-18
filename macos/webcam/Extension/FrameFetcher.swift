// Pulls JPEG frames from the running E-M1 Capture app over loopback HTTP.
// Uses /live.jpg?seq=N (long poll) instead of /live.mjpg: no multipart parsing, and the
// X-Rotate header tells us when the camera is held in portrait (REQ-F32).
import CoreGraphics
import Foundation
import ImageIO

final class FrameFetcher {
    struct Frame {
        let image: CGImage
        let rotate: Int  // degrees: 0, 90 or -90
        let at: Date
    }

    private let lock = NSLock()
    private var latest: Frame?
    private var seq = 0
    private var running = false
    private let session: URLSession = {
        let c = URLSessionConfiguration.ephemeral
        c.timeoutIntervalForRequest = 6  // the server waits up to 3 s for a new frame
        c.requestCachePolicy = .reloadIgnoringLocalCacheData
        c.httpMaximumConnectionsPerHost = 1
        return URLSession(configuration: c)
    }()

    var frame: Frame? {
        lock.lock(); defer { lock.unlock() }
        return latest
    }

    func start() {
        lock.lock(); defer { lock.unlock() }
        guard !running else { return }
        running = true
        next()
    }

    func stop() {
        lock.lock(); defer { lock.unlock() }
        running = false
        latest = nil
    }

    private func next(after delay: TimeInterval = 0) {
        let go = { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let run = self.running, s = self.seq
            self.lock.unlock()
            guard run, let url = URL(string: "\(kLiveURL)?seq=\(s)") else { return }
            self.session.dataTask(with: url) { [weak self] data, response, _ in
                self?.handle(data, response as? HTTPURLResponse)
            }.resume()
        }
        if delay > 0 {
            DispatchQueue.global(qos: .userInteractive).asyncAfter(deadline: .now() + delay, execute: go)
        } else {
            go()
        }
    }

    private func handle(_ data: Data?, _ response: HTTPURLResponse?) {
        guard let response else { return next(after: 1) }  // app not running: try again every second
        guard response.statusCode == 200, let data else {
            // 204: no new frame within 3 s; 409: no camera connected
            return next(after: response.statusCode == 204 ? 0 : 1)
        }
        if let src = CGImageSourceCreateWithData(data as CFData, nil),
           let img = CGImageSourceCreateImageAtIndex(src, 0, nil) {
            let rot = Int(response.value(forHTTPHeaderField: "X-Rotate") ?? "") ?? 0
            let newSeq = Int(response.value(forHTTPHeaderField: "X-Seq") ?? "") ?? 0
            lock.lock()
            latest = Frame(image: img, rotate: rot, at: Date())
            seq = newSeq
            lock.unlock()
        }
        next()
    }
}
