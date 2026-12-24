import Cocoa
import Foundation

struct OverviewSummary: Decodable {
    let total_hosts: Int
    let online_hosts: Int
    let leased_hosts: Int
    let quiet_hosts: Int
    let total_gpus: Int
    let busy_gpus: Int
    let active_watchers: Int
    let unacked_alerts: Int
}

struct LeaseBrief: Decodable {
    let id: String
    let host: String
    let project: String
    let mode: String
    let gpu_indices: [Int]
}

struct HostCfgBrief: Decodable {
    let name: String
    let probe_mode: String
}

struct HostItemBrief: Decodable {
    let config: HostCfgBrief
    let leases: [LeaseBrief]
}

struct AlertBrief: Decodable {
    let id: String
    let host: String
    let severity: String
    let title: String
}

struct OverviewPayload: Decodable {
    let summary: OverviewSummary
    let hosts: [HostItemBrief]
    let unacked_alerts: [AlertBrief]
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var statusItem: NSStatusItem!
    private var timer: Timer?
    private let baseURL: String
    private var latest: OverviewPayload?
    private var daemonOnline = false

    override init() {
        let port = ProcessInfo.processInfo.environment["LABFLEET_PORT"] ?? "8787"
        self.baseURL = "http://127.0.0.1:\(port)"
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        updateStatusButton()
        rebuildMenu()
        fetchOverview()
        timer = Timer.scheduledTimer(withTimeInterval: 15.0, repeats: true) { [weak self] _ in
            self?.fetchOverview()
        }
    }

    private func updateStatusButton() {
        guard let button = statusItem.button else { return }
        if !daemonOnline {
            button.title = "○ LabFleet"
            button.toolTip = "LabFleet daemon offline"
            return
        }
        guard let s = latest?.summary else {
            button.title = "● LabFleet"
            return
        }
        let alertPart = s.unacked_alerts > 0 ? " ⚠\(s.unacked_alerts)" : ""
        let prefix = s.unacked_alerts > 0 ? "●" : "●"
        button.title = "\(prefix) \(s.online_hosts)/\(s.total_hosts)\(alertPart)"
        button.toolTip = "LabFleet · \(s.online_hosts)/\(s.total_hosts) online · \(s.leased_hosts) leased · \(s.unacked_alerts) alerts"
    }

    private func rebuildMenu() {
        let menu = NSMenu()

        let openItem = NSMenuItem(title: "打开 LabFleet 看板 (\(baseURL))", action: #selector(openDashboard), keyEquivalent: "o")
        openItem.target = self
        menu.addItem(openItem)

        let refreshItem = NSMenuItem(title: "立即刷新采集", action: #selector(triggerRefresh), keyEquivalent: "r")
        refreshItem.target = self
        menu.addItem(refreshItem)

        menu.addItem(NSMenuItem.separator())

        if daemonOnline, let payload = latest {
            let s = payload.summary
            let statsHeader = NSMenuItem(
                title: "在线 \(s.online_hosts)/\(s.total_hosts) · 占坑 \(s.leased_hosts) · GPU \(s.busy_gpus)/\(s.total_gpus)",
                action: nil,
                keyEquivalent: ""
            )
            statsHeader.isEnabled = false
            menu.addItem(statsHeader)

            // Active leases submenu / list
            let activeLeases = payload.hosts.flatMap { $0.leases }
            if !activeLeases.isEmpty {
                menu.addItem(NSMenuItem.separator())
                let leaseTitle = NSMenuItem(title: "当前占坑（点击复制 SSH 命令）", action: nil, keyEquivalent: "")
                leaseTitle.isEnabled = false
                menu.addItem(leaseTitle)
                for l in activeLeases.prefix(8) {
                    let scope = l.gpu_indices.isEmpty ? "HOST" : "GPU \(l.gpu_indices.map(String.init).joined(separator: ","))"
                    let tag = l.mode == "nvme_quiet" ? "QUIET" : l.mode.uppercased()
                    let item = NSMenuItem(
                        title: "  \(l.host) · \(l.project) (\(scope)·\(tag))",
                        action: #selector(copySSHCommand(_:)),
                        keyEquivalent: ""
                    )
                    item.representedObject = "ssh \(l.host)"
                    item.target = self
                    menu.addItem(item)
                }
            }

            // Unacked alerts
            if !payload.unacked_alerts.isEmpty {
                menu.addItem(NSMenuItem.separator())
                let alertHeader = NSMenuItem(title: "未读告警 (\(payload.unacked_alerts.count))", action: nil, keyEquivalent: "")
                alertHeader.isEnabled = false
                menu.addItem(alertHeader)
                for a in payload.unacked_alerts.prefix(5) {
                    let prefix = a.severity == "critical" ? "🔴" : "🟡"
                    let item = NSMenuItem(title: "  \(prefix) \(a.title)", action: #selector(openDashboard), keyEquivalent: "")
                    item.target = self
                    menu.addItem(item)
                }
                let ackItem = NSMenuItem(title: "全部告警标为已读", action: #selector(ackAllAlerts), keyEquivalent: "")
                ackItem.target = self
                menu.addItem(ackItem)
            }
        } else {
            let offItem = NSMenuItem(title: "后台服务未运行（CLI 占坑锁仍可用）", action: nil, keyEquivalent: "")
            offItem.isEnabled = false
            menu.addItem(offItem)
        }

        menu.addItem(NSMenuItem.separator())

        let startItem = NSMenuItem(title: daemonOnline ? "重启后台服务 (launchd)" : "启动后台服务 (launchd)", action: #selector(startDaemon), keyEquivalent: "")
        startItem.target = self
        menu.addItem(startItem)

        if daemonOnline {
            let stopItem = NSMenuItem(title: "停止后台服务", action: #selector(stopDaemon), keyEquivalent: "")
            stopItem.target = self
            menu.addItem(stopItem)
        }

        menu.addItem(NSMenuItem.separator())
        let quitItem = NSMenuItem(title: "退出菜单栏图标", action: #selector(quitApp), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
    }

    private func fetchOverview() {
        guard let url = URL(string: "\(baseURL)/api/overview") else { return }
        var req = URLRequest(url: url)
        req.timeoutInterval = 3.0
        URLSession.shared.dataTask(with: req) { [weak self] data, resp, err in
            DispatchQueue.main.async {
                guard let self = self else { return }
                if err != nil || (resp as? HTTPURLResponse)?.statusCode != 200 || data == nil {
                    self.daemonOnline = false
                    self.latest = nil
                } else if let decoded = try? JSONDecoder().decode(OverviewPayload.self, from: data!) {
                    self.daemonOnline = true
                    self.latest = decoded
                }
                self.updateStatusButton()
                self.rebuildMenu()
            }
        }.resume()
    }

    @objc private func openDashboard() {
        if let url = URL(string: baseURL) {
            NSWorkspace.shared.open(url)
        }
    }

    @objc private func copySSHCommand(_ sender: NSMenuItem) {
        if let cmd = sender.representedObject as? String {
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(cmd, forType: .string)
        }
    }

    @objc private func triggerRefresh() {
        guard let url = URL(string: "\(baseURL)/api/refresh") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 20.0
        URLSession.shared.dataTask(with: req) { [weak self] _, _, _ in
            DispatchQueue.main.async {
                self?.fetchOverview()
            }
        }.resume()
    }

    @objc private func ackAllAlerts() {
        guard let url = URL(string: "\(baseURL)/api/alerts/ack") else { return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        URLSession.shared.dataTask(with: req) { [weak self] _, _, _ in
            DispatchQueue.main.async {
                self?.fetchOverview()
            }
        }.resume()
    }

    private func runLaunchctl(_ args: [String]) {
        let task = Process()
        task.launchPath = "/bin/launchctl"
        task.arguments = args
        try? task.run()
        task.waitUntilExit()
    }

    @objc private func startDaemon() {
        let plist = (NSHomeDirectory() as NSString).appendingPathComponent("Library/LaunchAgents/com.labfleet.daemon.plist")
        runLaunchctl(["unload", plist])
        runLaunchctl(["load", "-w", plist])
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.8) { [weak self] in
            self?.fetchOverview()
        }
    }

    @objc private func stopDaemon() {
        let plist = (NSHomeDirectory() as NSString).appendingPathComponent("Library/LaunchAgents/com.labfleet.daemon.plist")
        runLaunchctl(["unload", plist])
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in
            self?.fetchOverview()
        }
    }

    @objc private func quitApp() {
        NSApplication.shared.terminate(nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
