import Foundation
import Vision
import ScreenCaptureKit
import AppKit
import ApplicationServices
import CoreGraphics

// ── OCR ──────────────────────────────────────────────────────────────────────

func runOCR(on cgImage: CGImage) -> [String] {
    let request = VNRecognizeTextRequest()
    request.recognitionLevel = .accurate
    request.recognitionLanguages = ["zh-Hans", "zh-Hant", "en-US"]
    request.usesLanguageCorrection = true

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
    } catch {
        FileHandle.standardError.write("OCR failed: \(error)\n".data(using: .utf8)!)
        return []
    }

    var lines: [String] = []
    if let results = request.results {
        for observation in results {
            if let text = observation.topCandidates(1).first?.string {
                lines.append(text)
            }
        }
    }
    return lines
}

// ── 工具函数 ─────────────────────────────────────────────────────────────────

func escapeJSON(_ s: String) -> String {
    return s.replacingOccurrences(of: "\\", with: "\\\\")
            .replacingOccurrences(of: "\"", with: "\\\"")
            .replacingOccurrences(of: "\n", with: "\\n")
            .replacingOccurrences(of: "\t", with: "\\t")
}

let skipApps: Set<String> = [
    "Dock", "Window Server", "WindowManager", "Control Center",
    "Notification Center", "SystemUIServer", "Spotlight",
    "AnySign", "universalAccessAuthWarn"
]

/// 用 Accessibility API 获取前台应用的焦点窗口标题（对 tab 类应用准确）
func focusedWindowTitle(pid: pid_t) -> String? {
    let axApp = AXUIElementCreateApplication(pid)
    var focusedWindow: AnyObject?
    let result = AXUIElementCopyAttributeValue(axApp, kAXFocusedWindowAttribute as CFString, &focusedWindow)
    guard result == .success, let window = focusedWindow else { return nil }
    var titleValue: AnyObject?
    AXUIElementCopyAttributeValue(window as! AXUIElement, kAXTitleAttribute as CFString, &titleValue)
    return titleValue as? String
}

/// 保存 CGImage 为 PNG 文件
func saveImage(_ image: CGImage, to path: String) {
    let url = URL(fileURLWithPath: path)
    guard let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.png" as CFString, 1, nil) else {
        FileHandle.standardError.write("Cannot create image destination: \(path)\n".data(using: .utf8)!)
        return
    }
    CGImageDestinationAddImage(dest, image, nil)
    if !CGImageDestinationFinalize(dest) {
        FileHandle.standardError.write("Failed to save image: \(path)\n".data(using: .utf8)!)
    }
}

// ── 参数解析 ─────────────────────────────────────────────────────────────────

var imageFilePath: String? = nil
var saveScreenshotPath: String? = nil

do {
    var i = 1
    while i < CommandLine.arguments.count {
        let arg = CommandLine.arguments[i]
        if arg == "--save" && i + 1 < CommandLine.arguments.count {
            saveScreenshotPath = CommandLine.arguments[i + 1]
            i += 2
        } else {
            imageFilePath = arg
            i += 1
        }
    }
}

// ── 主逻辑 ───────────────────────────────────────────────────────────────────

if let imagePath = imageFilePath {
    // 对已有图片做 OCR
    let url = URL(fileURLWithPath: imagePath)
    guard let imageSource = CGImageSourceCreateWithURL(url as CFURL, nil),
          let cgImage = CGImageSourceCreateImageAtIndex(imageSource, 0, nil) else {
        FileHandle.standardError.write("Cannot load image: \(imagePath)\n".data(using: .utf8)!)
        exit(1)
    }
    for line in runOCR(on: cgImage) { print(line) }
} else {
    let semaphore = DispatchSemaphore(value: 0)
    var captureError: Error?

    struct WindowResult {
        let app: String
        let title: String
        let lines: [String]
    }
    var results: [WindowResult] = []

    Task {
        do {
            // ── 1. 用 CGWindowList 获取真正的 Z-order（前→后）──────────────
            // 这是 macOS 上唯一可靠的窗口 Z-order 来源
            guard let windowInfoList = CGWindowListCopyWindowInfo(
                [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
            ) as? [[String: Any]] else {
                FileHandle.standardError.write("CGWindowListCopyWindowInfo failed\n".data(using: .utf8)!)
                semaphore.signal()
                return
            }

            // 找 Z-order 最顶层的非系统窗口
            var targetPID: pid_t = 0
            var targetWindowID: CGWindowID = 0
            var targetAppName = ""

            for winInfo in windowInfoList {
                guard let pid = winInfo[kCGWindowOwnerPID as String] as? pid_t,
                      let ownerName = winInfo[kCGWindowOwnerName as String] as? String,
                      let windowID = winInfo[kCGWindowNumber as String] as? CGWindowID,
                      let layer = winInfo[kCGWindowLayer as String] as? Int else {
                    continue
                }

                // 只看 layer 0（正常应用窗口）
                if layer != 0 { continue }

                // 跳过系统应用
                if skipApps.contains(ownerName) { continue }

                // 跳过太小的窗口
                var bounds = CGRect.zero
                if let boundsDict = winInfo[kCGWindowBounds as String] as? [String: Any],
                   let x = boundsDict["X"] as? CGFloat,
                   let y = boundsDict["Y"] as? CGFloat,
                   let w = boundsDict["Width"] as? CGFloat,
                   let h = boundsDict["Height"] as? CGFloat {
                    bounds = CGRect(x: x, y: y, width: w, height: h)
                }
                if bounds.width * bounds.height < 40000 { continue }

                targetPID = pid
                targetWindowID = windowID
                targetAppName = ownerName
                break  // Z-order 第一个有效窗口就是用户正在看的
            }

            if targetPID == 0 {
                FileHandle.standardError.write("No suitable window found in Z-order\n".data(using: .utf8)!)
                semaphore.signal()
                return
            }

            FileHandle.standardError.write("Target: \(targetAppName) (PID:\(targetPID), WinID:\(targetWindowID))\n".data(using: .utf8)!)

            // ── 2. 在 SCShareableContent 中找到对应的 SCWindow ───────────
            let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)

            // 优先按 windowID 精确匹配，fallback 按 PID + 面积匹配
            let scWindow: SCWindow? = content.windows.first(where: {
                $0.windowID == targetWindowID
            }) ?? content.windows.first(where: {
                guard let pid = $0.owningApplication?.processID else { return false }
                return pid == targetPID && $0.frame.width * $0.frame.height >= 40000
            })

            guard let window = scWindow else {
                FileHandle.standardError.write("No SCWindow matched for \(targetAppName) (WinID:\(targetWindowID))\n".data(using: .utf8)!)
                semaphore.signal()
                return
            }

            // ── 3. 直接截取该窗口（不需要全屏截图+裁剪）─────────────────
            let filter = SCContentFilter(desktopIndependentWindow: window)
            let config = SCStreamConfiguration()

            // 根据窗口所在屏幕的实际缩放比例设置截图分辨率
            // 注意：window.frame 是 CG 坐标系（左上角原点），NSScreen.frame 是 NS 坐标系（左下角原点）
            let scaleFactor: CGFloat = {
                let windowCenter = CGPoint(
                    x: window.frame.midX,
                    y: window.frame.midY
                )
                let mainScreenHeight = NSScreen.screens.first?.frame.height ?? 0
                for screen in NSScreen.screens {
                    // NSScreen → CG 坐标转换
                    let cgY = mainScreenHeight - screen.frame.origin.y - screen.frame.height
                    let cgFrame = CGRect(
                        x: screen.frame.origin.x,
                        y: cgY,
                        width: screen.frame.width,
                        height: screen.frame.height
                    )
                    if cgFrame.contains(windowCenter) {
                        return screen.backingScaleFactor
                    }
                }
                return NSScreen.main?.backingScaleFactor ?? 2.0
            }()

            config.width = Int(window.frame.width * scaleFactor)
            config.height = Int(window.frame.height * scaleFactor)
            config.capturesAudio = false
            config.showsCursor = false

            let image = try await SCScreenshotManager.captureImage(
                contentFilter: filter, configuration: config
            )

            // ── 4. 保存截图（如果指定了路径）──────────────────────────────
            if let savePath = saveScreenshotPath {
                saveImage(image, to: savePath)
            }

            // ── 5. OCR ──────────────────────────────────────────────────
            let ocrLines = runOCR(on: image)
            if !ocrLines.isEmpty {
                let title = focusedWindowTitle(pid: targetPID) ?? window.title ?? ""
                results.append(WindowResult(app: targetAppName, title: title, lines: ocrLines))
            }
        } catch {
            captureError = error
        }
        semaphore.signal()
    }

    semaphore.wait()

    if let error = captureError {
        FileHandle.standardError.write("Screenshot failed: \(error.localizedDescription)\nGrant screen recording permission in System Settings > Privacy & Security > Screen Recording.\n".data(using: .utf8)!)
        exit(2)
    }

    if results.isEmpty {
        FileHandle.standardError.write("No window captured.\n".data(using: .utf8)!)
        exit(2)
    }

    for (index, result) in results.enumerated() {
        if index > 0 {
            print("__DISPLAY_SEP__")
        }
        let app = escapeJSON(result.app)
        let title = escapeJSON(result.title)
        print("__WIN_META__{\"app\":\"\(app)\",\"title\":\"\(title)\"}")
        for line in result.lines {
            print(line)
        }
    }
}
