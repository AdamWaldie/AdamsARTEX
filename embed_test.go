package artex

import (
	"encoding/json"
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

func TestInterceptRulesAndPresetsParse(t *testing.T) {
	var rules []map[string]any
	if err := json.Unmarshal(InterceptRulesJSON(), &rules); err != nil {
		t.Fatalf("intercept rules JSON: %v", err)
	}
	if len(rules) == 0 {
		t.Error("intercept rules JSON is empty")
	}
	var presets []map[string]any
	if err := json.Unmarshal(MCPPresetsJSON(), &presets); err != nil {
		t.Fatalf("MCP presets JSON: %v", err)
	}
	if len(presets) == 0 {
		t.Error("MCP presets JSON is empty")
	}
}
