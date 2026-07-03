import SwiftUI

/// The "Learn more" sheet: a Derek-Thompson-style note about the chart, plus
/// tappable links to the adjacent charts it connects to. Tapping a related chart
/// jumps the feed to that card.
struct LearnMoreView: View {
    let card: Card
    let allCards: [Card]
    let onNavigate: (Int) -> Void
    @Environment(\.dismiss) private var dismiss

    private func markdown(_ s: String) -> AttributedString {
        (try? AttributedString(markdown: s,
            options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace)))
            ?? AttributedString(s)
    }

    private func provenance(_ date: String) -> String {
        if let trigger = card.learnMoreTrigger, trigger == "data update" {
            return "Updated \(date) when new data was released"
        }
        return "Updated \(date)"
    }

    private var related: [Card] {
        let ids = card.relatedIDs ?? []
        let byID = Dictionary(uniqueKeysWithValues: allCards.map { ($0.id, $0) })
        return ids.compactMap { byID[$0] }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    Text(card.hook)
                        .font(.title3.weight(.bold))
                        .foregroundStyle(.white)

                    Text("\(card.countryName) · \(card.indicatorName)")
                        .font(.footnote.weight(.medium))
                        .foregroundStyle(.white.opacity(0.6))

                    if let updated = card.learnMoreUpdated {
                        Label(provenance(updated), systemImage: "clock.arrow.circlepath")
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.5))
                    }

                    Divider().overlay(.white.opacity(0.15))

                    if let note = card.learnMore, !note.isEmpty {
                        // Render each paragraph as markdown so the **section headers**
                        // come through bold.
                        VStack(alignment: .leading, spacing: 14) {
                            ForEach(Array(note.components(separatedBy: "\n\n").enumerated()), id: \.offset) { _, para in
                                Text(markdown(para))
                                    .font(.body)
                                    .foregroundStyle(.white.opacity(0.92))
                                    .lineSpacing(4)
                            }
                        }
                    } else {
                        Text("More context coming soon.")
                            .foregroundStyle(.white.opacity(0.5))
                    }

                    if !related.isEmpty {
                        Text("RELATED CHARTS")
                            .font(.caption2.weight(.bold))
                            .foregroundStyle(.white.opacity(0.5))
                            .padding(.top, 8)
                        ForEach(related) { rel in
                            Button {
                                dismiss()
                                onNavigate(rel.id)
                            } label: {
                                relatedRow(rel)
                            }
                            .buttonStyle(.plain)
                        }
                    }

                    if let attribution = card.attributionString {
                        Text(attribution)
                            .font(.caption2)
                            .foregroundStyle(.white.opacity(0.4))
                            .padding(.top, 12)
                    }
                }
                .padding(24)
            }
            .background(Color.black)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Done") { dismiss() }.foregroundStyle(.white)
                }
            }
            .toolbarBackground(Color.black, for: .navigationBar)
        }
        .presentationDetents([.large])
    }

    private func relatedRow(_ rel: Card) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: "chart.xyaxis.line")
                .font(.body)
                .foregroundStyle(.white.opacity(0.6))
                .frame(width: 22)
            VStack(alignment: .leading, spacing: 3) {
                Text(rel.hook)
                    .font(.subheadline)
                    .foregroundStyle(.white.opacity(0.9))
                    .multilineTextAlignment(.leading)
                Text(rel.countryName + " · " + rel.indicatorName)
                    .font(.caption2)
                    .foregroundStyle(.white.opacity(0.5))
            }
            Spacer(minLength: 0)
            Image(systemName: "chevron.right").font(.caption).foregroundStyle(.white.opacity(0.4))
        }
        .padding(14)
        .background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 12))
    }
}
