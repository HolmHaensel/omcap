// Entry point of the camera extension: start the CoreMediaIO service and keep it running.
import CoreMediaIO
import Foundation

let providerSource = WebcamProviderSource(clientQueue: nil)
CMIOExtensionProvider.startService(provider: providerSource.provider)
CFRunLoopRun()
