package server

import (
	"bufio"
	"context"
	"net"
	"os/exec"
	"strings"
	"testing"
	"time"
)

// TestExecPythonHonorsProxyEnv proves the Phase 5 invariant: a script-kind custom
// tool's HTTP egress goes through the proxy named in its session env. At runtime
// norma sets ToolContext.Env to the worker's BashEnv (= proxyEnv(proxyAddr, CA)),
// and runScriptTool forwards tc.Env into execPython — so when traffic capture is
// on, urllib-based tools route through the recording MITM and are recorded, with
// no per-tool wiring. This test locks the execPython → sandbox → subprocess → urllib
// link: a refactor that drops tc.Env (reopening the recording gap) fails here.
func TestExecPythonHonorsProxyEnv(t *testing.T) {
	interp, err := exec.LookPath("python3")
	if err != nil {
		t.Skip("python3 not available")
	}

	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatalf("listen: %v", err)
	}
	defer ln.Close()

	got := make(chan string, 1)
	go func() {
		conn, err := ln.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		line, _ := bufio.NewReader(conn).ReadString('\n')
		got <- line
		// Minimal response so urllib returns cleanly.
		_, _ = conn.Write([]byte("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nhi"))
	}()

	proxy := "http://" + ln.Addr().String()
	// A plain-HTTP request through a proxy is sent as an absolute-URI request line
	// ("GET http://host/path HTTP/1.1") straight to the proxy, so the listener sees
	// the target in the first line — exactly how the recording MITM captures it.
	code := `import urllib.request
try:
    urllib.request.urlopen("http://probe.invalid/phase5-marker", timeout=5).read()
except Exception:
    pass
`
	env := []string{"HTTP_PROXY=" + proxy, "http_proxy=" + proxy}

	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	if _, err := execPython(ctx, interp, "phase5proxytest", code, map[string]any{}, t.TempDir(), env, 15*time.Second); err != nil {
		t.Fatalf("execPython: %v", err)
	}

	select {
	case reqLine := <-got:
		if !strings.Contains(reqLine, "probe.invalid/phase5-marker") {
			t.Errorf("proxy received a request without the target URL: %q", reqLine)
		}
	case <-time.After(5 * time.Second):
		t.Fatal("proxy never received the request — script-tool egress did NOT honor HTTP_PROXY from the session env (recording gap reopened)")
	}
}
