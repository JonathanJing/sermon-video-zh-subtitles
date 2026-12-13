import SwiftUI

/// The Duo column owns only scrolling. The regular transcript supplies its
/// cards, identifiers, speech timing and copy actions.
struct ListeningContextPane<Transcript: View>: View {
    let anchor: String?
    @Binding var returnToCurrent: UUID
    @ViewBuilder let transcript: () -> Transcript

    @ObservedObject private var localization = AppLocalization.shared
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var following = true

    var body: some View {
        ScrollViewReader { proxy in
            VStack(spacing: 0) {
                let layout = typeSize.isAccessibilitySize ? AnyLayout(VStackLayout(alignment: .leading))
                    : AnyLayout(HStackLayout())
                layout {
                    Label(localization.text("字幕全文"), systemImage: "text.alignleft")
                        .font(.headline).fixedSize(horizontal: false, vertical: true)
                        .accessibilityAddTraits(.isHeader)
                        .accessibilityIdentifier("context-title")
                    if !typeSize.isAccessibilitySize { Spacer(minLength: 4) }
                    if anchor != nil {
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
                    transcript()
                        .padding(.horizontal, 20)
                        .padding(.top, 8).padding(.bottom, 24)
                }
                .accessibilityIdentifier("context-scroll")
                .simultaneousGesture(DragGesture(minimumDistance: 12).onChanged { drag in
                    if abs(drag.translation.height) > abs(drag.translation.width) { following = false }
                })
                .onChange(of: anchor, initial: true) { oldID, id in
                    if following { center(id, in: proxy, animated: oldID != nil) }
                }
                .onChange(of: returnToCurrent) { _, _ in
                    following = true
                    center(anchor, in: proxy, animated: true)
                }
            }
        }
    }

    private func center(_ id: String?, in proxy: ScrollViewProxy, animated: Bool) {
        guard let id else { return }
        withAnimation(reduceMotion || !animated ? nil : .easeInOut(duration: 0.24)) {
            proxy.scrollTo(id, anchor: .center)
        }
    }
}
