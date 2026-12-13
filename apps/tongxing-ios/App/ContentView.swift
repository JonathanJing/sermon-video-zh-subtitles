import AVKit
import CryptoKit
import SwiftUI
import TongxingCore
import TongxingInfrastructure
import WebKit
#if os(iOS)
import UIKit
#endif

// Explicitly select the iOS 17-compatible property wrapper; newer SDKs also
// export a State macro whose plugin is absent from Command Line Tools.
private typealias ViewState<Value> = SwiftUI.State<Value>

/// Lazy lists must expose the same data identity that ScrollViewReader requests.
private struct TranscriptScrollRow<Value>: Identifiable {
    let id: String
    let value: Value
}

struct ToolbarVerticalEdgeReader<Content: View>: View {
    let content: (HorizontalEdge?) -> Content

    var body: some View {
        #if os(iOS) && canImport(SwiftUI, _version: 8.0.85)
        if #available(iOS 27.1, macOS 27.1, *) {
            CurrentToolbarVerticalEdge(content: content)
        } else {
            content(nil)
        }
        #else
        content(nil)
        #endif
    }
}

#if os(iOS) && canImport(SwiftUI, _version: 8.0.85)
@available(iOS 27.1, macOS 27.1, *)
private struct CurrentToolbarVerticalEdge<Content: View>: View {
    @Environment(\.toolbarVerticalEdge) private var edge
    let content: (HorizontalEdge?) -> Content

    var body: some View { content(edge) }
}
#endif

struct ContentView: View {
    @ObservedObject private var localization = AppLocalization.shared
    @ObservedObject var model: AppModel
    @ObservedObject private var playback: PlaybackController
    @ObservedObject private var weeklyUpdates: WeeklyUpdates
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.verticalSizeClass) private var verticalSizeClass
    @ScaledMetric(relativeTo: .title2) private var readingSize: CGFloat = 26
    @ViewState private var showingNotificationPoster = false
    @ViewState private var sheet: ListeningSheet?
    @ViewState private var returnToCurrent = UUID()
    @ViewState private var followsTranscriptPlayback = true
    @ViewState private var showsContextEnglish = true
    #if DEBUG || TONGXING_GUIDE_PREVIEW
    @ViewState private var embeddedGuide: WeeklyGuideResult?
    #endif
    private struct LocatedPosition: Identifiable {
        let id = UUID()
        let time: Double
    }
    @ViewState private var locateConfirmation: LocatedPosition?
    @ViewState private var copyConfirmation: String?
    @ViewState private var showingPlaybackMore = false
    /// Global frame of the dock's more button, used only when the dock lives in
    /// the system vertical rail: a popover anchored inside a toolbar item is
    /// positioned against the bar, so the host presents it here instead.
    @ViewState private var playbackMoreButtonFrame: CGRect = .null
    @ViewState private var showingAlignmentFailure = false
    /// One-shot per scene: the automatic poster is a launch/foreground offer,
    /// not a side effect of switching the reading language.
    @ViewState private var attemptedWeeklyPosterAutoPresentation = false

    init(model: AppModel) {
        self.model = model
        self.playback = model.playback
        self.weeklyUpdates = model.weeklyUpdates
    }

    var body: some View {
        GeometryReader { geometry in
            let controlRegion = dockControlRegion(in: geometry)
            listeningNavigation(
                controlRegion: controlRegion,
                isLandscape: geometry.size.width > geometry.size.height,
                hasDividedRegion: controlRegion.size != geometry.size
            )
        }
        .environment(\.locale, localization.locale)
        #if os(iOS)
        .onReceive(NotificationCenter.default.publisher(for: .betaNotificationOpened)) { _ in
            openNotificationPoster()
        }
        .onReceive(NotificationCenter.default.publisher(for: .productionNotificationOpened)) { _ in
            openNotificationPoster()
        }
        #endif
        .task(id: model.weeklyUpdateIdentity) {
            if let catalog = model.multilingualCatalog {
                await weeklyUpdates.load(catalog: catalog, locale: model.selectedContentLocale)
                // Only a launch or a foreground return may open the poster by
                // itself; switching content language must not, even when that
                // translation's release is still unseen.
                guard !attemptedWeeklyPosterAutoPresentation else { return }
                // A load racing a locale change can hold the previous language's
                // announcement; leave the one-shot for the matching reload.
                if let announcement = weeklyUpdates.announcement,
                   announcement.locale != model.selectedContentLocale { return }
                attemptedWeeklyPosterAutoPresentation = true
                presentWeeklyPosterIfDue()
            }
        }
        .task(id: model.publishedTranscriptSelectionKey) {
            await model.loadSelectedPublishedTranscript()
        }
        .task(id: locateConfirmation?.id) {
            guard let position = locateConfirmation?.time else { return }
            #if os(iOS)
            if UIAccessibility.isVoiceOverRunning {
                // VoiceOver users may not finish reading in 4 seconds: announce
                // once and keep the confirmation until they undo it or navigate
                // away, instead of timing out.
                UIAccessibility.post(
                    notification: .announcement,
                    argument: localization.text("已定位 {time}", ["time": PlaybackTime.format(position)])
                )
                return
            }
            #endif
            try? await Task.sleep(for: .seconds(4))
            guard !Task.isCancelled else { return }
            locateConfirmation = nil
        }
        .task(id: copyConfirmation) {
            guard copyConfirmation != nil else { return }
            try? await Task.sleep(for: .seconds(3))
            guard !Task.isCancelled else { return }
            copyConfirmation = nil
        }
        .onChange(of: model.alignmentFailure?.id) { _, failure in
            if failure != nil { showingPlaybackMore = false }
            updateAlignmentFailurePresentation()
        }
        .onChange(of: sheet) { _, destination in
            if destination != nil { showingAlignmentFailure = false }
        }
        .alert(localization.text("听音对齐未完成"), isPresented: $showingAlignmentFailure,
               presenting: model.alignmentFailure) { _ in
            Button(localization.text("按英文找位置")) {
                model.dismissAlignmentFailure()
                DispatchQueue.main.async { sheet = .locate }
            }
            if model.alignmentAvailable {
                Button(localization.text("重试对齐")) { model.startAlignment() }
            }
            Button(localization.text("关闭"), role: .cancel) { model.dismissAlignmentFailure() }
        } message: { failure in Text(localization.text(failure.message)) }
        .onChange(of: transcriptSelectionIdentity) { _, _ in locateConfirmation = nil }
        .onChange(of: model.weeklyUpdateCheckRevision) { _, _ in
            // The app-scoped foreground refresh may deliver the announcement
            // after the resume-time check saw only the previous state.
            presentWeeklyPosterIfDue()
        }
        .onChange(of: localization.language) { _, _ in model.refreshSystemPresentation() }
        .onChange(of: scenePhase) { _, phase in
            if phase != .active { playback.saveProgress() }
            else {
                localization.refreshSystemLanguage()
                model.resumePublishedAudioPreparationIfStalled()
                // The 08:00 threshold may have passed while the app was in the
                // background; a return to the app is the second allowed moment.
                presentWeeklyPosterIfDue()
            }
            updateAlignmentFailurePresentation()
        }
    }

    #if os(iOS)
    private func openNotificationPoster() {
        sheet = nil
        showingPlaybackMore = false
        Task {
            if let catalog = model.multilingualCatalog {
                await model.notificationWeeklyUpdates.load(catalog: catalog, locale: model.selectedContentLocale, pageID: model.selectedPageID)
                if let item = model.notificationWeeklyUpdates.announcement {
                    showingNotificationPoster = true
                    weeklyUpdates.markSeen(item.deduplicationKey)
                    sheet = .weeklyUpdate
                }
            }
        }
    }
    #endif

    /// Opens this week's verified poster by itself from 08:00 on the service
    /// date. It yields to another sheet, a dismissal, an alignment alert and a
    /// language reload still holding another locale; a failed poster never
    /// produces an automatic empty sheet.
    private func presentWeeklyPosterIfDue() {
        #if os(iOS)
        // No scenePhase gate: the launch task can run while the scene is still
        // inactive, and a sheet set then is shown when the app becomes active.
        guard sheet == nil, !showingAlignmentFailure,
              weeklyUpdates.announcement?.locale == model.selectedContentLocale else { return }
        guard weeklyUpdates.autoPresentationDue() else { return }
        showingNotificationPoster = false
        sheet = .weeklyUpdate
        #endif
    }

    private func updateAlignmentFailurePresentation() {
        showingAlignmentFailure = model.alignmentFailure != nil && sheet == nil && scenePhase == .active
    }

    private var canShowListeningContext: Bool {
        #if DEBUG || TONGXING_GUIDE_PREVIEW
        guard let embeddedGuide, embeddedGuide.selection == model.weeklyGuideSelection,
              embeddedGuide.guide == nil else { return false }
        if model.selectedWeek != nil { return model.bilingualRows?.rows.isEmpty == false }
        return model.currentPublishedTranscript?.captions.isEmpty == false
        #else
        return false
        #endif
    }

    private var contextCanSeek: Bool {
        playback.isReady && !model.isPreparingPlaybackAudio
            && (model.selectedTrack != nil || model.selectedAudioLocale == model.selectedContentLocale)
    }

    private func seekTranscript(to start: Double, context: Bool) {
        guard context else {
            playback.jump(to: start)
            return
        }
        guard contextCanSeek else { return }
        let revision = model.transcriptRowsRevision
        playback.jump(to: start) { success in
            guard success, model.transcriptRowsRevision == revision else { return }
            locateConfirmation = LocatedPosition(time: start)
            returnToCurrent = UUID()
        }
    }

    private var listeningContext: some View {
        ListeningContextPane(anchor: contextCanSeek ? currentTranscriptRowID : nil,
                             returnToCurrent: $returnToCurrent) {
            if let track = model.selectedTrack {
                transcript(track, context: true)
            } else if let verified = model.currentPublishedTranscript {
                publishedRows(verified.captions, prefix: "published-caption", context: true)
            }
        }
        .id(model.transcriptRowsRevision)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            if locateConfirmation != nil {
                locateConfirmationView(context: true)
                    .padding(.horizontal, 20).background(Brand.surface)
            }
        }
    }

    private func listeningNavigation(controlRegion: CGRect,
                                     isLandscape: Bool, hasDividedRegion: Bool) -> some View {
        NavigationStack {
            ToolbarVerticalEdgeReader { verticalBarEdge in
                let usesSystemVerticalBar = verticalBarEdge != nil
                // The system rail distinguishes the unfolded Duo from ordinary
                // landscape phones and tablets. It also owns the time button.
                let contextMode = usesSystemVerticalBar && isLandscape && !hasDividedRegion
                    && controlRegion.width >= 620 && canShowListeningContext
                return GeometryReader { readingGeometry in
                    // Use the reading area after the system bar and player safe-area
                    // insets. A divided/folded region keeps the existing single reader.
                    #if DEBUG || TONGXING_GUIDE_PREVIEW
                    let guideWidth = isLandscape && !hasDividedRegion && readingGeometry.size.width >= 620
                        ? min(460, max(280, readingGeometry.size.width * 0.45)) : 0
                    #else
                    let guideWidth: CGFloat = 0
                    #endif
                    let showsContext = guideWidth > 0 && contextMode
                    let listeningWidth = readingGeometry.size.width - guideWidth - (guideWidth > 0 ? 1 : 0)
                    let subtitleCardMinWidth = min(300, max(0, listeningWidth - 40))
                    HStack(alignment: .top, spacing: 0) {
                        #if DEBUG || TONGXING_GUIDE_PREVIEW
                        if guideWidth > 0 {
                            Group {
                                if showsContext {
                                    listeningContext
                                } else {
                                    WeeklyGuidePreview(model: model, playback: playback, embedded: true,
                                                       embeddedResult: embeddedGuide)
                                }
                            }
                            .frame(width: guideWidth)
                            .frame(maxHeight: .infinity, alignment: .top)
                            Divider()
                        }
                        #endif
                ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: verticalSizeClass == .compact ? 12 : 16) {
                        if !showsContext { weeklyNotices }
                        if model.selectedWeek == nil && model.selectedMultilingualPage == nil {
                            HStack { Spacer(); appLanguageMenu }
                        }
                        if let week = model.selectedWeek {
                            sermonHeading(week, showsInlineGuide: guideWidth > 0).id("top")
                            if let notice = model.catalogNotice {
                                Label(localization.text(notice), systemImage: "wifi.slash")
                                    .font(.footnote).foregroundStyle(.secondary)
                                    .accessibilityIdentifier("catalog-notice")
                            }
                            if let error = model.errorMessage {
                                Label(localization.text(error), systemImage: "exclamationmark.circle").font(.footnote)
                            }
                            if let track = model.selectedTrack {
                                if let saved = playback.resumePosition {
                                    resumeCard(saved)
                                }
                                playbackStatusDetail
                                if !showsContext { listeningDisplayPicker }
                                if showsContext || model.display == .current {
                                    currentSubtitle(track, minimumCardWidth: subtitleCardMinWidth, context: showsContext)
                                } else { transcript(track) }
                                if !showsContext { locateConfirmationView(context: false) }
                                if model.showsAlignmentStatus { liveAlignmentEntry }
                                englishLocateEntry
                                downloadControl
                            } else {
                                ContentUnavailableView(localization.text("本周音频尚未准备好"), systemImage: "waveform")
                            }
                            footer(week)
                        } else if let page = model.selectedMultilingualPage {
                            VStack(alignment: .leading, spacing: verticalSizeClass == .compact ? 8 : 12) {
                                HStack {
                                    Text(localization.text(model.allowsDevCandidates ? "Dev 内容" : "已发布页面"))
                                        .font(.caption.weight(.medium)).foregroundStyle(.secondary)
                                    Spacer(minLength: 8)
                                    appLanguageMenu
                                }
                                SermonHeadingView(heading: model.heading(for: page), date: page.date,
                                                  titleFont: guideWidth > 0 ? .title2.bold() : .largeTitle.bold(), identifier: "published-page",
                                                  showsScripture: true)
                                if guideWidth == 0 { guideButton }
                                if !showsContext {
                                    languageButton
                                    publishedMedia
                                }
                                if model.selectedAudioLanguageName == nil,
                                   model.selectedContentTarget?.hasPublishedAudio == true {
                                    if let error = model.publishedAudioError {
                                        HStack(spacing: 8) {
                                            Label(localization.text(error), systemImage: "exclamationmark.circle")
                                                .font(.footnote)
                                            Spacer(minLength: 8)
                                            Button(localization.text("重新加载当前音频")) {
                                                Task { await model.prepareSelectedPublishedAudio() }
                                            }
                                            .accessibilityIdentifier("retry-published-audio")
                                        }
                                    } else if let fraction = model.publishedAudioProgress?.fraction {
                                        let percent = Int((fraction * 100).rounded(.down))
                                        VStack(alignment: .leading, spacing: 6) {
                                            HStack(spacing: 8) {
                                                Text(localization.text("正在准备音频…"))
                                                    .font(.footnote)
                                                Spacer(minLength: 8)
                                                Text("\(percent)%")
                                                    .font(.footnote.monospacedDigit())
                                                    .accessibilityIdentifier("preparing-published-audio-percent")
                                            }
                                            .foregroundStyle(.secondary)
                                            ProgressView(value: fraction)
                                                .progressViewStyle(.linear)
                                                .accessibilityIdentifier("preparing-published-audio")
                                                .accessibilityValue("\(percent)%")
                                        }
                                    } else {
                                        ProgressView(localization.text("正在准备音频…"))
                                            .accessibilityIdentifier("preparing-published-audio")
                                    }
                                }
                                if playback.publishedPositionRestoreFailed {
                                    Button(localization.text("重新加载当前音频")) {
                                        Task { await model.prepareSelectedPublishedAudio() }
                                    }.accessibilityIdentifier("retry-published-position")
                                }
                                if model.selectedAudioLocale != nil {
                                    if let saved = playback.resumePosition { resumeCard(saved) }
                                    if shouldShowPlaybackStatusDetail { playbackStatusDetail }
                                }
                                if model.usesNativePublishedReader {
                                    publishedReading(minimumCardWidth: subtitleCardMinWidth, context: showsContext)
                                }
                                if showsContext {
                                    languageButton
                                    publishedMedia
                                }
                            }
                            .frame(maxWidth: .infinity, alignment: .leading)
                        } else if model.isLoading {
                            ProgressView(localization.text("正在读取本周证道…")).frame(maxWidth: .infinity, minHeight: 320)
                        } else {
                            ContentUnavailableView {
                                Label(localization.text("暂时无法读取证道"), systemImage: "wifi.exclamationmark")
                            } description: {
                                Text(localization.text(model.errorMessage ?? "首次使用需要网络，下载后可离线收听。"))
                            } actions: {
                                Button(localization.text("重新加载")) { Task { await model.refresh() } }.buttonStyle(.borderedProminent)
                            }.frame(minHeight: 320)
                        }
                        if showsContext { weeklyNotices }
                    }
                    .id("listening-header")
                    .padding(.horizontal, 20)
                    .padding(.top, verticalSizeClass == .compact ? 0 : 8).padding(.bottom, 24)
                    .frame(maxWidth: verticalSizeClass == .compact ? 920 : 720)
                    .frame(maxWidth: .infinity)
                }
                .accessibilityIdentifier("listening-scroll")
                .simultaneousGesture(DragGesture(minimumDistance: 12).onChanged { value in
                    if !showsContext, model.display == .transcript,
                       abs(value.translation.height) > abs(value.translation.width) {
                        followsTranscriptPlayback = false
                    }
                })
                .refreshable { await model.refresh() }
                .overlay(alignment: .top) {
                    copyConfirmationToast
                        .animation(reduceMotion ? nil : .easeInOut(duration: 0.2), value: copyConfirmation)
                }
                .onChange(of: model.display) { _, display in
                    followsTranscriptPlayback = true
                    guard !showsContext, display == .transcript, playback.isPlaying else { return }
                    let selection = transcriptSelectionIdentity
                    // Let the transcript enter the layout before resolving its row.
                    DispatchQueue.main.async {
                        guard model.display == .transcript, playback.isPlaying,
                              transcriptSelectionIdentity == selection,
                              followsTranscriptPlayback, let rowID = currentTranscriptRowID else { return }
                        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.25)) {
                            proxy.scrollTo(rowID, anchor: .center)
                        }
                    }
                }
                .onChange(of: transcriptSelectionIdentity) { _, _ in
                    followsTranscriptPlayback = true
                }
                .onChange(of: currentTranscriptRowID) { _, rowID in
                    guard !showsContext, model.display == .transcript, playback.isPlaying,
                          followsTranscriptPlayback, let rowID else { return }
                    let selection = transcriptSelectionIdentity
                    DispatchQueue.main.async {
                        guard model.display == .transcript, playback.isPlaying,
                              followsTranscriptPlayback, transcriptSelectionIdentity == selection,
                              currentTranscriptRowID == rowID else { return }
                        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.25)) {
                            proxy.scrollTo(rowID, anchor: .center)
                        }
                    }
                }
                .onChange(of: playback.isPlaying) { _, playing in
                    guard !showsContext, playing, model.display == .transcript,
                          followsTranscriptPlayback, let rowID = currentTranscriptRowID else { return }
                    withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.25)) {
                        proxy.scrollTo(rowID, anchor: .center)
                    }
                }
                .onChange(of: returnToCurrent) { _, _ in
                    if showsContext {
                        proxy.scrollTo(model.usesNativePublishedReader ? "published-current-card" : "legacy-current-card",
                                       anchor: .top)
                    } else if model.display == .transcript {
                        followsTranscriptPlayback = true
                        if let rowID = currentTranscriptRowID {
                            withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.25)) {
                                proxy.scrollTo(rowID, anchor: .center)
                            }
                        }
                    } else {
                        model.display = .current
                        withAnimation(reduceMotion ? nil : .easeInOut(duration: 0.25)) {
                            proxy.scrollTo(model.usesNativePublishedReader ? "published-current-card" : "top", anchor: .top)
                        }
                    }
                }
                .onChange(of: showsContext) { _, visible in
                    if visible {
                        proxy.scrollTo("listening-header", anchor: .top)
                    } else if model.display == .transcript, followsTranscriptPlayback, let row = currentTranscriptRowID {
                        proxy.scrollTo(row, anchor: .center)
                    }
                }
                .frame(width: listeningWidth)
            }
                    }
                    #if DEBUG || TONGXING_GUIDE_PREVIEW
                    .task(id: guideWidth > 0 ? model.weeklyGuideSelection : nil) {
                        embeddedGuide = nil
                        guard guideWidth > 0 else { return }
                        let requested = model.weeklyGuideSelection
                        let result = await WeeklyGuideResult.load(requested, model: model)
                        guard !Task.isCancelled, requested == model.weeklyGuideSelection else { return }
                        embeddedGuide = result
                    }
                    #endif
                    .onChange(of: guideWidth > 0, initial: true) { _, showsGuide in
                        #if DEBUG || TONGXING_GUIDE_PREVIEW
                        if showsGuide && sheet == .guidePreview { sheet = nil }
                        #endif
                    }
                }
            .background(Brand.background)
            // Standard phone and tablet layouts retain the floating bottom player.
            // Duo uses its system-provided vertical toolbar when that is active.
            .listeningPlayerDock(atTrailingEdge: false,
                                 inSystemBar: usesSystemVerticalBar) {
                if model.showsPlaybackDock {
                    HStack(spacing: 0) {
                        Color.clear.frame(width: controlRegion.minX, height: 0)
                        listeningPlaybackDock(placement: .bottom)
                            .frame(width: controlRegion.width)
                        Spacer(minLength: 0)
                    }
                    .frame(maxWidth: .infinity)
                }
            }
            .toolbar {
                ToolbarItem(placement: .principal) {
                    BrandTitle(alignmentPhase: model.foregroundAlignmentPhase,
                               // The toolbar clamps its own type size, so the
                               // compact-status decision comes from the page
                               // environment that still reports accessibility sizes.
                               usesCompactStatus: typeSize.isAccessibilitySize)
                }
                if !contextMode, model.display == .transcript {
                    ToolbarItem(placement: .primaryAction) {
                        // Toolbar bridges can discard a Button's outer custom
                        // accessibility label. Keep the state in its own title,
                        // as with the other icon-only toolbar controls.
                        Button(localization.text("回到当前句") + "，" + localization.text(followsTranscriptPlayback ? "跟随播放" : "自由阅读"),
                               systemImage: followsTranscriptPlayback ? "text.bubble.fill" : "text.bubble") {
                            returnToCurrent = UUID()
                        }
                        .labelStyle(.iconOnly)
                        .accessibilityAddTraits(followsTranscriptPlayback ? .isSelected : [])
                        .accessibilityHint(localization.text(followsTranscriptPlayback ? "跟随播放" : "自由阅读"))
                        .foregroundStyle(followsTranscriptPlayback ? Brand.accent : .secondary)
                        .accessibilityIdentifier("transcript-return-current")
                        .disabled(currentTranscriptRowID == nil)
                    }
                }
                ToolbarItemGroup(placement: .primaryAction) {
                    Button(localization.text("选择证道与播客"), systemImage: "list.bullet") { sheet = .weeks }
                        .labelStyle(.iconOnly).accessibilityIdentifier("choose-sermon")
                    Button(localization.text("更多选项"), systemImage: "ellipsis.circle") { sheet = .about }
                        .labelStyle(.iconOnly).accessibilityIdentifier("more-options")
                }
                #if os(iOS) && canImport(SwiftUI, _version: 8.0.85)
                if #available(iOS 27.1, macOS 27.1, *), usesSystemVerticalBar,
                   model.showsPlaybackDock {
                    ToolbarItem(placement: .primaryAction) {
                        listeningPlaybackDock(placement: .trailing, inSystemBar: true, context: contextMode)
                    }
                    .axisBehavior(.verticalPreferred)
                    .visibilityPriority(.high)
                }
                #endif
            }
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            .overlay { systemBarMoreAnchor(usesSystemVerticalBar) }
            .sheet(item: $sheet, onDismiss: {
                playback.setVideoPresented(false)
                updateAlignmentFailurePresentation()
            }) { destination in
                switch destination {
                case .weeklyUpdate:
                    WeeklyUpdateSheet(updates: showingNotificationPoster ? model.notificationWeeklyUpdates : weeklyUpdates, model: model)
                        .presentationDetents([.large]).presentationDragIndicator(.visible)
                case .weeks:
                    WeekSheet(model: model)
                        .environment(\.dynamicTypeSize, typeSize)
                        .presentationDetents(typeSize.isAccessibilitySize ? [.large] : [.medium, .large])
                        .presentationDragIndicator(.visible)
                case .languages:
                    TargetLanguageSheet(model: model)
                        .presentationDetents([.medium, .large]).presentationDragIndicator(.visible)
                case .precision:
                    PrecisionSheet(model: model)
                        .presentationDetents(typeSize.isAccessibilitySize ? [.large] : [.medium, .large])
                        .presentationDragIndicator(.visible)
                #if DEBUG || TONGXING_GUIDE_PREVIEW
                case .guidePreview:
                    WeeklyGuidePreview(model: model, playback: playback)
                        .dynamicTypeSize(typeSize)
                        .presentationDetents([.large]).presentationDragIndicator(.visible)
                #endif
                case .about:
                    AboutSheet(model: model)
                        .environment(\.dynamicTypeSize, typeSize)
                        .presentationDetents([.large]).presentationDragIndicator(.visible)
                case .locate:
                    EnglishLocateSheet(model: model) {
                        if !contextMode { model.display = .current }
                        returnToCurrent = UUID()
                        locateConfirmation = LocatedPosition(time: playback.position)
                    }
                    .presentationDetents([.large]).presentationDragIndicator(.visible)
                case .video:
                    if let url = model.fullVideoURL { FullVideoSheet(url: url) }
                }
            }
            }
        }
    }

    private var transcriptSelectionIdentity: [String?] {
        [model.selectedWeek?.id, model.selectedTrack?.id,
         model.publishedTranscriptSelectionKey, model.selectedAudioLocale]
    }

    /// Resolve the reading anchor from the active audio timeline, including gaps.
    /// Recentring never seeks or changes the transport or reading mode.
    private var currentTranscriptRowID: String? {
        if let track = model.selectedTrack, !track.cues.isEmpty {
            let index = track.cues.firstIndex { $0.start <= playback.position && playback.position < $0.end }
                ?? track.cues.lastIndex { $0.start <= playback.position } ?? 0
            return "cue-\(index)"
        }
        guard model.usesNativePublishedReader, let captions = model.currentPublishedTranscript?.captions,
              !captions.isEmpty else { return nil }
        let cue = captions.first { $0.start <= playback.position && playback.position < $0.end }
            ?? captions.last { $0.start <= playback.position } ?? captions[0]
        return "published-caption-\(cue.id)"
    }

    private var playbackStatusDetail: some View {
        Text(localization.text(model.isPreparingPlaybackAudio ? "正在准备音频…" : playback.message))
            .font(.footnote)
            .foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .accessibilityIdentifier("playback-status-detail")
    }

    private var shouldShowPlaybackStatusDetail: Bool {
        model.isPreparingPlaybackAudio || playback.message != "音频就绪 · 可以播放"
    }

    private func listeningPlaybackDock(placement: PlaybackDockPlacement,
                                       inSystemBar: Bool = false, context: Bool = false) -> some View {
        PlaybackDock(
            playback: playback,
            isPreparing: model.isPreparingPlaybackAudio,
            preparationProgress: model.publishedAudioProgress?.fraction,
            alignmentModel: model,
            locate: { sheet = .locate },
            precision: model.selectedTrack == nil ? nil : { sheet = .precision },
            current: currentTranscriptRowID == nil ? nil : { returnToCurrent = UUID() },
            onTimeTap: (context || model.display == .transcript) && currentTranscriptRowID != nil ? { returnToCurrent = UUID() } : nil,
            placement: placement,
            inSystemBar: inSystemBar,
            isMorePresented: $showingPlaybackMore,
            moreContent: { AnyView(playbackMoreControls) },
            defersMorePresentation: inSystemBar,
            onMoreButtonFrame: { playbackMoreButtonFrame = $0 }
        )
    }

    /// Presents the more panel from the page instead of the toolbar host so the
    /// popover keeps its arrow on the rail button. The toolbar's own anchor
    /// resolves to the bar origin and drops the panel in the corner, and a
    /// `.position`-ed anchor is ignored for presentation, so the panel is
    /// attached to the whole page and aimed at the button's unit point.
    @ViewBuilder
    private func systemBarMoreAnchor(_ enabled: Bool) -> some View {
        if enabled {
            GeometryReader { proxy in
                let origin = proxy.frame(in: .global).origin
                let frame = playbackMoreButtonFrame
                let size = proxy.size
                // Aim at the button's leading edge so the panel sits fully to
                // its left; aiming at the centre leaves it overlapping the rail.
                let anchor = UnitPoint(
                    x: size.width > 0 ? (frame.minX - origin.x) / size.width : 0.9,
                    y: size.height > 0 ? (frame.midY - origin.y) / size.height : 0.7)
                if !frame.isNull {
                    Color.clear
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                        .allowsHitTesting(false)
                        .popover(isPresented: $showingPlaybackMore,
                                 attachmentAnchor: .point(anchor),
                                 arrowEdge: .trailing) {
                            playbackMoreControls
                                .presentationCompactAdaptation(.popover)
                        }
                }
            }
        }
    }

    private var playbackMoreControls: some View {
        PlaybackMoreControls(
            playback: playback,
            isPreparing: model.isPreparingPlaybackAudio,
            alignmentModel: model,
            locate: { sheet = .locate },
            precision: model.selectedTrack == nil ? nil : { sheet = .precision },
            current: currentTranscriptRowID == nil ? nil : { returnToCurrent = UUID() },
            onClose: { showingPlaybackMore = false }
        )
    }

    private func dockControlRegion(in geometry: GeometryProxy) -> CGRect {
        let bounds = CGRect(origin: .zero, size: geometry.size)
        #if os(iOS) && canImport(SwiftUI, _version: 8.0.85)
        if #available(iOS 27.1, macOS 27.1, *) {
            let divisions = geometry.reservedRegions(kind: .division)
                .filter(\.isActive)
                .map(\.frame)
            return PlaybackControlRegion.resolve(in: bounds, excluding: divisions)
        }
        #endif
        return bounds
    }

    @ViewBuilder private func sermonHeading(_ week: SermonWeek, showsInlineGuide: Bool) -> some View {
        if showsInlineGuide {
            regularSermonHeading(week, showsInlineGuide: true)
        } else if verticalSizeClass == .compact {
            HStack(spacing: 16) {
                VStack(alignment: .leading, spacing: 4) {
                    SermonHeadingView(heading: model.heading(for: week),
                                      date: week.date, titleFont: .headline, identifier: "sermon")
                    Text(reviewLabel).font(.caption).foregroundStyle(Brand.accent)
                }
                Spacer(minLength: 8)
                appLanguageMenu
                compactLanguageButton
                guideButton
            }
        } else {
            regularSermonHeading(week)
        }
    }

    private func regularSermonHeading(_ week: SermonWeek, showsInlineGuide: Bool = false) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(localization.text("证道")).font(.caption.weight(.medium)).foregroundStyle(.secondary)
                Spacer()
                appLanguageMenu
            }
            SermonHeadingView(heading: model.heading(for: week),
                              date: week.date, titleFont: showsInlineGuide ? .title2.bold() : .largeTitle.bold(), identifier: "sermon",
                              showsScripture: true)
            languageButton
            if model.selectedContentLocale != "zh-Hans", model.selectedContentTarget != nil {
                Text(localization.text("所选语言在独立发布页面中打开；原生播放器继续保留当前已验证的中文音轨。"))
                    .font(.caption).foregroundStyle(.secondary)
                    .accessibilityIdentifier("published-language-routing-note")
            }
            HStack {
                Text(reviewLabel).font(.caption.weight(.medium))
                    .foregroundStyle(Brand.accent)
                    .padding(.horizontal, 10).padding(.vertical, 6)
                    .background(Brand.accent.opacity(0.10), in: Capsule())
                Spacer()
                if !showsInlineGuide { guideButton }
            }
        }
    }

    @ViewBuilder private var guideButton: some View {
        #if DEBUG || TONGXING_GUIDE_PREVIEW
        Button(localization.text("本周研读手册"), systemImage: "book") { sheet = .guidePreview }
            .font(.subheadline.weight(.medium)).frame(minHeight: 44)
            .buttonStyle(.plain).foregroundStyle(Brand.accent)
            .accessibilityIdentifier("open-guide-beta-preview")
        #endif
    }

    private var appLanguageMenu: some View {
        Menu {
            Picker(localization.text("界面语言"), selection: Binding(
                get: { localization.preference },
                set: { localization.setPreference($0) })) {
                Text(localization.text("跟随系统")).tag(AppLanguage.system)
                Text("简体中文").tag(AppLanguage.simplifiedChinese)
                Text("English").tag(AppLanguage.english)
                Text("한국어").tag(AppLanguage.korean)
                Text("Español").tag(AppLanguage.spanish)
                Text("Tiếng Việt").tag(AppLanguage.vietnamese)
            }
        } label: {
            Text(localization.language.shortLabel).font(.caption.weight(.bold))
                .frame(minWidth: 44, minHeight: 44)
        }
        .accessibilityLabel(localization.text("界面语言"))
        .accessibilityValue(localization.language.shortLabel)
        .accessibilityIdentifier("app-language-menu")
    }

    private var selectedContentCapabilityText: String {
        model.selectedContentCapabilityKeys.map { localization.text($0) }.joined(separator: " · ")
    }

    private var languageButton: some View {
        Button { sheet = .languages } label: {
            Label("\(model.selectedContentLanguageName) · \(selectedContentCapabilityText)",
                  systemImage: "globe")
        }
        .buttonStyle(.bordered)
        .font(.subheadline.weight(.medium))
        .frame(minHeight: 44)
        .accessibilityLabel(localization.text("选择证道语言"))
        .accessibilityValue("\(model.selectedContentLanguageName)，\(selectedContentCapabilityText)")
        .accessibilityIdentifier("choose-content-language")
    }

    private var compactLanguageButton: some View {
        Button { sheet = .languages } label: { Image(systemName: "globe") }
            .font(.title3).frame(minWidth: 44, minHeight: 44)
            .accessibilityLabel(localization.text("选择证道语言"))
            .accessibilityValue("\(model.selectedContentLanguageName)，\(selectedContentCapabilityText)")
            .accessibilityIdentifier("choose-content-language")
    }

    @ViewBuilder private var publishedVideoButton: some View {
        if model.fullVideoURL != nil {
            Button {
                playback.setVideoPresented(true)
                sheet = .video
            } label: {
                Label(localization.text("观看完整视频"), systemImage: "play.rectangle")
            }
            .buttonStyle(.plain)
            .font(.subheadline.weight(.medium))
            .frame(minHeight: 44, alignment: .leading)
            .accessibilityIdentifier("watch-full-video")
        }
    }

    @ViewBuilder private var publishedAudioLocaleLabel: some View {
        if let audioLanguage = model.selectedAudioLanguageName {
            Text("\(localization.text("音频语言")) · \(audioLanguage)\(publishedAudioReviewSuffix)")
                .font(.footnote.weight(.medium))
                .accessibilityIdentifier("published-audio-locale")
        }
    }

    /// Machine-checked audio passed a waiver, not a human listening review.
    private var publishedAudioReviewSuffix: String {
        model.selectedAudioIsMachineChecked ? " · " + localization.text("机器质检") : ""
    }

    /// A machine-checked locale never claims human approval: show the label and
    /// the verified release's own disclosure next to the review statement.
    @ViewBuilder private var machineCheckedNotice: some View {
        if model.selectedContentIsMachineChecked {
            VStack(alignment: .leading, spacing: 4) {
                Label(localization.text("机器质检"), systemImage: "cpu")
                    .font(.footnote.weight(.medium))
                    .accessibilityIdentifier("machine-checked-label")
                if let disclosure = model.selectedMachineCheckedDisclosure {
                    sourceText(disclosure, language: model.selectedContentLocale)
                        .font(.footnote).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("machine-checked-disclosure")
                }
            }
        }
    }

    private var reviewLabel: String {
        switch model.selectedTrack?.scope {
        case "full_reviewed": return localization.text("已审校音频")
        case "full_candidate": return localization.text("整篇试听 · 待现场验收")
        default: return localization.text("中文片段试听")
        }
    }

    @ViewBuilder private var downloadControl: some View {
        HStack(spacing: 10) {
            switch model.currentDownload {
            case .downloading:
                ProgressView().controlSize(.small)
                Text(localization.text("正在下载，请保持 App 打开")).font(.footnote)
                Spacer()
                Button(localization.text("取消")) { model.cancelDownload() }.frame(minHeight: 44)
            case .checking:
                ProgressView().controlSize(.small)
                Text(localization.text("正在检查离线音频…")).font(.footnote)
            case .ready:
                Label(localization.text(model.usingOfflineAudio ? "正在使用已下载音频" : "已下载，可离线收听"), systemImage: "checkmark.circle.fill")
                    .font(.footnote).foregroundStyle(Brand.accent)
                    .accessibilityIdentifier("download-status")
                Spacer()
                if !model.usingOfflineAudio {
                    Button(localization.text("使用离线版")) { Task { await model.retryAudio() } }.font(.footnote).frame(minHeight: 44)
                        .accessibilityIdentifier("use-offline-audio")
                }
            case .absent:
                Label(localization.text("提前下载，现场可离线收听"), systemImage: "arrow.down.circle").font(.footnote)
                Spacer()
                Button(localization.text("下载本篇")) { model.downloadSelected() }.buttonStyle(.bordered).frame(minHeight: 44)
                    .accessibilityIdentifier("download-audio")
            case .failed(let reason):
                VStack(alignment: .leading, spacing: 4) {
                    Label(localization.text("尚未完成下载"), systemImage: "exclamationmark.circle").font(.footnote)
                    Text(localization.text(reason)).font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Button(localization.text("重新下载")) { model.downloadSelected() }.frame(minHeight: 44)
                    .accessibilityIdentifier("download-audio")
            }
        }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
            .background(Brand.surface, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
    }

    private func resumeCard(_ saved: ResumePosition) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Label(localization.text("上次听到 {time}", ["time": PlaybackTime.format(saved.position)]), systemImage: "clock.arrow.circlepath")
                .font(.headline)
                .accessibilityIdentifier("resume-position")
            Text(localization.text("恢复位置与微调后，请按现场时间手动对齐。"))
                .font(.footnote).foregroundStyle(.secondary)
            HStack {
                Button(localization.text("恢复位置")) { playback.restore() }.buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("restore-position")
                Button(localization.text("从头开始")) { playback.restart() }.buttonStyle(.bordered)
            }.disabled(!playback.isReady)
        }.padding(18).frame(maxWidth: .infinity, alignment: .leading)
            .background(Brand.surface, in: RoundedRectangle(cornerRadius: 24, style: .continuous))
    }

    @ViewBuilder private var weeklyNotices: some View {
        WeeklyUpdateCard(updates: weeklyUpdates) { showingNotificationPoster = false; sheet = .weeklyUpdate }
        StatisticsPromptCard(playback: playback)
        if weeklyUpdates.announcement != nil && !weeklyUpdates.isNew {
            Button(localization.text("本周海报"), systemImage: "doc.richtext") { showingNotificationPoster = false; sheet = .weeklyUpdate }
                .font(.footnote).accessibilityIdentifier("weekly-update-reopen")
        }
    }

    @ViewBuilder private var publishedMedia: some View {
        if model.fullVideoURL != nil || model.selectedAudioLanguageName != nil {
            if typeSize.isAccessibilitySize {
                VStack(alignment: .leading, spacing: 4) {
                    publishedVideoButton
                        .frame(maxWidth: .infinity, alignment: .leading)
                    publishedAudioLocaleLabel
                }
            } else {
                HStack(spacing: 12) {
                    publishedVideoButton
                    Spacer(minLength: 8)
                    publishedAudioLocaleLabel
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .frame(minHeight: 44)
            }
        }
    }

    private var listeningDisplayPicker: some View {
        Picker(localization.text("收听内容"), selection: $model.display) {
            ForEach(AppModel.ListeningDisplay.allCases, id: \.self) {
                Text(localization.text($0.rawValue)).tag($0)
            }
        }.pickerStyle(.segmented).accessibilityIdentifier("listening-display")
    }

    private var contextEnglishToggle: some View {
        Button {
            showsContextEnglish.toggle()
        } label: {
            Label(localization.text("英文对照"), systemImage: showsContextEnglish ? "checkmark.circle.fill" : "circle")
                .font(.subheadline.weight(.medium)).frame(minHeight: 44)
        }
        .buttonStyle(.plain).foregroundStyle(Brand.accent)
        .accessibilityAddTraits(showsContextEnglish ? .isSelected : [])
        .accessibilityIdentifier("context-english-toggle")
    }

    @ViewBuilder private func publishedReading(minimumCardWidth: CGFloat, context: Bool) -> some View {
        if let notice = model.selectedContentReviewNotice {
            Text(localization.text(notice)).font(.footnote).foregroundStyle(.secondary)
                .accessibilityIdentifier("content-review-notice")
        }
        machineCheckedNotice
        if model.isLoadingPublishedTranscript {
            ProgressView(localization.text("正在读取本周证道…"))
        } else if let error = model.publishedTranscriptError {
            Text(localization.text(error)).font(.footnote)
            Button(localization.text("重新加载")) { Task { await model.loadSelectedPublishedTranscript() } }
        } else if let transcript = model.currentPublishedTranscript {
            if !context { listeningDisplayPicker }
            if context || model.display == .current {
                let cue = transcript.captions.first { $0.start <= playback.position && playback.position < $0.end }
                    ?? (playback.position < (transcript.captions.first?.start ?? 0) ? transcript.captions.first : nil)
                VStack(alignment: .leading, spacing: 12) {
                    if context {
                        HStack {
                            Label(localization.text(playback.isPlaying ? "正在收听" : "当前字幕"), systemImage: "waveform")
                                .font(.subheadline.weight(.semibold)).foregroundStyle(Brand.accent)
                            Spacer()
                            if cue?.english != nil { contextEnglishToggle }
                        }
                    } else {
                        Text(localization.text("当前字幕")).font(.subheadline).foregroundStyle(Brand.accent)
                    }
                    sourceText(cue?.text ?? localization.text("等待下一段字幕…"), language: model.selectedContentLocale)
                        .font(.system(size: readingSize, weight: .medium)).lineSpacing(6)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("published-current-subtitle")
                    if let english = cue?.english, !context || showsContextEnglish {
                        sourceText(english, language: "en").font(.body).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("published-current-english")
                    }
                }.padding(16).frame(minWidth: minimumCardWidth, maxWidth: .infinity, alignment: .leading)
                    .background(Brand.surface, in: RoundedRectangle(cornerRadius: 28))
                    .id("published-current-card")
                if !context { locateConfirmationView(context: false) }
            } else {
                publishedRows(transcript.captions, prefix: "published-caption")
            }
            if model.showsAlignmentStatus { liveAlignmentEntry }
            englishLocateEntry
        }
    }

    @ViewBuilder private func locateConfirmationView(context: Bool) -> some View {
        if let position = locateConfirmation?.time {
            HStack {
                Text(localization.text("已定位 {time}", ["time": PlaybackTime.format(position)]))
                    .accessibilityIdentifier("locate-confirmation")
                Spacer(minLength: 8)
                if playback.undoPosition != nil {
                    Button(localization.text("撤销")) {
                        playback.undo()
                        locateConfirmation = nil
                    }.frame(minHeight: 44).accessibilityIdentifier(context ? "context-undo" : "locate-undo")
                }
            }.font(.subheadline).foregroundStyle(Brand.accent)
        }
    }

    @ViewBuilder private var copyConfirmationToast: some View {
        if let copyConfirmation {
            Label(copyConfirmation, systemImage: "checkmark.circle.fill")
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(Brand.accent)
                .padding(.horizontal, 14)
                .padding(.vertical, 9)
                .background(.regularMaterial, in: Capsule())
                .overlay { Capsule().strokeBorder(Brand.accent.opacity(0.25), lineWidth: 1) }
                .shadow(color: .black.opacity(0.10), radius: 8, y: 3)
                .padding(.top, 8)
                .allowsHitTesting(false)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(copyConfirmation)
                .accessibilityIdentifier("copy-confirmation")
                .transition(.move(edge: .top).combined(with: .opacity))
        }
    }

    /// Context menus keep paragraph copying available on systems where the
    /// native text-selection long press no longer opens an edit menu.
    @ViewBuilder
    private func transcriptCopyActions(text: String, english: String?, suffix: String) -> some View {
        Button {
            copyTranscript(text, confirmation: "已复制本段")
        } label: {
            Label(localization.text("复制本段"), systemImage: "doc.on.doc")
        }
        .accessibilityIdentifier("copy-transcript-\(suffix)")
        if let english, !english.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            Button {
                copyTranscript(text + "\n\n" + english, confirmation: "已复制双语对照")
            } label: {
                Label(localization.text("复制双语对照"), systemImage: "text.alignleft")
            }
            .accessibilityIdentifier("copy-transcript-bilingual-\(suffix)")
        }
    }

    private func copyTranscript(_ text: String, confirmation: String) {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, Clipboard.copy(trimmed) else { return }
        let message = localization.text(confirmation)
        copyConfirmation = message
        #if os(iOS)
        UINotificationFeedbackGenerator().notificationOccurred(.success)
        UIAccessibility.post(notification: .announcement, argument: message)
        #endif
    }

    /// The app's headline capability: listen to the live sermon for a few
    /// seconds and jump the captions to where the service actually is. It sits
    /// on the page so it is reachable in one tap instead of inside the locate
    /// panel, where it competed with manual lookup.
    private var liveAlignmentEntry: some View {
        let alignedAt = model.alignmentPosition
        let busy = model.alignmentBusy
        let available = model.alignmentAvailable
        let style = alignmentEntryStyle(alignedAt: alignedAt, busy: busy, available: available)
        return Button {
            if busy { model.cancelAlignment() }
            else if available { model.startAlignment() }
        } label: {
            HStack(spacing: 12) {
                Group {
                    if busy {
                        ProgressView().controlSize(.small).tint(style.foreground)
                    } else {
                        Image(systemName: alignedAt == nil ? "mic.fill" : "checkmark.circle.fill")
                            .font(.system(size: 18, weight: .semibold))
                    }
                }
                .frame(width: 26)
                VStack(alignment: .leading, spacing: 2) {
                    Text(style.title).font(.subheadline.weight(.semibold))
                    Text(style.subtitle).font(.caption).opacity(0.85)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 8)
                if style.showsRedo { Image(systemName: "arrow.clockwise").font(.footnote.weight(.semibold)) }
            }
            .foregroundStyle(style.foreground)
            .padding(.horizontal, 16)
            .padding(.vertical, 12)
            .frame(maxWidth: .infinity, minHeight: 60, alignment: .leading)
            .background(style.background, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .disabled(!available && !busy)
        .accessibilityLabel(style.title)
        .accessibilityHint(style.subtitle)
        .accessibilityIdentifier("live-alignment-entry")
    }

    private struct AlignmentEntryStyle {
        let title: String
        let subtitle: String
        let background: Color
        let foreground: Color
        let showsRedo: Bool
    }

    private func alignmentEntryStyle(alignedAt: Double?, busy: Bool,
                                     available: Bool) -> AlignmentEntryStyle {
        if busy {
            return AlignmentEntryStyle(title: localization.text("取消对齐"),
                                       subtitle: localization.text("正在聆听现场…"),
                                       background: Brand.accent, foreground: .white, showsRedo: false)
        }
        if !available {
            return AlignmentEntryStyle(title: localization.text("听现场并对齐"),
                                       subtitle: localization.text(model.alignmentDisplayStatus,
                                                                   ["time": model.alignmentPosition.map(PlaybackTime.format) ?? ""]),
                                       background: Brand.accent.opacity(0.10),
                                       foreground: Brand.accent, showsRedo: false)
        }
        if let alignedAt {
            return AlignmentEntryStyle(title: localization.text("已对齐 {time}", ["time": PlaybackTime.format(alignedAt)]),
                                       subtitle: localization.text("点按重新对齐"),
                                       background: Brand.accent.opacity(0.12),
                                       foreground: Brand.accent, showsRedo: true)
        }
        return AlignmentEntryStyle(title: localization.text("听现场并对齐"),
                                   subtitle: localization.text("跟着现场自动对到当前句"),
                                   background: Brand.accent, foreground: .white, showsRedo: false)
    }

    private var englishLocateEntry: some View {
        Button { sheet = .locate } label: {
            HStack {
                Label(localization.text("没跟上现场？按英文找位置"), systemImage: "text.magnifyingglass")
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 8)
                Image(systemName: "chevron.right").font(.caption.weight(.semibold))
            }.frame(minHeight: 44).contentShape(Rectangle())
        }
        .buttonStyle(.plain).font(.subheadline).foregroundStyle(Brand.accent)
        .accessibilityIdentifier("open-english-locate")
    }

    private func publishedRows(_ rows: [PublishedTranscriptCue], prefix: String, context: Bool = false) -> some View {
        let enabled = context ? contextCanSeek : playback.isReady
        return LazyVStack(alignment: .leading, spacing: 20) {
            ForEach(rows.map { TranscriptScrollRow(id: "\(prefix)-\($0.id)", value: $0) }) { row in
                let cue = row.value
                let audioCue = model.publishedCaptionsByID[cue.id]
                let active = (!context || enabled)
                    && audioCue.map { $0.start <= playback.position && playback.position < $0.end } == true
                let scope = context ? "context" : prefix
                let suffix = context ? row.id : cue.id
                VStack(alignment: .leading, spacing: 10) {
                    TranscriptTimeButton(title: PlaybackTime.format(audioCue?.start ?? cue.start)) {
                        if let audioCue { seekTranscript(to: audioCue.start, context: context) }
                    }
                        .disabled(!enabled || audioCue == nil)
                        .accessibilityIdentifier("\(scope)-time-\(suffix)")
                        .accessibilityAddTraits(active ? .isSelected : [])
                    sourceText(cue.text, language: model.selectedContentLocale)
                        .font(.title3).lineSpacing(7)
                        .fixedSize(horizontal: false, vertical: true)
                        .accessibilityIdentifier("\(scope)-text-\(suffix)")
                    if let english = cue.english {
                        sourceText(english, language: "en").font(.body).lineSpacing(5)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("\(scope)-english-\(suffix)")
                    }
                }.padding(16).frame(maxWidth: .infinity, alignment: .leading)
                    .background(Brand.surface, in: RoundedRectangle(cornerRadius: 20))
                    .overlay {
                        if context && active {
                            RoundedRectangle(cornerRadius: 20).strokeBorder(Brand.accent, lineWidth: 1.5)
                                .allowsHitTesting(false)
                        }
                    }
                    .id(row.id)
                    // iOS 27 no longer opens the native edit menu for a long press
                    // on selectable text, so the row owns an explicit copy menu.
                    .contextMenu {
                        transcriptCopyActions(text: cue.text, english: cue.english, suffix: cue.id)
                    }
            }
        }
    }

    private func currentSubtitle(_ track: SermonTrack, minimumCardWidth: CGFloat, context: Bool) -> some View {
        let cue = track.cue(at: playback.position) ?? (playback.position < (track.cues.first?.start ?? 0) ? track.cues.first : nil)
        let english = context ? model.bilingualRows?.rows.first(where: { $0.cue == cue })?.english : nil
        let next = track.cues.first { $0.start > max(playback.position, cue?.start ?? -1) }
        let compact = typeSize.isAccessibilitySize
        return VStack(alignment: .leading, spacing: compact ? 12 : 20) {
            HStack {
                Label(localization.text(playback.isPlaying ? "正在收听" : "当前字幕"), systemImage: "waveform")
                    .font(.subheadline.weight(.semibold)).foregroundStyle(Brand.accent)
                Spacer()
                if english != nil {
                    contextEnglishToggle
                } else if let cue, let index = track.cues.firstIndex(of: cue) {
                    Text("\(index + 1) / \(track.cues.count)")
                        .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                }
            }
            sourceText(cue?.text ?? localization.text(playback.position >= playback.duration ? "已收听完毕" : "等待下一段字幕…"),
                       language: cue == nil ? localization.language.rawValue : "zh-Hans")
                .font(.system(size: readingSize, weight: .medium)).lineSpacing(readingSize * 0.24)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityLabel(localization.text("当前字幕"))
                .accessibilityValue(sourceText(cue?.text ?? localization.text("暂无字幕"), language: cue == nil ? localization.language.rawValue : "zh-Hans"))
                .accessibilityIdentifier("current-subtitle")
            if let english, showsContextEnglish {
                sourceText(english, language: "en").font(.body).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            if !context, let next {
                Text("\(Text(localization.text("接下来"))) · \(sourceText(next.text, language: "zh-Hans"))")
                    .font(.body).foregroundStyle(.secondary)
                    .lineLimit(2).lineSpacing(4)
            }
            Text(localization.text("字幕随中文音频更新")).font(.caption2).foregroundStyle(.secondary)
        }.padding(compact ? 12 : 20)
            .frame(minWidth: minimumCardWidth, maxWidth: .infinity, alignment: .leading)
            .background(Brand.surface, in: RoundedRectangle(cornerRadius: 28, style: .continuous))
            .id("legacy-current-card")
    }

    private func transcript(_ track: SermonTrack, context: Bool = false) -> some View {
        let enabled = context ? contextCanSeek : playback.isReady
        let bilingual = model.bilingualRows
        let rows = bilingual?.rows ?? []
        return LazyVStack(alignment: .leading, spacing: 22) {
            Text(localization.text("点击时间定位；正文可直接阅读。"))
                .font(.footnote).foregroundStyle(.secondary)
            if bilingual?.hasEnglish == true {
                Text(localization.text("中文优先阅读；点击段末的「英文对照」展开参考。"))
                    .font(.footnote).foregroundStyle(.secondary)
            }
            if bilingual?.missingEnglish != false {
                Text(localization.text(bilingual?.hasEnglish == true ? "部分段落未提供可关联的英文原文，保留中文显示。" : "英文原文暂缺，保留中文显示。"))
                    .font(.footnote).foregroundStyle(.secondary)
                    .accessibilityIdentifier("transcript-missing-english")
            }
            ForEach(rows.map { TranscriptScrollRow(id: "cue-\($0.index)", value: $0) }) { scrollRow in
                let row = scrollRow.value
                let cue = row.cue
                let active = (!context || enabled) && cue.start <= playback.position && playback.position < cue.end
                VStack(alignment: .leading, spacing: 8) {
                    TranscriptTimeButton(title: PlaybackTime.format(cue.start)) {
                        seekTranscript(to: cue.start, context: context)
                    }
                        .frame(minHeight: 44)
                        .accessibilityLabel(localization.text("跳转至 {time}", ["time": PlaybackTime.format(cue.start)]))
                        .accessibilityIdentifier(context ? "context-time-\(scrollRow.id)" : "subtitle-cue-\(row.index)")
                        .accessibilityAddTraits(context && active ? .isSelected : [])
                        .disabled(!enabled)
                    sourceText(cue.text, language: "zh-Hans").font(.title3).lineSpacing(7)
                        .fixedSize(horizontal: false, vertical: true)
                    if let english = row.english {
                        DisclosureGroup {
                            sourceText(english, language: "en").font(.body).lineSpacing(5)
                                .fixedSize(horizontal: false, vertical: true)
                                .environment(\.locale, Locale(identifier: "en"))
                                .accessibilityIdentifier("transcript-english-\(row.index)")
                        } label: {
                            Text(localization.text("英文对照"))
                                .font(.subheadline).frame(minHeight: 44)
                                .accessibilityIdentifier("transcript-english-toggle-\(row.index)")
                        }
                        .id("\(model.selectedWeek?.id ?? "")-\(track.id)-english-\(row.index)")
                        .foregroundStyle(.secondary).padding(.top, 6)
                    }
                }
                .padding(18).frame(maxWidth: .infinity, alignment: .leading)
                .background(active ? Brand.accent.opacity(0.13) : Color.clear,
                            in: RoundedRectangle(cornerRadius: 22, style: .continuous))
                .id("cue-\(row.index)")
                .contextMenu {
                    transcriptCopyActions(text: cue.text, english: row.english, suffix: "cue-\(row.index)")
                }
            }
        }
    }

    private func footer(_ week: SermonWeek) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(localization.text("请戴好耳机，在约定的证道起点开始播放；中途加入请用“定位 / 精调”手动对齐。"))
            Text(localization.text("AI 合成中文配音与整理文字 · 独立个人项目"))
            DisclosureGroup(localization.text("来源与内容说明")) {
                VStack(alignment: .leading, spacing: 12) {
                    if let notice = week.audioNotice { Text(notice) }
                    Text(localization.text("与 Mariners Church 无隶属或背书关系。"))
                    if let url = URL(string: week.sourceUrl) {
                        Link(localization.text("英文原视频 ↗"), destination: url).frame(minHeight: 44)
                    }
                }.padding(.top, 10).frame(maxWidth: .infinity, alignment: .leading)
            }
        }.font(.caption).foregroundStyle(.secondary).lineSpacing(4)
    }
}

/// Keep source passages in their supplied language, including accessibility.
func sourceText(_ value: String, language: String) -> Text {
    var text = AttributedString(value)
    text.languageIdentifier = language
    return Text(text)
}

struct AlignmentControls: View {
    @State private var showingUnavailableReason = false
    var compact: Bool
    var locate: (() -> Void)?
    @ObservedObject var model: AppModel
    @ObservedObject private var playback: PlaybackController
    @ObservedObject private var localization = AppLocalization.shared

    init(model: AppModel, compact: Bool = false, locate: (() -> Void)? = nil) {
        self.locate = locate
        self.model = model
        self.playback = model.playback
        self.compact = compact
    }

    private var status: String {
        localization.text(model.alignmentDisplayStatus, ["time": model.alignmentPosition.map(PlaybackTime.format) ?? ""])
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Button {
                if model.alignmentBusy { model.cancelAlignment() }
                else if model.alignmentAvailable { model.startAlignment() }
                else { showingUnavailableReason = true }
            } label: {
                Label(localization.text(model.alignmentBusy ? "取消对齐" : "听现场并对齐"),
                      systemImage: model.alignmentBusy ? "stop.circle" : "mic")
                    .fixedSize(horizontal: false, vertical: true)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .font(.subheadline.weight(.semibold))
            .foregroundStyle(Brand.accent)
            .accessibilityIdentifier("align-live-audio")
            .accessibilityHint(status)
            .alert(localization.text("现场自动对齐暂不可用"), isPresented: $showingUnavailableReason) {
                if let locate { Button(localization.text("按英文找位置"), action: locate) }
                Button(localization.text("刷新目录")) { Task { await model.refresh() } }
                Button(localization.text("关闭"), role: .cancel) {}
            } message: { Text(status) }
            if model.showsAlignmentStatus {
                Text(status)
                    .font(.footnote).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("alignment-status")
            }
        }
    }
}

private enum ListeningSheet: String, Identifiable {
    case weeks, languages, precision, about, video, locate, weeklyUpdate
    #if DEBUG || TONGXING_GUIDE_PREVIEW
    case guidePreview
    #endif
    var id: String { rawValue }
}

private struct FullVideoSheet: View {
    @ObservedObject private var localization = AppLocalization.shared
    @Environment(\.dismiss) private var dismiss
    @ViewState private var player: AVPlayer

    init(url: URL) { _player = ViewState(initialValue: AVPlayer(url: url)) }

    var body: some View {
        NavigationStack {
            VStack(spacing: 16) {
                VideoPlayer(player: player)
                    .aspectRatio(16 / 9, contentMode: .fit)
                    .accessibilityIdentifier("native-full-video-player")
                Text(localization.text("原始英文视频"))
                    .font(.footnote).foregroundStyle(.secondary)
                    .accessibilityIdentifier("native-full-video")
                Spacer(minLength: 0)
            }
            .padding()
            .navigationTitle(localization.text("观看完整视频"))
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(localization.text("完成")) { dismiss() } } }
        }
        .onDisappear { player.pause() }
    }
}

private struct TargetLanguageSheet: View {
    @ObservedObject private var localization = AppLocalization.shared
    @ObservedObject var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @ViewState private var verifiedPage: VerifiedLanguagePage?

    var body: some View {
        NavigationStack {
            Group {
                if let verifiedPage {
                    VerifiedLanguagePageView(page: verifiedPage)
                } else {
                    languageList
                }
            }
            .navigationTitle(localization.text("选择证道语言"))
            .toolbar {
                if verifiedPage != nil {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(localization.text("选择证道语言"), systemImage: "chevron.left") { verifiedPage = nil }
                            .labelStyle(.iconOnly)
                            .accessibilityIdentifier("return-to-content-languages")
                    }
                }
                ToolbarItem(placement: .confirmationAction) { Button(localization.text("完成")) { dismiss() } }
            }
        }
        .environment(\.locale, localization.locale)
        #if os(macOS)
        .frame(minWidth: 430, minHeight: 560)
        #endif
    }

    private var languageList: some View {
        List {
            if model.availableContentLanguages.isEmpty {
                ContentUnavailableView(
                    localization.text("尚无可选择的语言版本"),
                    systemImage: "globe.badge.chevron.backward",
                    description: Text(localization.text(model.multilingualNotice ?? "发布目录尚未提供已人工审核的目标语言。"))
                )
            } else {
                Section {
                    ForEach(model.availableContentLanguages, id: \.locale) { option in
                        Button {
                            Task {
                                if model.usesNativePublishedReader {
                                    model.selectPublishedContentLanguage(option.locale)
                                    dismiss()
                                } else {
                                    guard let page = await model.selectContentLanguage(option.locale) else { return }
                                    verifiedPage = page
                                }
                            }
                        } label: {
                            HStack(spacing: 14) {
                                VStack(alignment: .leading, spacing: 5) {
                                    Text(AppModel.languageName(option.locale)).font(.headline)
                                    Text(capabilitySummary(option.target))
                                        .font(.caption).foregroundStyle(.secondary)
                                }
                                Spacer()
                                if model.isSelectingLanguage && model.selectedContentLocale != option.locale {
                                    ProgressView().controlSize(.small)
                                } else if model.selectedContentLocale == option.locale {
                                    Image(systemName: "checkmark").foregroundStyle(Brand.accent)
                                }
                            }
                            .frame(maxWidth: .infinity, minHeight: 54, alignment: .leading)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .disabled(model.isSelectingLanguage)
                        .accessibilityIdentifier("content-language-\(option.locale)")
                        .accessibilityValue(localization.text(model.selectedContentLocale == option.locale ? "已选择" : "未选择"))
                    }
                } header: {
                    Text(localization.text("证道语言"))
                } footer: {
                    Text(localization.text(model.usesNativePublishedReader ? "选择语言后，在 App 内阅读并准备对应配音。" : "选择后打开该语言自己的已发布页面。界面语言和证道音频语言不会被静默更改。"))
                }
            }
            if let error = model.languageSelectionError {
                Section { Label(localization.text(error), systemImage: "exclamationmark.circle") }
            }
        }
    }

    private func capabilitySummary(_ target: PageTarget) -> String {
        var values = [localization.text(target.hasPublishedAudio ? "文字" : "仅文字")]
        if target.capabilities.contains(.captions) { values.append(localization.text("字幕")) }
        if target.hasPublishedAudio { values.append(localization.text("音频")) }
        if target.capabilities.contains(.download) { values.append(localization.text("可下载")) }
        if target.contentStatus == "machine_reviewed" { values.append(localization.text("Dev 候选 · 仅机器审核")) }
        if target.isMachineChecked { values.append(localization.text("机器质检")) }
        return values.joined(separator: " · ")
    }
}

private struct VerifiedLanguagePageView: View {
    let page: VerifiedLanguagePage

    var body: some View {
        VerifiedHTMLView(html: page.html)
            .accessibilityIdentifier("verified-content-page")
            .ignoresSafeArea(edges: .bottom)
    }
}

/// The release page is rendered from verified bytes. Restrict the document to
/// inline styles and data images so it cannot fetch mutable linked content.
private struct VerifiedHTMLView {
    let html: String

    var restrictedHTML: String {
        let policy = "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'; img-src data:; font-src data:; form-action 'none'; base-uri 'none'\">"
        let injected = html.replacingOccurrences(of: "(?i)(<head(?:\\s[^>]*)?>)", with: "$1\(policy)", options: .regularExpression)
        return injected == html ? policy + html : injected
    }

    func configuredView() -> WKWebView {
        let configuration = WKWebViewConfiguration()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = false
        let view = WKWebView(frame: .zero, configuration: configuration)
        view.navigationDelegate = navigationGuard
        return view
    }

    private var navigationGuard: VerifiedPageNavigationGuard { VerifiedPageNavigationGuard.shared }
}

private final class VerifiedPageNavigationGuard: NSObject, WKNavigationDelegate {
    static let shared = VerifiedPageNavigationGuard()

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = action.request.url
        decisionHandler(url == nil || url?.scheme == "about" ? .allow : .cancel)
    }
}

#if os(iOS)
extension VerifiedHTMLView: UIViewRepresentable {
    func makeUIView(context: Context) -> WKWebView { configuredView() }
    func updateUIView(_ view: WKWebView, context: Context) {
        guard context.coordinator.loadedHTML != html else { return }
        context.coordinator.loadedHTML = html
        view.loadHTMLString(restrictedHTML, baseURL: nil)
    }
    func makeCoordinator() -> Coordinator { Coordinator() }
    final class Coordinator { var loadedHTML: String? }
}
#else
extension VerifiedHTMLView: NSViewRepresentable {
    func makeNSView(context: Context) -> WKWebView { configuredView() }
    func updateNSView(_ view: WKWebView, context: Context) {
        guard context.coordinator.loadedHTML != html else { return }
        context.coordinator.loadedHTML = html
        view.loadHTMLString(restrictedHTML, baseURL: nil)
    }
    func makeCoordinator() -> Coordinator { Coordinator() }
    final class Coordinator { var loadedHTML: String? }
}
#endif

/// The navigation bar's principal item. While live alignment runs, the brand
/// subtitle gives way to the alignment status, so the toolbar reports progress
/// without a separate bar pushing the reading area down.
private struct BrandTitle: View {
    @ObservedObject private var localization = AppLocalization.shared
    @Environment(\.colorScheme) private var colorScheme
    var alignmentPhase: ListeningAlignmentPhase? = nil
    var usesCompactStatus = false

    private var brandMark: Image {
        #if SWIFT_PACKAGE
        Image(colorScheme == .dark ? "BrandMark-dark" : "BrandMark", bundle: .module)
        #else
        Image("BrandMark")
        #endif
    }

    var body: some View {
        HStack(spacing: 9) {
            brandMark.resizable().interpolation(.high)
                .frame(width: 32, height: 32)
                .clipShape(RoundedRectangle(cornerRadius: 9))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(localization.text("同行")).font(.headline)
                if let phase = alignmentPhase {
                    alignmentSubtitle(phase)
                } else {
                    Text(localization.text("证道中文听译")).font(.caption2).foregroundStyle(.secondary)
                }
            }
        }
        .accessibilityElement(children: .combine)
        .animation(.default, value: alignmentPhase)
    }

    private func alignmentSubtitle(_ phase: ListeningAlignmentPhase) -> some View {
        HStack(spacing: 4) {
            if phase.isActive {
                ProgressView().controlSize(.mini)
            } else {
                Image(systemName: phase.symbolName)
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(phase == .failed ? Color.orange : Brand.accent)
            }
            Text(alignmentStatusText(phase))
                .font(.caption2.weight(.semibold))
                .foregroundStyle(phase == .failed ? Color.orange : Brand.accent)
                .lineLimit(1)
        }
        .accessibilityElement(children: .combine)
        .accessibilityIdentifier("foreground-alignment-feedback-\(phase.rawValue)")
    }

    private func alignmentStatusText(_ phase: ListeningAlignmentPhase) -> String {
        let english = localization.language != .simplifiedChinese
        if usesCompactStatus { return phase.compactText(english: english) }
        return phase == .failed ? localization.text("听音对齐未完成") : phase.statusText(english: english)
    }
}

/// The same hierarchy on the listening page and in the picker. A line break
/// separates title/series; only the short date/speaker pair needs a middle dot.
private struct SermonHeadingView: View {
    @ObservedObject private var localization = AppLocalization.shared
    let heading: SermonHeading
    let date: String
    let titleFont: Font
    let identifier: String
    /// The page heading shows scripture; compact rows (picker, landscape) leave it out.
    var showsScripture = false

    // Same lines, in the same order, as listening-web and the static page:
    // series, title, date · speaker, scripture.
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            if let series = heading.displayedSeries {
                Text(series).font(.subheadline).foregroundStyle(.secondary)
                    .accessibilityIdentifier("\(identifier)-series")
            }
            Text(heading.title).font(titleFont)
                .accessibilityAddTraits(.isHeader)
                .accessibilityIdentifier("\(identifier)-title")
            ViewThatFits(in: .horizontal) {
                Text(heading.details(date: date)).fixedSize()
                    .accessibilityIdentifier("\(identifier)-details")
                // At large type, separate complete fields rather than leaving
                // a separator stranded at the end or start of a line.
                Text([date, heading.speaker].compactMap { $0 }.joined(separator: "\n"))
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityLabel(heading.details(date: date))
                    .accessibilityIdentifier("\(identifier)-details")
            }
            .font(.subheadline).foregroundStyle(.secondary)
            if showsScripture, let scripture = heading.scripture {
                Text(scripture).font(.footnote).foregroundStyle(.secondary)
                    .accessibilityIdentifier("\(identifier)-scripture")
            }
            if let edition = heading.edition {
                Text(edition).font(.caption).foregroundStyle(.secondary)
                    .accessibilityIdentifier("\(identifier)-edition")
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// Content picker for the listening page. Published sermons and podcasts are
/// separate lists — the catalog media type is the only classifier, never a
/// localized category label — and legacy `weekly.json` weeks stay with the
/// sermons. A catalog with one kind only keeps the previous single list.
private struct WeekSheet: View {
    @ObservedObject private var localization = AppLocalization.shared
    @ObservedObject var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @Environment(\.dynamicTypeSize) private var typeSize
    @State private var kind: ContentKind

    private enum ContentKind: Hashable { case sermons, podcasts }

    init(model: AppModel) {
        self.model = model
        // Open on the kind the page is showing so the checkmark is in view.
        _kind = State(initialValue: model.selectedContentIsPodcast ? .podcasts : .sermons)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                if showsKindTabs {
                    // The system segmented control keeps 13 pt labels at every
                    // Dynamic Type size, so large type gets two buttons instead.
                    if typeSize.isAccessibilitySize { kindButtons } else { kindPicker }
                }
                pickerList
            }
            .navigationTitle(title)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(localization.text("完成")) { dismiss() } } }
            // A picker, not a page: the small title leaves the rows and the
            // fixed switcher the height instead of a 34 pt display title.
            #if os(iOS)
            .navigationBarTitleDisplayMode(.inline)
            #endif
            // The tab follows the content on screen every time the sheet
            // appears, not only on the first render of this view.
            .onAppear { kind = model.selectedContentIsPodcast ? .podcasts : .sermons }
        }
        .environment(\.locale, localization.locale)
        #if os(macOS)
        .frame(minWidth: 400, minHeight: 480)
        #endif
    }

    /// A fixed switcher: it stays put while each kind's list scrolls.
    private var kindPicker: some View {
        Picker(localization.text("内容类型"), selection: $kind) {
            Text(localization.text("周日证道")).tag(ContentKind.sermons)
            Text(localization.text("播客")).tag(ContentKind.podcasts)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .accessibilityIdentifier("picker-content-tabs")
        .accessibilityLabel(localization.text("内容类型"))
        .padding(.horizontal, 16)
        .padding(.top, 4)
        .padding(.bottom, 8)
        .background(Brand.background)
        .overlay(alignment: .bottom) { Divider() }
    }

    private var kindButtons: some View {
        // Stacked, not side by side: at accessibility sizes a half-width button
        // cannot hold "周日证道" on one line.
        VStack(spacing: 8) {
            kindButton(.sermons, name: "周日证道")
            kindButton(.podcasts, name: "播客")
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .background(Brand.background)
        .overlay(alignment: .bottom) { Divider() }
    }

    private func kindButton(_ value: ContentKind, name: String) -> some View {
        Button { kind = value } label: {
            Text(localization.text(name)).font(.headline)
                .frame(maxWidth: .infinity, minHeight: 44)
        }
        .buttonStyle(.bordered)
        .buttonBorderShape(.roundedRectangle(radius: 12))
        .tint(kind == value ? Brand.accent : Color.secondary)
        .accessibilityAddTraits(kind == value ? .isSelected : [])
    }

    private var pickerList: some View {
        // A plain picker list: no playback following, so the system List
        // provides grouping, separators, selection marks and row sizing.
        List {
            // One flat list per kind: no "published" or "other weeks" grouping.
            // Legacy weekly.json weeks are sermons, so they share the sermon list
            // and sort with it by date.
            Section {
                ForEach(visibleEntries) { entry in
                    switch entry {
                    case .page(let page):
                        Button {
                            model.selectPublishedPage(page)
                            dismiss()
                        } label: {
                            pickerRow(heading: model.heading(for: page), date: page.date,
                                      identifier: "picker-\(page.id)", selected: page.id == model.selectedPageID)
                        }
                        .accessibilityIdentifier("published-page-\(page.id)")
                        .task(id: model.publishedHeadingKey(page)) { await model.loadPublishedHeading(page) }
                    case .week(let week):
                        Button {
                            dismiss()
                            Task { await model.select(week: week) }
                        } label: {
                            pickerRow(heading: model.heading(for: week), date: week.date,
                                      identifier: "picker-\(week.id)", selected: week.id == model.selectedWeek?.id)
                        }
                        .accessibilityIdentifier("legacy-week-\(week.id)")
                    }
                }
            } footer: {
                // Dev candidates are still labelled, just without a section header.
                if model.allowsDevCandidates { Text(localization.text("包含 Dev 内容")) }
            }
        }
        #if os(iOS)
        .listStyle(.insetGrouped)
        #endif
    }

    /// A picker row: a published page or a legacy weekly.json week.
    private enum Entry: Identifiable {
        case page(MultilingualPage)
        case week(SermonWeek)

        var id: String {
            switch self {
            case .page(let page): return page.id
            case .week(let week): return week.id
            }
        }
        var date: String {
            switch self {
            case .page(let page): return page.date
            case .week(let week): return week.date
            }
        }
    }

    // MARK: Content kinds

    /// Two tabs only when both kinds exist; otherwise there would be an empty
    /// tab to explain, so the sheet keeps the single list it had before.
    private var showsKindTabs: Bool {
        !podcastPages.isEmpty && (!sermonPages.isEmpty || !model.weeks.isEmpty)
    }
    private var visibleEntries: [Entry] {
        let pages = model.independentPages
        guard showsKindTabs else {
            // One kind only: keep everything reachable in the single list.
            return (pages.map(Entry.page) + model.weeks.map(Entry.week)).sorted { $0.date > $1.date }
        }
        guard kind == .sermons else { return podcastPages.map(Entry.page) }
        // Legacy weeks are sermons: one list, sorted by date, no second section.
        return (sermonPages.map(Entry.page) + model.weeks.map(Entry.week)).sorted { $0.date > $1.date }
    }
    private var sermonPages: [MultilingualPage] {
        model.independentPages.filter { !$0.isPodcastContent }.sorted { $0.date > $1.date }
    }
    private var podcastPages: [MultilingualPage] {
        model.independentPages.filter(\.isPodcastContent).sorted { $0.date > $1.date }
    }
    private var title: String {
        if showsKindTabs { return localization.text("证道与播客") }
        return localization.text(podcastPages.isEmpty ? "选择证道" : "选择播客")
    }

    private func pickerRow(heading: SermonHeading, date: String, identifier: String, selected: Bool) -> some View {
        HStack {
            SermonHeadingView(heading: heading, date: date, titleFont: .headline, identifier: identifier)
                // A plain .primary style resolves against the row button's tint,
                // which would tint the whole heading; this keeps text neutral.
                .foregroundStyle(Color.primary)
            Spacer()
            if selected {
                Image(systemName: "checkmark").fontWeight(.semibold).foregroundStyle(Brand.accent)
            }
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
    }
}

private struct PrecisionSheet: View {
    @ObservedObject private var localization = AppLocalization.shared
    @ObservedObject var model: AppModel
    @ObservedObject var playback: PlaybackController
    @Environment(\.dismiss) private var dismiss
    @ViewState private var target = ""
    @ViewState private var validation: String?
    @ViewState private var slider = 0.0
    @ViewState private var dragging = false
    @ViewState private var showingMore = false

    init(model: AppModel) {
        self.model = model
        self.playback = model.playback
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(localization.text("调整的是中文音频。现场识别仅用于同一录音，每次识别成功后定位一次。"))
                        .font(.footnote).foregroundStyle(.secondary)
                }
                Section(localization.text("现场对齐")) { AlignmentControls(model: model) }
                Section(localization.text("播放进度 · 松开后跳转")) {
                    Slider(value: $slider, in: 0...max(1, playback.duration)) { editing in
                        dragging = editing
                        if !editing { playback.jump(to: slider) }
                    }.accessibilityLabel(localization.text("播放进度"))
                    Text(PlaybackTime.format(slider)).monospacedDigit()
                    HStack {
                        Button(localization.text("后退 5 秒")) { playback.nudge(-5) }
                        Spacer()
                        Button(localization.text("前进 5 秒")) { playback.nudge(5) }
                    }.buttonStyle(.bordered)
                }.disabled(!playback.isReady)
                Section(localization.text("跳至时间")) {
                    HStack {
                        TextField(localization.text("例如 10:05"), text: $target).onSubmit(jump)
                            #if os(iOS)
                            .keyboardType(.numbersAndPunctuation)
                            #endif
                        Button(localization.text("跳转"), action: jump).buttonStyle(.borderedProminent)
                    }
                    if let validation { Text(localization.text(validation)).font(.footnote).foregroundStyle(.secondary) }
                }.disabled(!playback.isReady)
                Section(localization.text("细调四分之一秒")) {
                    HStack {
                        Button(localization.text("后退 0.25 秒")) { playback.nudge(-0.25) }
                        Spacer()
                        Button(localization.text("前进 0.25 秒")) { playback.nudge(0.25) }
                    }.buttonStyle(.bordered)
                    Text(localization.text("累计微调 {seconds} 秒", ["seconds": String(format: "%+.2f", locale: localization.locale, playback.offset)])).monospacedDigit()
                }.disabled(!playback.isReady)
            }
            .formStyle(.grouped)
            .navigationTitle(localization.text("定位 / 精调"))
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(localization.text("完成")) { dismiss() } } }
            .listeningBottomBar {
                PlaybackDock(
                    playback: playback,
                    alignmentModel: model,
                    isMorePresented: $showingMore,
                    moreContent: {
                        AnyView(PlaybackMoreControls(
                            playback: playback,
                            isPreparing: false,
                            alignmentModel: model,
                            onClose: { showingMore = false }
                        ))
                    }
                )
            }
        }
        .environment(\.locale, localization.locale)
        .onAppear { slider = playback.position }
        .onChange(of: playback.position) { _, time in if !dragging { slider = time } }
        #if os(macOS)
        .frame(minWidth: 430, minHeight: 630)
        #endif
    }

    private func jump() {
        guard let seconds = PlaybackTime.parse(target), seconds <= playback.duration else {
            validation = "请输入音频范围内的分:秒，例如 10:05。"
            return
        }
        playback.jump(to: seconds)
        // The transport reports the confirmed position. Keep this field for
        // input errors so an old success label cannot disagree with a nudge.
        validation = nil
    }
}

private struct AboutSheet: View {
    @ObservedObject private var localization = AppLocalization.shared
    @ObservedObject var model: AppModel
    @Environment(\.dismiss) private var dismiss
    @ViewState private var demoVideo: DemoVideo?
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    NavigationLink { PrivacySupportView(playback: model.playback) } label: {
                        Label(localization.text("隐私与支持"), systemImage: "hand.raised")
                    }
                    .accessibilityIdentifier("privacy-support-link")
                    #if os(iOS)
                    if BetaNotificationController.isBeta {
                        NavigationLink { BetaNotificationSettingsView(model: model) } label: {
                            Label(localization.text("Beta 通知测试"), systemImage: "bell.badge")
                        }.accessibilityIdentifier("beta-notification-settings")
                    } else if ProductionPush.isProduction {
                        NavigationLink { ProductionPushSettingsView() } label: {
                            Label(localization.text("每周通知"), systemImage: "bell.badge")
                        }.accessibilityIdentifier("production-push-settings")
                    }
                    #endif
                }
                if let week = model.selectedWeek {
                    Section(localization.text("音频版本")) {
                        ForEach(week.tracks) { track in
                            Button {
                                dismiss()
                                Task { await model.select(week: week, track: track) }
                            } label: {
                                HStack {
                                    VStack(alignment: .leading, spacing: 5) {
                                        Text(track.label)
                                        Text(track.voiceLabel).font(.caption).foregroundStyle(.secondary)
                                    }
                                    Spacer()
                                    if track.id == model.selectedTrack?.id { Image(systemName: "checkmark") }
                                }
                            }
                            .accessibilityIdentifier("track-option-\(track.id)")
                            .accessibilityValue(localization.text(track.id == model.selectedTrack?.id ? "已选择" : "未选择"))
                        }
                    }
                    Section(localization.text("内容说明")) {
                        Text(week.audioNotice ?? localization.text("请以当前音频的审核状态为准。"))
                        Text(week.contentReview ?? localization.text("AI 整理，供个人跟读参考。"))
                    }
                }
                Section {
                    VoiceDemoSection(model: model, presentVideo: { demoVideo = DemoVideo(url: $0) })
                }
                Section(localization.text("播放与存储")) {
                    Button(localization.text("重新加载当前音频")) { dismiss(); Task { await model.retryAudio() } }
                    Button(localization.text("刷新证道目录")) { dismiss(); Task { await model.refresh() } }
                    Text(localization.text("收听位置保存在本机，按周次与音频版本区分，保留30天。已下载的音频可离线收听。"))
                        .font(.footnote).foregroundStyle(.secondary)
                    if let warning = model.playback.storageWarning { Text(localization.text(warning)).font(.footnote) }
                }
                Section(localization.text("界面语言")) {
                    Picker(localization.text("界面语言"), selection: Binding(get: { localization.preference }, set: { localization.setPreference($0) })) {
                        Text(localization.text("跟随系统")).tag(AppLanguage.system)
                        Text("简体中文").tag(AppLanguage.simplifiedChinese)
                        Text("English").tag(AppLanguage.english)
                        Text("한국어").tag(AppLanguage.korean)
                        Text("Español").tag(AppLanguage.spanish)
                        Text("Tiếng Việt").tag(AppLanguage.vietnamese)
                    }
                    .accessibilityIdentifier("interface-language")
                    Text(localization.text("界面语言不会更换音轨；证道内容保留其提供的语言。"))
                        .font(.footnote).foregroundStyle(.secondary)
                    if let warning = localization.storageWarning {
                        Text(localization.text(warning)).font(.footnote).foregroundStyle(.secondary)
                    }
                }
                Section(localization.text("关于同行")) {
                    Text(localization.text("一起听懂，一路同行。"))
                    Text(localization.text("独立个人项目，与 Mariners Church 无隶属或背书关系。AI 合成中文音频与整理文字仅供个人跟读参考。"))
                        .font(.footnote).foregroundStyle(.secondary)
                    Link(localization.text("打开网页版"), destination: model.mediaOrigin)
                }
            }.formStyle(.grouped).navigationTitle(localization.text("更多选项"))
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button(localization.text("完成")) { dismiss() } } }
        }
        .sheet(item: $demoVideo, onDismiss: { model.playback.setVideoPresented(false) }) {
            DemoVideoSheet(url: $0.url)
        }
        .environment(\.locale, localization.locale)
        #if os(macOS)
        .frame(minWidth: 430, minHeight: 630)
        #endif
    }
}
