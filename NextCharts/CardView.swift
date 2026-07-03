import SwiftUI

extension String {
    var capitalizedFirst: String { isEmpty ? self : prefix(1).uppercased() + dropFirst() }
}

/// One full-screen card: the chart sits up top, fully visible and uncovered; the
/// takeaway text and source sit below it. OWID charts render as their clean
/// static image (no interactive chrome); other sources draw a native chart.
struct CardView: View {
    let card: Card
    var allCards: [Card] = []
    var onNavigate: (Int) -> Void = { _ in }
    var topInset: CGFloat = 0
    var bottomInset: CGFloat = 0
    @State private var showLearnMore = false

    var body: some View {
        GeometryReader { geo in
            // The card fills the full screen (clean paging); content lives inside
            // the safe area via the insets.
            let available = geo.size.height - topInset - bottomInset
            VStack(spacing: 0) {
                if card.isEmbeddable, let png = pngURL {
                    // OWID: fill the width and sit at the top (landscape image, so
                    // its height follows the aspect ratio), text right below.
                    owidImage(png)
                        .frame(maxWidth: .infinity)
                        .frame(maxHeight: available * 0.64)
                } else if card.series.count >= 2 {
                    nativeChart
                        .frame(width: geo.size.width, height: available * 0.58)
                } else {
                    fallback
                        .frame(width: geo.size.width, height: available * 0.52)
                }
                textBlock
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
            }
            .padding(.top, topInset)
            .padding(.bottom, bottomInset)
        }
        .background(Color.black)
        .sheet(isPresented: $showLearnMore) {
            LearnMoreView(card: card, allCards: allCards, onNavigate: onNavigate)
        }
    }

    // MARK: - Chart (top)

    private var nativeChart: some View {
        SeriesChartView(
            series: card.series,
            title: card.indicatorName,
            subtitle: card.yearEnd > 0 ? "\(card.countryName), \(card.yearStart)–\(card.yearEnd)"
                                       : card.countryName,
            sourceNote: shortAttribution,
            accent: accent
        )
    }

    private var shortAttribution: String {
        guard let a = card.attributionString, !a.isEmpty else { return "Source: \(card.source)" }
        return a.count > 100 ? String(a.prefix(100)) + "…" : a
    }

    /// OWID charts are served as a clean static PNG (title + chart + tiny source),
    /// with none of the grapher's toolbar / cookie banner / site header.
    private var pngURL: URL? {
        guard let embed = card.embedURL else { return nil }
        return URL(string: embed + ".png")
    }

    private func owidImage(_ url: URL) -> some View {
        AsyncImage(url: url, transaction: Transaction(animation: .easeIn)) { phase in
            switch phase {
            case .success(let image):
                image.resizable().scaledToFit().frame(maxWidth: .infinity)
            case .failure:
                fallback.frame(height: 240)
            default:
                ProgressView().tint(.secondary).frame(maxWidth: .infinity, minHeight: 200)
            }
        }
    }

    /// Only used when a card has fewer than 2 data points (no chart is possible) —
    /// deliberately styled as an "unavailable" state, not as a chart, so it never
    /// gets mistaken for real data.
    private var fallback: some View {
        Color(white: 0.95)
            .overlay {
                VStack(spacing: 10) {
                    Image(systemName: "chart.line.uptrend.xyaxis")
                        .font(.system(size: 40, weight: .light))
                        .foregroundStyle(Color.black.opacity(0.25))
                    Text(card.indicatorName)
                        .font(.subheadline.weight(.medium))
                        .multilineTextAlignment(.center)
                        .foregroundStyle(Color.black.opacity(0.5))
                }
                .padding(.horizontal, 28)
            }
    }

    // MARK: - Text (below the chart)

    private var textBlock: some View {
        VStack(alignment: .leading, spacing: 12) {
            if let why = card.whyNow, !why.isEmpty {
                // Today feed: why this chart surfaced today (from the delta gate).
                Label(why.capitalizedFirst, systemImage: "bolt.fill")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.black)
                    .padding(.horizontal, 10).padding(.vertical, 5)
                    .background(Color(red: 0.98, green: 0.80, blue: 0.30), in: Capsule())
            }
            Text(card.hook)
                .font(.system(size: 24, weight: .heavy, design: .rounded))
                .foregroundStyle(.white)
                .fixedSize(horizontal: false, vertical: true)
                .minimumScaleFactor(0.8)

            Text(contextLine)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(.white.opacity(0.7))

            Button {
                showLearnMore = true
            } label: {
                HStack(spacing: 6) {
                    Image(systemName: "text.alignleft")
                    Text("Learn more")
                }
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.black)
                .padding(.horizontal, 16).padding(.vertical, 9)
                .background(.white, in: Capsule())
            }
            .padding(.top, 2)

            Spacer(minLength: 0)

            if let attribution = card.attributionString {
                Text(attribution)
                    .font(.caption2)
                    .foregroundStyle(.white.opacity(0.45))
                    .lineLimit(2)
            }
        }
        .padding(.horizontal, 22)
        .padding(.top, 18)
        .padding(.bottom, 14)
    }

    private var contextLine: String {
        let base = "\(card.countryName) · \(card.indicatorName)"
        return card.yearEnd > 0 ? "\(base) · \(card.yearStart)–\(card.yearEnd)" : base
    }

    /// Muted, print-friendly hues (legible on the chart's white background),
    /// distinct per source so the feed still reads as varied.
    private var accent: Color {
        switch card.source {
        case "World Bank": return Color(red: 0.16, green: 0.38, blue: 0.68)   // blue
        case "OECD": return Color(red: 0.16, green: 0.55, blue: 0.38)         // green
        case "BLS": return Color(red: 0.80, green: 0.48, blue: 0.13)          // amber
        case "GSS": return Color(red: 0.55, green: 0.20, blue: 0.55)          // plum
        case "EIA": return Color(red: 0.75, green: 0.20, blue: 0.20)          // red
        case "BEA": return Color(red: 0.13, green: 0.47, blue: 0.55)          // teal
        case "US Census": return Color(red: 0.35, green: 0.35, blue: 0.68)    // indigo
        case "CDC (NCHS)": return Color(red: 0.70, green: 0.25, blue: 0.35)   // rose
        case "Eurostat": return Color(red: 0.20, green: 0.45, blue: 0.75)     // EU blue
        case "FAOSTAT": return Color(red: 0.35, green: 0.55, blue: 0.20)      // olive
        case "NASA GISS": return Color(red: 0.65, green: 0.30, blue: 0.10)    // burnt orange
        default: return Color(red: 0.40, green: 0.35, blue: 0.70)             // violet
        }
    }
}
