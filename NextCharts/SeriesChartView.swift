import SwiftUI
import Charts

/// Native line chart drawn from a card's actual data points, styled to read like
/// a chart from a real statistical publication (OWID/FT-style): white background,
/// a title + subtitle above the plot, muted gridlines, one solid accent-colored
/// line, and a small source note below — not an app-branded dark/glowing chart.
/// Used for every source that doesn't provide a pre-rendered chart image (i.e.
/// everything except OWID, which we render from its own .png export instead).
struct SeriesChartView: View {
    let series: [SeriesPoint]
    let title: String
    let subtitle: String
    let sourceNote: String
    let accent: Color

    private var yearDomain: ClosedRange<Int> {
        let years = series.map(\.year)
        let lo = years.min() ?? 0
        let hi = years.max() ?? 1
        return lo...max(hi, lo + 1)
    }

    private var last: SeriesPoint? { series.last }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.system(size: 17, weight: .bold))
                .foregroundStyle(Color(white: 0.08))
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)

            Text(subtitle)
                .font(.system(size: 12))
                .foregroundStyle(Color(white: 0.42))
                .lineLimit(2)
                .padding(.bottom, 8)

            Chart {
                ForEach(series) { point in
                    LineMark(x: .value("Year", point.year), y: .value("Value", point.value))
                        .interpolationMethod(.monotone)
                        .lineStyle(StrokeStyle(lineWidth: 2.25))
                        .foregroundStyle(accent)

                    AreaMark(x: .value("Year", point.year), y: .value("Value", point.value))
                        .interpolationMethod(.monotone)
                        .foregroundStyle(accent.opacity(0.08))
                }
                if let last {
                    PointMark(x: .value("Year", last.year), y: .value("Value", last.value))
                        .foregroundStyle(accent)
                        .symbolSize(55)
                }
            }
            .chartXScale(domain: yearDomain)
            .chartXAxis {
                AxisMarks(values: .automatic(desiredCount: 4)) { value in
                    AxisGridLine().foregroundStyle(Color.black.opacity(0.08))
                    AxisValueLabel {
                        if let year = value.as(Int.self) {
                            Text(verbatim: String(year))
                                .font(.system(size: 11))
                                .foregroundStyle(Color(white: 0.45))
                        }
                    }
                }
            }
            .chartYAxis {
                AxisMarks(position: .leading) { _ in
                    AxisGridLine().foregroundStyle(Color.black.opacity(0.08))
                    AxisValueLabel()
                        .font(.system(size: 11))
                        .foregroundStyle(Color(white: 0.45))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)

            Text(sourceNote)
                .font(.system(size: 10))
                .foregroundStyle(Color(white: 0.55))
                .lineLimit(2)
                .padding(.top, 6)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 14)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Color.white)
    }
}
