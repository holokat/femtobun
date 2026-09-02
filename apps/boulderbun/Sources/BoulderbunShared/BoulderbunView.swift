import SwiftUI

public struct BoulderbunView: View {
    @StateObject private var model: ScanModel
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private let paper = Color(red: 0.95, green: 0.94, blue: 0.91)
    private let surface = Color(red: 0.985, green: 0.98, blue: 0.965)
    private let ink = Color(red: 0.13, green: 0.14, blue: 0.12)
    private let inkSoft = Color(red: 0.36, green: 0.38, blue: 0.34)
    private let moss = Color(red: 0.27, green: 0.37, blue: 0.25)

    public init(engine: any SizeSummingEngine) {
        _model = StateObject(wrappedValue: ScanModel(engine: engine))
    }

    public init(engines: [any SizeSummingEngine]) {
        _model = StateObject(wrappedValue: ScanModel(engines: engines))
    }

    public var body: some View {
        ZStack {
            paper.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 0) {
                header
                content
                footer
            }
            .padding(.horizontal, 36)
            .padding(.vertical, 28)
        }
        .foregroundStyle(ink)
        .frame(minWidth: 720, minHeight: 620)
        .animation(reduceMotion ? nil : .easeOut(duration: 0.24), value: stateKey)
    }

    private var header: some View {
        HStack(alignment: .center) {
            HStack(spacing: 10) {
                Circle()
                    .fill(moss)
                    .frame(width: 18, height: 18)
                    .overlay(Circle().stroke(Color.black.opacity(0.08), lineWidth: 1))
                Text("Boulderbun")
                    .font(.system(size: 17, weight: .semibold, design: .rounded))
            }
            Spacer()
            Text(model.engineName)
                .font(.system(size: 12, weight: .medium))
                .foregroundStyle(inkSoft)
                .padding(.horizontal, 12)
                .frame(minHeight: 34)
                .background(Capsule().fill(moss.opacity(0.09)))
        }
    }

    private var content: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text("Find the files taking up space.")
                .font(.system(size: 34, weight: .bold, design: .rounded))
                .tracking(-0.7)
                .padding(.top, 46)
            Text("Choose a folder. Boulderbun reads file metadata, ranks the largest files, and leaves everything untouched.")
                .font(.system(size: 15))
                .foregroundStyle(inkSoft)
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: 590, alignment: .leading)
                .padding(.top, 10)

            Button(action: model.chooseFolder) {
                HStack(spacing: 8) {
                    if case .scanning = model.state {
                        ProgressView().controlSize(.small).tint(.white)
                    }
                    Text(buttonTitle)
                }
                .font(.system(size: 15, weight: .semibold))
                .padding(.horizontal, 18)
                .frame(minHeight: 46)
            }
            .buttonStyle(BoulderButtonStyle(color: moss))
            .disabled(isScanning)
            .padding(.top, 24)

            Group {
                switch model.state {
                case .idle:
                    idleCard
                case let .scanning(folder):
                    statusCard("Scanning \(folder)…", detail: "Reading file names and logical sizes.")
                case let .failed(message):
                    statusCard("The scan could not finish.", detail: message)
                case let .finished(result):
                    results(result)
                        .transition(.opacity.combined(with: .move(edge: .bottom)))
                }
            }
            .padding(.top, 38)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var idleCard: some View {
        statusCard(
            "Ready to scan",
            detail: "The app is read-only. No file contents are opened or uploaded."
        )
    }

    private func statusCard(_ title: String, detail: String) -> some View {
        HStack(spacing: 14) {
            Circle()
                .fill(moss.opacity(0.13))
                .frame(width: 38, height: 38)
                .overlay(Image(systemName: "externaldrive").foregroundStyle(moss))
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.system(size: 14, weight: .semibold))
                Text(detail).font(.system(size: 13)).foregroundStyle(inkSoft)
            }
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(cardBackground(radius: 18))
    }

    private func results(_ result: FolderScanResult) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .firstTextBaseline) {
                VStack(alignment: .leading, spacing: 4) {
                    Text("Scan result")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(inkSoft)
                    Text(result.folderName)
                        .font(.system(size: 20, weight: .bold, design: .rounded))
                        .lineLimit(1)
                        .truncationMode(.middle)
                    Text("\(result.totalBytes.formatted()) bytes exactly")
                        .font(.system(size: 11))
                        .foregroundStyle(inkSoft)
                        .monospacedDigit()
                }
                Spacer()
                if result.unreadableCount > 0 {
                    Text("\(result.unreadableCount.formatted()) skipped")
                        .font(.system(size: 12, weight: .medium))
                        .foregroundStyle(inkSoft)
                }
            }

            LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 3), spacing: 12) {
                metric("Total size", formatBytes(result.totalBytes))
                metric("Files", result.fileCount.formatted())
                metric("Folder scan", formatNanoseconds(result.scanNanoseconds))
            }
            .padding(.top, 18)

            HStack(alignment: .firstTextBaseline) {
                Text(result.benchmarks.count > 1 ? "Engine comparison" : "Engine performance")
                    .font(.system(size: 15, weight: .semibold))
                Spacer()
                if let benchmark = result.benchmarks.first {
                    Text(
                        result.benchmarks.count > 1
                            ? "Median of \(benchmark.rounds) alternating rounds"
                            : "Median of \(benchmark.rounds) rounds"
                    )
                        .font(.system(size: 12))
                        .foregroundStyle(inkSoft)
                }
            }
            .padding(.top, 28)

            LazyVGrid(
                columns: Array(
                    repeating: GridItem(.flexible(), spacing: 12),
                    count: max(1, min(2, result.benchmarks.count))
                ),
                spacing: 12
            ) {
                ForEach(Array(result.benchmarks.enumerated()), id: \.offset) { _, benchmark in
                    benchmarkCard(benchmark)
                }
            }
            .padding(.top, 10)

            HStack {
                Text("Largest files")
                    .font(.system(size: 15, weight: .semibold))
            }
            .padding(.top, 28)

            ScrollView {
                LazyVStack(spacing: 0) {
                    if result.largestFiles.isEmpty {
                        Text("No regular files found")
                            .font(.system(size: 13))
                            .foregroundStyle(inkSoft)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.vertical, 18)
                    } else {
                        ForEach(Array(result.largestFiles.enumerated()), id: \.element.id) { index, file in
                            HStack(spacing: 12) {
                                Text("\(index + 1)")
                                    .font(.system(size: 12, weight: .medium, design: .monospaced))
                                    .foregroundStyle(inkSoft)
                                    .frame(width: 22, alignment: .trailing)
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(file.name)
                                        .font(.system(size: 13, weight: .medium))
                                        .lineLimit(1)
                                    Text(relativePath(file.path, root: result.folderPath))
                                        .font(.system(size: 11))
                                        .foregroundStyle(inkSoft)
                                        .lineLimit(1)
                                        .truncationMode(.middle)
                                }
                                Spacer(minLength: 16)
                                Text(formatBytes(file.byteCount))
                                    .font(.system(size: 12, weight: .semibold, design: .monospaced))
                                    .monospacedDigit()
                            }
                            .padding(.vertical, 10)
                            if index < result.largestFiles.count - 1 {
                                Divider().opacity(0.45)
                            }
                        }
                    }
                }
            }
            .frame(maxHeight: 220)
            .padding(.horizontal, 16)
            .background(cardBackground(radius: 18))
            .padding(.top, 10)
        }
    }

    private func benchmarkCard(_ benchmark: EngineBenchmark) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(benchmark.engineName)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(inkSoft)
                .lineLimit(1)
            Text(formatRate(benchmark.medianValuesPerSecond))
                .font(.system(size: 22, weight: .bold, design: .rounded))
                .monospacedDigit()
                .padding(.top, 8)
            Text("Range: \(formatRate(benchmark.p05ValuesPerSecond)) to \(formatRate(benchmark.p95ValuesPerSecond))")
                .font(.system(size: 11))
                .foregroundStyle(inkSoft)
                .monospacedDigit()
                .padding(.top, 4)
            Text("\(benchmark.iterationsPerRound.formatted()) passes per round")
                .font(.system(size: 11))
                .foregroundStyle(inkSoft)
                .monospacedDigit()
                .padding(.top, 2)
        }
        .padding(16)
        .frame(maxWidth: .infinity, minHeight: 108, alignment: .leading)
        .background(cardBackground(radius: 16))
    }

    private func metric(_ label: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 7) {
            Text(label)
                .font(.system(size: 11, weight: .medium))
                .foregroundStyle(inkSoft)
            Text(value)
                .font(.system(size: 17, weight: .bold, design: .rounded))
                .monospacedDigit()
                .lineLimit(1)
                .minimumScaleFactor(0.7)
        }
        .padding(14)
        .frame(maxWidth: .infinity, minHeight: 72, alignment: .leading)
        .background(cardBackground(radius: 15))
    }

    private var footer: some View {
        Text("Read-only scan. No files are opened, moved, or deleted.")
            .font(.system(size: 11))
            .foregroundStyle(inkSoft)
            .padding(.top, 18)
    }

    private var isScanning: Bool {
        if case .scanning = model.state { return true }
        return false
    }

    private var buttonTitle: String {
        isScanning ? "Scanning…" : "Scan folder"
    }

    private var stateKey: String {
        switch model.state {
        case .idle: "idle"
        case .scanning: "scanning"
        case .finished: "finished"
        case .failed: "failed"
        }
    }

    private func cardBackground(radius: CGFloat) -> some View {
        RoundedRectangle(cornerRadius: radius, style: .continuous)
            .fill(surface)
            .shadow(color: .black.opacity(0.055), radius: 1, y: 1)
            .shadow(color: .black.opacity(0.07), radius: 18, y: 9)
    }

    private func formatBytes(_ bytes: UInt64) -> String {
        let formatter = ByteCountFormatter()
        formatter.allowedUnits = [.useAll]
        formatter.countStyle = .file
        formatter.includesUnit = true
        formatter.isAdaptive = true
        return formatter.string(fromByteCount: Int64(clamping: bytes))
    }

    private func formatNanoseconds(_ value: UInt64) -> String {
        if value < 1_000_000 {
            return String(format: "%.3f ms", Double(value) / 1_000_000)
        }
        if value < 1_000_000_000 {
            return String(format: "%.1f ms", Double(value) / 1_000_000)
        }
        return String(format: "%.2f s", Double(value) / 1_000_000_000)
    }

    private func formatRate(_ rate: Double) -> String {
        guard rate > 0 else { return "0 sizes/s" }
        if rate >= 1_000_000_000 { return String(format: "%.2fB/s", rate / 1_000_000_000) }
        if rate >= 1_000_000 { return String(format: "%.2fM/s", rate / 1_000_000) }
        if rate >= 1_000 { return String(format: "%.1fK/s", rate / 1_000) }
        return String(format: "%.0f/s", rate)
    }

    private func relativePath(_ path: String, root: String) -> String {
        let prefix = root.hasSuffix("/") ? root : root + "/"
        return path.hasPrefix(prefix) ? String(path.dropFirst(prefix.count)) : path
    }
}

private struct BoulderButtonStyle: ButtonStyle {
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    let color: Color

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .foregroundStyle(.white)
            .background(
                RoundedRectangle(cornerRadius: 13, style: .continuous)
                    .fill(color.opacity(configuration.isPressed ? 0.9 : 1))
                    .shadow(color: .black.opacity(0.12), radius: 1, y: 1)
                    .shadow(color: color.opacity(0.2), radius: 10, y: 5)
            )
            .scaleEffect(reduceMotion ? 1 : (configuration.isPressed ? 0.96 : 1))
            .animation(reduceMotion ? nil : .easeOut(duration: 0.14), value: configuration.isPressed)
    }
}
