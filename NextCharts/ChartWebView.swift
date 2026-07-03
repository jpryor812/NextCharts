import SwiftUI
import WebKit

/// Hosts an OWID grapher chart in a WKWebView. We load it as an OWID *iframe
/// embed* (inside a tiny local HTML wrapper) rather than opening the grapher page
/// directly — the iframe context makes OWID drop its own site header, cookie
/// banner and footer, leaving just the chart. `hideControls` removes the tab bar
/// too. Source/attribution is shown as small text in our own overlay instead.
struct ChartWebView: UIViewRepresentable {
    let urlString: String
    @Binding var isLoading: Bool

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        let webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = context.coordinator
        webView.isOpaque = false
        webView.backgroundColor = .black
        webView.scrollView.backgroundColor = .black
        webView.scrollView.isScrollEnabled = false  // let the feed own vertical swipes
        return webView
    }

    private func embedHTML(for slugURL: String) -> String {
        // hideControls strips the grapher's tab/zoom bar; the iframe strips OWID's
        // site chrome and cookie banner.
        let src = slugURL.contains("?") ? "\(slugURL)&hideControls=true"
                                        : "\(slugURL)?hideControls=true"
        return """
        <!DOCTYPE html><html><head>
        <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
        <style>
          html,body{margin:0;padding:0;height:100%;background:#000;overflow:hidden;}
          iframe{border:0;width:100%;height:100%;display:block;}
        </style></head>
        <body><iframe src="\(src)" loading="eager" scrolling="no"></iframe></body>
        </html>
        """
    }

    func updateUIView(_ webView: WKWebView, context: Context) {
        guard context.coordinator.loadedURL != urlString else { return }
        context.coordinator.loadedURL = urlString
        webView.loadHTMLString(embedHTML(for: urlString),
                               baseURL: URL(string: "https://ourworldindata.org/"))
    }

    final class Coordinator: NSObject, WKNavigationDelegate {
        let parent: ChartWebView
        var loadedURL: String?
        init(_ parent: ChartWebView) { self.parent = parent }

        func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
            parent.isLoading = true
        }
        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            parent.isLoading = false
        }
        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            parent.isLoading = false
        }
    }
}
