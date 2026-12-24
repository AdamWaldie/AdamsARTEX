package artex

import (
	"encoding/json"
	"strings"
	"testing"
)

// minimal view of a tool def — the full shape lives in db.Tool, but this package
// deliberately doesn't depend on db, so the test parses only what it asserts.
type toolDefView struct {
	Key     string          `json:"key"`
	Kind    string          `json:"kind"`
	Agents  []string        `json:"agents"`
	Exec    json.RawMessage `json:"exec"`
	Enabled bool            `json:"enabled"`
}

func TestCustomToolDefsEmbedded(t *testing.T) {
	defs, err := CustomToolDefs()
	if err != nil {
		t.Fatalf("CustomToolDefs: %v", err)
	}
	const want = 29
	if len(defs) != want {
		t.Errorf("embedded custom tools = %d, want %d", len(defs), want)
	}
	seen := map[string]bool{}
	for _, d := range defs {
		var tv toolDefView
		if err := json.Unmarshal(d.Data, &tv); err != nil {
			t.Errorf("%s.json: unmarshal: %v", d.Name, err)
			continue
		}
		if tv.Key == "" {
			t.Errorf("%s.json: empty key", d.Name)
		}
		if seen[tv.Key] {
			t.Errorf("%s.json: duplicate tool key %q", d.Name, tv.Key)
		}
		seen[tv.Key] = true
		if tv.Kind != "script" {
			t.Errorf("%s.json: kind = %q, want script", d.Name, tv.Kind)
		}
		if len(tv.Exec) == 0 || string(tv.Exec) == "{}" {
			t.Errorf("%s.json: empty exec spec", d.Name)
		}
		if len(tv.Agents) == 0 {
			t.Errorf("%s.json: no agent bindings", d.Name)
		}
	}
}

func TestInterceptRulesEmbedded(t *testing.T) {
	var rules []struct {
		Name     string `json:"name"`
		Priority int    `json:"priority"`
		Action   string `json:"action"`
	}
	if err := json.Unmarshal(InterceptRulesJSON(), &rules); err != nil {
		t.Fatalf("intercept rules JSON: %v", err)
	}
	const want = 6
	if len(rules) != want {
		t.Errorf("intercept rules = %d, want %d", len(rules), want)
	}
	for _, r := range rules {
		if !strings.HasPrefix(r.Name, "[Adam] ") {
			t.Errorf("rule %q is not prefixed %q", r.Name, "[Adam] ")
		}
		// Arsenal rules must sit below Ultra's built-in denies (80/100).
		if r.Priority < 70 || r.Priority > 79 {
			t.Errorf("rule %q priority %d outside the arsenal band 70-79", r.Name, r.Priority)
		}
	}
}

func TestMCPPresetsEmbedded(t *testing.T) {
	var presets []map[string]any
	if err := json.Unmarshal(MCPPresetsJSON(), &presets); err != nil {
		t.Fatalf("MCP presets JSON: %v", err)
	}
	const want = 12
	if len(presets) != want {
		t.Errorf("MCP presets = %d, want %d", len(presets), want)
	}
}
