import SwiftUI

/// Two feeds: an evergreen Discover feed and a daily "Today" data-news feed
/// (charts whose underlying data was updated, produced by daily_update.py).
struct RootView: View {
    var body: some View {
        TabView {
            ContentView(resource: "cards")
                .tabItem { Label("Discover", systemImage: "square.stack.3d.up") }

            ContentView(resource: "today",
                        emptyMessage: "No new data today")
                .tabItem { Label("Today", systemImage: "newspaper") }
        }
        .tint(.white)
        .preferredColorScheme(.dark)
    }
}
