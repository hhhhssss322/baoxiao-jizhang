// 用法：swift tools/ocr.swift 图片1.png [图片2.png ...]
// 和 iPhone 快捷指令“从图像中提取文本”一样调用系统 Vision 识别，按从上到下输出每一行
import Foundation
import Vision
import AppKit

for path in CommandLine.arguments.dropFirst() {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        print("无法打开 \(path)"); continue
    }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["zh-Hans", "en-US"]
    req.usesLanguageCorrection = true
    try? VNImageRequestHandler(cgImage: cg).perform([req])
    let lines = (req.results ?? []).compactMap { $0.topCandidates(1).first?.string }
    print("===== \(path)")
    print(lines.joined(separator: "\n"))
}
