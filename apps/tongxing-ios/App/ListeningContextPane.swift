import SwiftUI
import TongxingCore

struct ListeningContextRow: Identifiable {
    let id: String
    let start: Double
    let end: Double
    let text: String
    let english: String?
}

/// The left column follows the same spoken captions as the player. A manual
/// scroll detaches only this reader, never the large caption or the audio.
struct ListeningContextPane<CopyActions: View>: View {
    @ObservedObject var model: AppModel
    @ObservedObject var playback: PlaybackController
    @Binding var returnToCurrent: UUID
    let located: (Double) -> Void
    @ViewBuilder let copyActions: (ListeningContextRow) -> CopyActions

    @ObservedObject private var localization = AppLocalization.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var following = true
    @State private var rows: [ListeningContextRow] = []

    // Build once per transcript, not on every player tick. Use only spoken
    // caption times, never source-video manuscript offsets or guessed joins.
    private func rebuild() {
        if let transcript = model.currentPublishedTranscript {
            rows = transcript.captions.map {
                ListeningContextRow(id: "published-caption-\($0.id)", start: $0.start, end: $0.end,
                    text: $0.text, english: $0.english)
            }
        } else {
            rows = (model.bilingualRows?.rows ?? []).map {
                ListeningContextRow(id: "cue-\($0.index)", start: $0.cue.start, end: $0.cue.end,
                    text: $0.cue.text, english: $0.english)
            }
        }
    }

    private var canSeek: Bool {
        playback.isReady && !model.isPreparingPlaybackAudio
            && (model.selectedTrack != nil || model.selectedAudioLocale == model.selectedContentLocale)
    }

    var body: some View {
        let position = playback.position
        let current = canSeek ? rows.first { $0.start <= position && position < $0.end }
            ?? (position < (rows.first?.start ?? 0) ? rows.first : nil) : nil
        let anchor = canSeek ? current ?? rows.last { $0.start <= position } : nil
        ScrollViewReader { proxy in
            VStack(spacing: 0) {
                let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading))
                    : AnyLayout(HStackLayout())
                layout {
                    Label(localization.text(following && canSeek ? "前后文" : "字幕全文"), systemImage: "text.alignleft")
                        .font(.headline).fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                    if !typeSize.isAccessibilitySize { Spacer(minLength: 4) }
                    if canSeek {
                        Button {
                            returnToCurrent = UUID()
                        } label: {
                            Label(localization.text(following ? "跟随播放" : "回到当前句"),
                                  systemImage: following ? "waveform" : "location.fill")
                                .font(.subheadline.weight(.semibold))
                                .fixedSize(horizontal: false, vertical: true)
                                .padding(.horizontal, 12).frame(minHeight: 44)
                                .foregroundStyle(following ? Brand.accent : Brand.surface)
                                .background(following ? Color.clear : Brand.accent, in: Capsule())
                        }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("context-follow")
                    }
                }
                .padding(.leading, 20).padding(.trailing, 12).padding(.bottom, 8)
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 12) {
                        ForEach(rows) { row in
                            contextRow(row, active: row.id == current?.id)
                                .id(row.id)
                        }
                    }.padding(.horizontal, 12).padding(.vertical, 8)
                }
                .accessibilityIdentifier("context-scroll")
                .simultaneousGesture(DragGesture(minimumDistance: 12).onChanged { drag in
                    if abs(drag.translation.height) > abs(drag.translation.width) { following = false }
                })
                .onChange(of: anchor?.id) { _, id in
                    if following { center(id, in: proxy) }
                }
                .onChange(of: returnToCurrent) { _, _ in
                    following = true
                    center(anchor?.id, in: proxy)
                }
            }
        }
        .onAppear { rebuild() }
    }

    private func center(_ id: String?, in proxy: ScrollViewProxy) {
        guard let id else { return }
        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.24)) {
            proxy.scrollTo(id, anchor: .center)
        }
    }

    private func contextRow(_ row: ListeningContextRow, active: Bool) -> some View {
        let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading))
            : AnyLayout(HStackLayout(alignment: .top, spacing: 12))
        return layout {
            TranscriptTimeButton(title: PlaybackTime.format(row.start), expandedTarget: true) {
                let revision = model.transcriptRowsRevision
                playback.jump(to: row.start) { success in
                    guard success, model.transcriptRowsRevision == revision else { return }
                    located(row.start)
                }
            }
            .disabled(!canSeek)
            .accessibilityIdentifier("context-time-\(row.id)")
            .accessibilityAddTraits(active ? .isSelected : [])
            if active && following {
                HStack {
                    Label(localization.text("当前句"), systemImage: "waveform")
                        .font(.subheadline.weight(.semibold)).fixedSize(horizontal: false, vertical: true)
                    Rectangle().fill(Brand.accent.opacity(0.45)).frame(height: 1)
                    Image(systemName: "arrow.right").accessibilityHidden(true)
                }.foregroundStyle(Brand.accent).frame(minHeight: 44)
            } else {
                sourceText(row.text, language: model.selectedWeek == nil ? model.selectedContentLocale : "zh-Hans")
                    .font(.body).lineSpacing(5)
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .accessibilityIdentifier("context-text-\(row.id)")
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(active ? Brand.accent.opacity(0.13) : Color.clear, in: RoundedRectangle(cornerRadius: 16))
        .contextMenu { copyActions(row) }
    }
}
