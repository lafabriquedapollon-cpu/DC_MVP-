"""CB04 UX network preflight. Disposable isolated CI only; no credentials or patient data."""
import json
import os
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def assert_isolated_network():
    assert os.getenv("GITHUB_ACTIONS") == "true" and os.getuid() != 0
    links = json.loads(subprocess.check_output(["ip", "-j", "-d", "link", "show"], text=True))
    by_name = {row["ifname"]: row for row in links}
    assert set(by_name) == {"lo", "dc-lab-a", "dc-lab-b"}
    assert {name: index for index, name in socket.if_nameindex()} == {
        name: row["ifindex"] for name, row in by_name.items()
    }
    a, b = by_name["dc-lab-a"], by_name["dc-lab-b"]
    # iproute2 emits the resolved "link" name for a same-namespace peer;
    # "link_index" denotes a peer with IFLA_LINK_NETNSID instead.
    for local, peer in ((a, b), (b, a)):
        print("UX_NET_PEER " + json.dumps({
            key: local.get(key) for key in ("ifname", "ifindex", "link", "link_index", "link_netnsid")
        }, sort_keys=True), flush=True)
        assert local.get("linkinfo", {}).get("info_kind") == "veth"
        assert "link_netnsid" not in local and "link_index" not in local
        assert local.get("link") == peer["ifname"]
        assert socket.if_nametoindex(local["link"]) == peer["ifindex"]
    assert "LOWER_UP" in a["flags"] and "LOWER_UP" in b["flags"]
    for family in ("-4", "-6"):
        routes = json.loads(subprocess.check_output(["ip", "-j", family, "route", "show", "table", "all"], text=True))
        assert all(r.get("dst") != "default" for r in routes)
        assert all(r.get("dev") in (None, "lo", "dc-lab-a", "dc-lab-b") for r in routes)
    print("UX_NET_ISOLATED_PAIR_NO_DEFAULT_ROUTE PASS", flush=True)


def set_browser_network_state(cdp, page, offline):
    cdp.send("Network.overrideNetworkState", {
        "offline": offline, "latency": 0, "downloadThroughput": -1,
        "uploadThroughput": -1, "connectionType": "none" if offline else "ethernet",
    })
    page.wait_for_function("offline=>navigator.onLine === !offline", arg=offline, timeout=10000)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b"CB04 synthetic network probe")
    def log_message(self, *_):
        pass


def main():
    from playwright.sync_api import sync_playwright
    assert_isolated_network()
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = "http://127.0.0.1:" + str(server.server_port) + "/"
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=os.environ["DC_CHROME"], headless=True, args=["--disable-background-networking", "--disable-sync", "--disable-quic", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                try:
                    context = browser.new_context(service_workers="block")
                    context.route("**/*", lambda route: route.continue_() if route.request.url == url else route.abort())
                    page = context.new_page()
                    assert page.goto(url).status == 200
                    print("UX_NET_BASELINE navigator.onLine=" + str(page.evaluate("()=>navigator.onLine")), flush=True)
                    cdp = context.new_cdp_session(page)
                    cdp.send("Network.enable")
                    for index, offline in enumerate((False, True, False)):
                        set_browser_network_state(cdp, page, offline)
                        assert page.evaluate("async()=>await (await fetch(location.href,{cache:'no-store'})).text()") == "CB04 synthetic network probe"
                        print("UX_NET_STATE_" + str(index) + "_" + ("OFFLINE" if offline else "ONLINE") + "_LOCAL_HTTP PASS", flush=True)
                    context.close()
                finally:
                    browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=5)
    print("UX_NET_PREFLIGHT GREEN", flush=True)


if __name__ == "__main__":
    main()
