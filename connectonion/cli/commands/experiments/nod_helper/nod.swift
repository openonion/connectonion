// ConnectOnion Nod: the small Mac app behind `co nod`.
//
// Apple gives AirPods head movement only to an app whose Info.plist says why it wants it, and ends any other program
// that asks. So `co nod` opens this app, which passes the movement on over a Unix socket as lines of JSON and quits
// when `co nod` hangs up. It decides nothing: telling a nod from a shake is in nod_gesture.py.
//
//   nod <socket path> listen    start reading; macOS asks the person first if it never has
//   nod <socket path> look      say what macOS allows, and read only if that is already allowed

import AppKit
import CoreMotion
import Network

final class Nod: NSObject, NSApplicationDelegate, CMHeadphoneMotionManagerDelegate {
    private let manager = CMHeadphoneMotionManager()
    private let link: NWConnection
    private let mayAsk: Bool

    init(socket: String, mayAsk: Bool) {
        link = NWConnection(to: .unix(path: socket), using: .tcp)
        self.mayAsk = mayAsk
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        link.stateUpdateHandler = { [weak self] state in
            switch state {
            case .ready: self?.begin()
            case .waiting, .failed, .cancelled: exit(1)  // nobody is listening for the answer
            default: break
            }
        }
        // co nod never writes, so the end of its side means that it has its answer or is gone.
        link.receive(minimumIncompleteLength: 1, maximumLength: 1) { _, _, _, _ in exit(0) }
        link.start(queue: .main)
    }

    private func begin() {
        let access = CMHeadphoneMotionManager.authorizationStatus()
        say(["event": "hello", "available": manager.isDeviceMotionAvailable, "access": word(access)])
        guard manager.isDeviceMotionAvailable, mayAsk || access == .authorized else { return }
        manager.delegate = self
        manager.startDeviceMotionUpdates(to: .main) { [weak self] motion, error in
            guard let self else { return }
            if let motion {
                self.say(["event": "motion", "t": motion.timestamp,
                          "pitch": motion.attitude.pitch, "yaw": motion.attitude.yaw])
            } else if let error {
                self.say(["event": "failed", "reason": error.localizedDescription,
                          "access": self.word(CMHeadphoneMotionManager.authorizationStatus())])
            }
        }
    }

    func headphoneMotionManagerDidConnect(_ manager: CMHeadphoneMotionManager) { say(["event": "connected"]) }

    func headphoneMotionManagerDidDisconnect(_ manager: CMHeadphoneMotionManager) { say(["event": "disconnected"]) }

    private func word(_ access: CMAuthorizationStatus) -> String {
        switch access {
        case .authorized: return "allowed"
        case .denied: return "denied"
        case .restricted: return "restricted"
        case .notDetermined: return "undecided"
        @unknown default: return "unknown"
        }
    }

    private func say(_ words: [String: Any]) {
        guard var line = try? JSONSerialization.data(withJSONObject: words) else { return }
        line.append(0x0A)
        link.send(content: line, completion: .contentProcessed { _ in })
    }
}

let arguments = CommandLine.arguments
guard arguments.count == 3, ["listen", "look"].contains(arguments[2]) else {
    FileHandle.standardError.write(Data("This app is opened by `co nod`. Try: co nod --help\n".utf8))
    exit(64)
}
let nod = Nod(socket: arguments[1], mayAsk: arguments[2] == "listen")
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
app.delegate = nod
app.run()
