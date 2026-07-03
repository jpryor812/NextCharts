import Foundation

/// One chart card from the pipeline's cards.json. We only decode the fields
/// the UI needs; Codable ignores the rest (interestingness_score, value_start,
/// hook_method, etc.), so the same bundled file works without listing everything.
struct SeriesPoint: Decodable, Identifiable {
    let year: Int
    let value: Double
    var id: Int { year }
}

struct Card: Identifiable, Decodable {
    let id: Int
    let hook: String
    let source: String
    let indicatorOrSlug: String
    let chartURL: String?
    let embedURL: String?
    let countryName: String
    let indicatorName: String
    let yearStart: Int
    let yearEnd: Int
    let license: String?
    let commercialOK: Bool?
    let attributionString: String?
    let series: [SeriesPoint]
    let learnMore: String?
    let learnMoreUpdated: String?
    let learnMoreTrigger: String?
    let relatedIDs: [Int]?
    let whyNow: String?

    enum CodingKeys: String, CodingKey {
        case id, hook, source, license, series
        case whyNow = "why_now"
        case commercialOK = "commercial_ok"
        case learnMore = "learn_more"
        case learnMoreUpdated = "learn_more_updated"
        case learnMoreTrigger = "learn_more_trigger"
        case relatedIDs = "related_ids"
        case indicatorOrSlug = "indicator_or_slug"
        case chartURL = "chart_url"
        case embedURL = "embed_url"
        case countryName = "country_name"
        case indicatorName = "indicator_name"
        case yearStart = "year_start"
        case yearEnd = "year_end"
        case attributionString = "attribution_string"
    }

    /// OWID grapher pages embed as a live interactive chart. Everything else
    /// (World Bank, OECD, BLS, EIA) draws a native chart from `series`.
    var isEmbeddable: Bool { embedURL != nil && !(embedURL ?? "").isEmpty }
}

enum CardLoader {
    /// Loads a bundled feed json ("cards" = evergreen Discover feed, "today" =
    /// daily data-news feed produced by daily_update.py). Missing "today" is fine
    /// (some days have no new data), so we return [] rather than asserting.
    static func load(_ resource: String = "cards") -> [Card] {
        guard let url = Bundle.main.url(forResource: resource, withExtension: "json") else {
            if resource != "today" { assertionFailure("\(resource).json missing from bundle") }
            return []
        }
        do {
            return try JSONDecoder().decode([Card].self, from: Data(contentsOf: url))
        } catch {
            assertionFailure("Failed to decode \(resource).json: \(error)")
            return []
        }
    }
}
