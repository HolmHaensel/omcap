// Small host app: installs (activates) or removes the camera extension. It must run from /Applications.
// After activation it can be closed; the camera keeps working and reads E-M1 Capture by itself.
import SwiftUI
import SystemExtensions

private let extensionID = "de.holmhaensel.omcap.webcam.extension"

@main
struct WebcamApp: App {
    @StateObject private var model = ExtensionModel()

    var body: some Scene {
        WindowGroup("E-M1 Webcam") {
            VStack(alignment: .leading, spacing: 12) {
                Text("E-M1 Capture as a camera").font(.headline)
                Text("Adds the camera \"E-M1 Capture\" for Zoom, Teams, FaceTime, browsers and OBS. "
                    + "It shows the live view of a running E-M1 Capture (port 8765).")
                    .fixedSize(horizontal: false, vertical: true)
                HStack {
                    Button("Install camera") { model.submit(activate: true) }
                    Button("Remove camera") { model.submit(activate: false) }
                }
                Text(model.status).font(.callout).foregroundColor(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(20)
            .frame(width: 420)
        }
        .windowResizability(.contentSize)
    }
}

final class ExtensionModel: NSObject, ObservableObject, OSSystemExtensionRequestDelegate {
    @Published var status = "Not changed yet."
    private var activating = true

    func submit(activate: Bool) {
        activating = activate
        let req = activate
            ? OSSystemExtensionRequest.activationRequest(forExtensionWithIdentifier: extensionID, queue: .main)
            : OSSystemExtensionRequest.deactivationRequest(forExtensionWithIdentifier: extensionID, queue: .main)
        req.delegate = self
        OSSystemExtensionManager.shared.submitRequest(req)
        status = activate ? "Installing…" : "Removing…"
    }

    func request(_ request: OSSystemExtensionRequest,
                 actionForReplacingExtension existing: OSSystemExtensionProperties,
                 withExtension ext: OSSystemExtensionProperties) -> OSSystemExtensionRequest.ReplacementAction {
        .replace  // a new build replaces the installed one
    }

    func requestNeedsUserApproval(_ request: OSSystemExtensionRequest) {
        status = "Allow it in System Settings → General → Login Items & Extensions → Camera Extensions, "
            + "then press Install again if the camera does not show up."
    }

    func request(_ request: OSSystemExtensionRequest, didFinishWithResult result: OSSystemExtensionRequest.Result) {
        switch (activating, result) {
        case (true, .completed): status = "Installed. Pick \"E-M1 Capture\" as camera in the other app."
        case (false, .completed): status = "Removed."
        case (_, .willCompleteAfterReboot): status = "Done after a restart of the Mac."
        default: status = "Result: \(result.rawValue)"
        }
    }

    func request(_ request: OSSystemExtensionRequest, didFailWithError error: Error) {
        let e = error as NSError
        var hint = ""
        if e.domain == OSSystemExtensionErrorDomain, e.code == OSSystemExtensionError.unsupportedParentBundleLocation.rawValue {
            hint = " Move \"E-M1 Webcam.app\" to /Applications and open it from there."
        }
        status = "Failed: \(e.localizedDescription) (code \(e.code)).\(hint)"
    }
}
