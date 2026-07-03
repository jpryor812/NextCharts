import SwiftUI

/// TikTok-style vertical swipe feed. Each card fills the screen; swiping up
/// pages to the next chart. Uses iOS 17's paging scroll behavior so we get
/// native snap-to-card without a custom gesture recognizer.
struct ContentView: View {
    var resource: String = "cards"
    var emptyMessage: String = "Loading charts…"
    @State private var cards: [Card] = []
    @State private var navigateTarget: Int?
    @State private var debugLearnMore = false

    /// Jump the feed to a related chart (from a Learn-More link).
    private func navigate(to id: Int) { navigateTarget = id }

    var body: some View {
        GeometryReader { proxy in
            // Read the real device safe-area insets here, then let the paging
            // scroll run FULL-SCREEN (so each page is exactly the screen height and
            // snapping never drifts) while each card keeps its content inside the
            // safe area via padding.
            let topInset = proxy.safeAreaInsets.top
            let bottomInset = proxy.safeAreaInsets.bottom

            ZStack {
                Color.black.ignoresSafeArea()

                if cards.isEmpty {
                    ContentUnavailableView(emptyMessage, systemImage: "newspaper",
                                           description: Text("Check back after the next data release."))
                        .foregroundStyle(.white)
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollViewReader { p in
                        ScrollView(.vertical) {
                            LazyVStack(spacing: 0) {
                                ForEach(cards) { card in
                                    CardView(card: card, allCards: cards, onNavigate: navigate,
                                             topInset: topInset, bottomInset: bottomInset)
                                        .containerRelativeFrame([.horizontal, .vertical])
                                        .id(card.id)
                                }
                            }
                            .scrollTargetLayout()
                        }
                        .scrollTargetBehavior(.paging)
                        .scrollIndicators(.hidden)
                        .ignoresSafeArea()
                        .onChange(of: navigateTarget) { _, target in
                            guard let target else { return }
                            withAnimation { p.scrollTo(target, anchor: .top) }
                            navigateTarget = nil
                        }
                    }
                }
            }
        }
        .task {
            if cards.isEmpty { cards = CardLoader.load(resource) }
        }
        // Debug: auto-open the Learn-More sheet for screenshot verification.
        .sheet(isPresented: $debugLearnMore) {
            if let first = cards.first {
                LearnMoreView(card: first, allCards: cards, onNavigate: navigate)
            }
        }
        .onChange(of: cards.count) { _, n in
            if n > 0 && ProcessInfo.processInfo.environment["AUTO_LEARN_MORE"] != nil {
                debugLearnMore = true
            }
        }
    }
}

#Preview {
    ContentView()
        .preferredColorScheme(.dark)
}
